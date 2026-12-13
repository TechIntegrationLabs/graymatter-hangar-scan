"""FastAPI app: upload an object STL, queue a simulated scan, download results.

python -m uvicorn api.app:app --port 8000
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import shutil
import tempfile
import threading
import time
import zipfile
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from api.jobs import JOB_ID_RE, QUALITIES, REPO_ROOT, Config, JobStore, Worker
from api.validate import ValidationError, validate_stl

API_VERSION = "1.0"
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
ROUND_RE = re.compile(r"\[nbv\][^\n]*?round\s*(\d+)(?:\s*(?:/|of)\s*(\d+))?", re.I)
CHUNK = 1 << 20

# public name -> (relative path inside the run dir, media type)
FILES: dict[str, tuple[str, str]] = {
    "object.ply": ("controller/object.ply", "application/octet-stream"),
    "preview.ply": ("controller/object_preview.ply", "application/octet-stream"),
    "report.json": ("report.json", "application/json"),
    "replay.json": ("replay.json", "application/json"),
    "metrics.json": ("eval/metrics.json", "application/json"),
    "audit.json": ("audit/audit.json", "application/json"),
    "runner.log": ("runner.log", "text/plain; charset=utf-8"),
}
BUNDLE = ("report.json", "replay.json", "metrics.json", "audit.json", "preview.ply")
RUN_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
# read-only paths exposed for the viewer's ?run=/runs/<id> mode
RUNS_ALLOW = {
    "replay.json", "report.json", "controller/object_preview.ply",
    # small read-only artifacts the viewer's Evidence and Review tabs show
    "eval/metrics.json", "eval/coverage_curve.json", "eval/regions.csv",
    "audit/audit.json", "controller/export_stats.json",
}


class _TooLarge(Exception):
    pass


class UploadLimitMiddleware:
    """Pure ASGI cap on POST /api/jobs body size, enforced while the body streams in."""

    def __init__(self, app, limit_bytes: int):
        self.app, self.limit = app, limit_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/api/jobs":
            return await self.app(scope, receive, send)
        slack = 1 << 20  # multipart framing
        cl = dict(scope["headers"]).get(b"content-length")
        if cl and cl.isdigit() and int(cl) > self.limit + slack:
            return await self._reject(scope, receive, send)
        seen = 0

        async def counting():
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > self.limit + slack:
                    raise _TooLarge
            return msg

        try:
            await self.app(scope, counting, send)
        except _TooLarge:
            await self._reject(scope, receive, send)

    async def _reject(self, scope, receive, send):
        resp = JSONResponse({"detail": f"Upload exceeds the {self.limit >> 20} MB limit."}, status_code=413)
        await resp(scope, receive, send)


class RateLimiter:
    def __init__(self, limit: int, window_s: float):
        self.limit, self.window = limit, window_s
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, key: str) -> float | None:
        """None if allowed, else seconds until retry."""
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return self.window - (now - q[0])
            q.append(now)
            return None


def _safe_child(base: Path, rel: str) -> Path | None:
    try:
        p = (base / rel).resolve()
        p.relative_to(base.resolve())
    except (ValueError, OSError):
        return None
    return p if p.is_file() else None


def _tail(path: Path, n_bytes: int = 16384) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - n_bytes))
            return f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


def create_app(cfg: Config | None = None) -> FastAPI:
    cfg = cfg or Config.from_env()
    state: dict = {}
    limiter = RateLimiter(cfg.rate_limit, cfg.rate_window_s)
    dist = REPO_ROOT / "web" / "dist"
    assets = REPO_ROOT / "assets"
    fallback = Path(__file__).parent / "static" / "index.html"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = JobStore(cfg.runs_dir)
        state["recovery"] = store.recover()
        worker = Worker(store, cfg)
        worker.start()
        state["store"], state["worker"] = store, worker
        yield
        await asyncio.to_thread(worker.shutdown)

    app = FastAPI(title="Hangar scan API", version=API_VERSION, lifespan=lifespan, docs_url="/api/docs",
                  openapi_url="/api/openapi.json")  # fmt: skip
    app.add_middleware(UploadLimitMiddleware, limit_bytes=int(cfg.max_upload_mb * 1024 * 1024))
    if cfg.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=cfg.cors_origins, allow_methods=["GET", "POST", "DELETE"],
                           allow_headers=["*"])  # fmt: skip

    def store() -> JobStore:
        return state["store"]

    def job_or_404(job_id: str) -> dict:
        if not JOB_ID_RE.match(job_id):
            raise HTTPException(404, "No such job.")
        j = store().get(job_id)
        if not j:
            raise HTTPException(404, "No such job.")
        return j

    def client_key(request: Request) -> str:
        if cfg.trust_proxy:
            xff = request.headers.get("x-forwarded-for")
            if xff:
                return xff.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    # ------------------------------------------------------------------ jobs
    @app.post("/api/jobs")
    async def create_job(
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
        seed: int = Form(0),  # noqa: B008
        email: str | None = Form(None),  # noqa: B008
        quality: str = Form("full"),  # noqa: B008
    ):
        wait = limiter.check(client_key(request))
        if wait is not None:
            raise HTTPException(429, "Too many uploads from this address; try again later.",
                                headers={"Retry-After": str(int(wait) + 1)})  # fmt: skip
        email = (email or "").strip() or None
        if email and (len(email) > 254 or not EMAIL_RE.match(email)):
            raise HTTPException(422, "The email address looks invalid.")
        if not 0 <= seed < 2**31:
            raise HTTPException(422, "seed must be an integer in [0, 2^31).")
        quality = (quality or "full").strip().lower()
        if quality not in QUALITIES:
            raise HTTPException(422, "quality must be 'full' (3 mm scan) or 'fast' (coarse preview).")
        job_id = secrets.token_hex(8)
        run_dir = store().run_dir(job_id)
        (run_dir / "input").mkdir(parents=True)
        dst = run_dir / "input" / "object.stl"
        limit = int(cfg.max_upload_mb * 1024 * 1024)
        total = 0
        try:
            with open(dst, "wb") as out:
                while chunk := await file.read(CHUNK):
                    total += len(chunk)
                    if total > limit:
                        raise HTTPException(413, f"Upload exceeds the {cfg.max_upload_mb:g} MB limit.")
                    out.write(chunk)
            info = await run_in_threadpool(validate_stl, dst)
        except ValidationError as e:
            shutil.rmtree(run_dir, ignore_errors=True)
            raise HTTPException(422, str(e)) from e
        except BaseException:
            shutil.rmtree(run_dir, ignore_errors=True)
            raise
        finally:
            await file.close()
        info["bytes"] = total
        store().create(job_id, seed, email, info, quality)
        return {"job_id": job_id, "url": f"/?job={job_id}"}

    @app.get("/api/jobs")
    def list_jobs(request: Request, limit: int = 50):
        # A job id is the only key to a job's files and its cancel button, so the listing is for
        # the operator only: off unless HANGAR_ADMIN_TOKEN is set, and then it needs that token.
        import os

        token = os.environ.get("HANGAR_ADMIN_TOKEN") or ""
        given = request.headers.get("x-admin-token") or ""
        if not token or not secrets.compare_digest(given.encode(), token.encode()):
            raise HTTPException(404, "Not found.")
        return {"jobs": store().list_recent(max(1, min(limit, 200)))}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        j = job_or_404(job_id)
        d = store().run_dir(job_id)
        now = time.time()
        end = j["finished"] or now
        out = {
            "job_id": j["id"], "state": j["state"], "queue_position": store().queue_position(job_id),
            "seed": j["seed"], "quality": j.get("quality") or "full",
            "validation": j["validation"], "error": j["error"], "exit_code": j["exit_code"],
            "timings": {
                "created": j["created"], "started": j["started"], "finished": j["finished"],
                "queued_s": round((j["started"] or now) - j["created"], 2),
                "run_s": round(end - j["started"], 2) if j["started"] else None,
            },
            "progress": _progress(d, j),
            "report": None,
            "files": [n for n, (rel, _) in FILES.items() if (d / rel).is_file()],
        }  # fmt: skip
        rp = d / "report.json"
        if j["state"] in ("done", "failed") and rp.is_file():
            try:
                out["report"] = json.loads(rp.read_text())
            except Exception:  # noqa: BLE001
                out["report"] = None
        return out

    def _progress(d: Path, j: dict) -> dict:
        lines: list[str] = []
        for name in ("controller/controller.log", "controller/console.log"):
            lines = _tail(d / name)
            if lines:
                break
        rnd = total = None
        try:
            for ln in reversed(lines):
                m = ROUND_RE.search(ln)
                if m:
                    rnd = int(m.group(1))
                    total = int(m.group(2)) if m.group(2) else None
                    break
        except Exception:  # noqa: BLE001
            pass
        return {"stage": j["progress"], "round": rnd, "rounds_total": total, "last_lines": lines[-5:]}

    @app.delete("/api/jobs/{job_id}")
    def cancel_job(job_id: str):
        job_or_404(job_id)
        prev = store().cancel(job_id)
        if prev is None:
            raise HTTPException(409, "The job already finished and cannot be cancelled.")
        return {"job_id": job_id, "state": "cancelled", "previous_state": prev}

    def _file_path(job_id: str, name: str) -> tuple[Path, str]:
        job_or_404(job_id)
        if name not in FILES:
            raise HTTPException(404, "Unknown file.")
        rel, mt = FILES[name]
        p = _safe_child(store().run_dir(job_id), rel)
        if p is None:
            raise HTTPException(404, "That file is not available (yet).")
        return p, mt

    @app.get("/api/jobs/{job_id}/files/{name}")
    def get_file(job_id: str, name: str):
        if name == "collisions.json":
            job_or_404(job_id)
            p = _safe_child(store().run_dir(job_id), "report.json")
            if p is None:
                raise HTTPException(404, "That file is not available (yet).")
            try:
                coll = json.loads(p.read_text()).get("collisions")
            except Exception:  # noqa: BLE001
                coll = None
            return JSONResponse(coll if coll is not None else {"count": None, "items": []})
        p, mt = _file_path(job_id, name)
        return FileResponse(p, media_type=mt, filename=f"{job_id}-{name}")

    @app.get("/api/jobs/{job_id}/bundle.zip")
    async def bundle(job_id: str):
        job_or_404(job_id)
        d = store().run_dir(job_id)

        def build() -> tempfile._TemporaryFileWrapper:
            tmp = tempfile.TemporaryFile()
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                for name in BUNDLE:
                    p = _safe_child(d, FILES[name][0])
                    if p:
                        z.write(p, arcname=name)
            tmp.seek(0)
            return tmp

        tmp = await run_in_threadpool(build)

        def gen():
            try:
                while b := tmp.read(CHUNK):
                    yield b
            finally:
                tmp.close()

        disp = f'attachment; filename="{job_id}-bundle.zip"'
        return StreamingResponse(gen(), media_type="application/zip", headers={"Content-Disposition": disp})

    @app.get("/api/health")
    def health():
        import fastapi
        import numpy
        import trimesh

        return {
            "ok": True, "api": API_VERSION, "queue": store().counts(), "viewer": dist.is_dir(),
            "versions": {"fastapi": fastapi.__version__, "numpy": numpy.__version__, "trimesh": trimesh.__version__},
            "limits": {"max_upload_mb": cfg.max_upload_mb, "max_concurrent": cfg.max_concurrent,
                       "job_timeout_s": cfg.job_timeout_s},
        }  # fmt: skip

    # ------------------------------------------------------------------ read-only static bits
    @app.get("/runs/{job_id}/{path:path}")
    def run_file(job_id: str, path: str):
        # job ids, plus plain run names made by the command line runner (allowlisted files only)
        if not (JOB_ID_RE.match(job_id) or RUN_NAME_RE.match(job_id)) or path not in RUNS_ALLOW:
            raise HTTPException(404, "Not found.")
        base = store().run_dir(job_id) if JOB_ID_RE.match(job_id) else store().runs_dir / job_id
        p = _safe_child(base, path)
        if p is None:
            raise HTTPException(404, "Not found.")
        mt = "application/json" if path.endswith(".json") else "application/octet-stream"
        return FileResponse(p, media_type=mt)

    @app.get("/assets/{path:path}")
    def asset(path: str):
        for base in (dist / "assets", assets):
            p = _safe_child(base, path) if base.is_dir() else None
            if p:
                return FileResponse(p)
        raise HTTPException(404, "Not found.")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str, request: Request):
        if path.startswith(("api/", "runs/")) or path in ("api", "runs"):
            raise HTTPException(404, "Not found.")
        # The upload page is the front door. The viewer opens for a run (?run=...), for the
        # bundled sample (?sample=1) and for its own static files.
        q = request.query_params
        if path in ("upload", "upload/") or (path == "" and "run" not in q and "sample" not in q):
            return FileResponse(fallback, media_type="text/html")
        if dist.is_dir():
            p = _safe_child(dist, path) if path else None
            if p:
                return FileResponse(p)
            idx = dist / "index.html"
            if idx.is_file():
                return FileResponse(idx, media_type="text/html")
        return FileResponse(fallback, media_type="text/html")

    app.state.shared = state
    return app


app = create_app()
