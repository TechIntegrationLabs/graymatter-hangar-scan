"""Job store (SQLite, WAL) and background worker for scan jobs.

Restart policy: on startup any job left in `running` is RE-QUEUED (its input is still on disk) and its
partial outputs are removed; a job that has already been started twice is marked `failed` instead so a
crashing scan cannot loop forever.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
JOB_ID_RE = re.compile(r"^[0-9a-f]{16}$")
STATES = ("queued", "running", "done", "failed", "cancelled")
MAX_ATTEMPTS = 2
ENV_KEEP = (
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME",
    "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "VIRTUAL_ENV", "LANG", "LC_ALL", "OMP_NUM_THREADS",
    "NUMBA_NUM_THREADS", "NUMBA_CACHE_DIR", "MKL_NUM_THREADS", "PYTHONIOENCODING",
)  # fmt: skip

# Optional hook: called as hook(job_dict) when a job reaches done/failed. Email delivery would plug in
# here (e.g. a deployer-supplied function). Nothing is registered or sent by default.
FINISH_HOOKS: list[Callable[[dict], None]] = []

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, created REAL NOT NULL, started REAL, finished REAL,
  seed INTEGER NOT NULL DEFAULT 0, email TEXT, progress TEXT, error TEXT, validation TEXT,
  exit_code INTEGER, attempts INTEGER NOT NULL DEFAULT 0, quality TEXT NOT NULL DEFAULT 'full'
);
CREATE INDEX IF NOT EXISTS jobs_state_created ON jobs(state, created);
"""

QUALITIES = ("full", "fast")


@dataclass
class Config:
    runs_dir: Path
    max_upload_mb: float = 200.0
    max_concurrent: int = 1
    job_timeout_s: float = 6 * 3600.0
    sim_module: str | None = None
    ctrl_module: str | None = None
    cors_origins: list[str] | None = None
    rate_limit: int = 6
    rate_window_s: float = 3600.0
    trust_proxy: bool = False
    poll_s: float = 0.5

    @classmethod
    def from_env(cls) -> Config:
        e = os.environ
        origins = [o.strip() for o in (e.get("HANGAR_CORS_ORIGINS") or "").split(",") if o.strip()]
        return cls(
            runs_dir=Path(e.get("HANGAR_RUNS_DIR") or "runs"),
            max_upload_mb=float(e.get("HANGAR_MAX_UPLOAD_MB") or 200),
            max_concurrent=max(1, int(e.get("HANGAR_MAX_CONCURRENT") or 1)),
            job_timeout_s=float(e.get("HANGAR_JOB_TIMEOUT_S") or 6 * 3600),
            sim_module=e.get("HANGAR_SIM_MODULE") or None,
            ctrl_module=e.get("HANGAR_CTRL_MODULE") or None,
            cors_origins=origins or None,
            rate_limit=int(e.get("HANGAR_RATE_LIMIT_PER_HOUR") or 6),
            trust_proxy=(e.get("HANGAR_TRUST_PROXY") or "") == "1",
        )


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=30, check=False
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:  # noqa: BLE001
        pass
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass
    try:
        proc.wait(10)
    except Exception:  # noqa: BLE001
        pass


class JobStore:
    def __init__(self, runs_dir: Path):
        self.runs_dir = Path(runs_dir).resolve()
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.runs_dir / "jobs.sqlite"
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
            # Databases created before the quality option lack the column; add it once, default 'full'.
            cols = {r["name"] for r in c.execute("PRAGMA table_info(jobs)")}
            if "quality" not in cols:
                c.execute("ALTER TABLE jobs ADD COLUMN quality TEXT NOT NULL DEFAULT 'full'")

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def _exec(self, sql: str, args: tuple = ()) -> int:
        with self._lock, closing(self._conn()) as c:
            cur = c.execute(sql, args)
            c.commit()
            return cur.rowcount

    def _all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with closing(self._conn()) as c:
            return c.execute(sql, args).fetchall()

    def run_dir(self, job_id: str) -> Path:
        if not JOB_ID_RE.match(job_id):
            raise ValueError("bad job id")
        return self.runs_dir / job_id

    def create(self, job_id: str, seed: int, email: str | None, validation: dict, quality: str = "full") -> None:
        self._exec(
            "INSERT INTO jobs(id,state,created,seed,email,progress,validation,quality) VALUES(?,?,?,?,?,?,?,?)",
            (job_id, "queued", time.time(), seed, email, "queued", json.dumps(validation), quality),
        )

    def get(self, job_id: str) -> dict | None:
        rows = self._all("SELECT * FROM jobs WHERE id=?", (job_id,))
        if not rows:
            return None
        d = dict(rows[0])
        d["validation"] = json.loads(d["validation"]) if d.get("validation") else None
        return d

    def list_recent(self, limit: int = 50) -> list[dict]:
        rows = self._all("SELECT id,state,created FROM jobs ORDER BY created DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def queue_position(self, job_id: str) -> int | None:
        j = self.get(job_id)
        if not j or j["state"] != "queued":
            return None
        n = self._all("SELECT COUNT(*) AS n FROM jobs WHERE state='queued' AND created<?", (j["created"],))[0]["n"]
        return int(n) + 1

    def counts(self) -> dict[str, int]:
        out = dict.fromkeys(STATES, 0)
        for r in self._all("SELECT state, COUNT(*) AS n FROM jobs GROUP BY state"):
            out[r["state"]] = r["n"]
        return out

    def claim_next(self) -> dict | None:
        with self._lock, closing(self._conn()) as c:
            row = c.execute("SELECT id FROM jobs WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
            if not row:
                return None
            cur = c.execute(
                "UPDATE jobs SET state='running', started=?, attempts=attempts+1, progress='starting' "
                "WHERE id=? AND state='queued'",
                (time.time(), row["id"]),
            )
            c.commit()
            if cur.rowcount != 1:
                return None
        return self.get(row["id"])

    def set_progress(self, job_id: str, text: str) -> None:
        self._exec("UPDATE jobs SET progress=? WHERE id=? AND state='running'", (text, job_id))

    def finish(self, job_id: str, state: str, error: str | None, exit_code: int | None) -> bool:
        n = self._exec(
            "UPDATE jobs SET state=?, finished=?, error=?, exit_code=?, progress=? WHERE id=? AND state='running'",
            (state, time.time(), error, exit_code, state, job_id),
        )
        return n == 1

    def cancel(self, job_id: str) -> str | None:
        """Returns the previous state if the job was cancellable (queued/running), else None."""
        j = self.get(job_id)
        if not j:
            return None
        n = self._exec(
            "UPDATE jobs SET state='cancelled', finished=?, progress='cancelled', error='cancelled by user' "
            "WHERE id=? AND state IN ('queued','running')",
            (time.time(), job_id),
        )
        return j["state"] if n == 1 else None

    def recover(self) -> dict:
        requeued, failed = [], []
        for r in self._all("SELECT id, attempts FROM jobs WHERE state='running'"):
            jid = r["id"]
            self._clean_outputs(jid)
            if r["attempts"] >= MAX_ATTEMPTS:
                self._exec(
                    "UPDATE jobs SET state='failed', finished=?, error=?, progress='failed' WHERE id=?",
                    (time.time(), "interrupted by an API restart twice; not retried again", jid),
                )
                failed.append(jid)
            else:
                self._exec(
                    "UPDATE jobs SET state='queued', started=NULL, progress='re-queued after API restart' WHERE id=?",
                    (jid,),
                )
                requeued.append(jid)
        return {"requeued": requeued, "failed": failed}

    def _clean_outputs(self, job_id: str) -> None:
        d = self.run_dir(job_id)
        if not d.is_dir():
            return
        for child in d.iterdir():
            if child.name == "input":
                continue
            shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)


class Worker:
    def __init__(self, store: JobStore, cfg: Config):
        self.store, self.cfg = store, cfg
        self.stop = threading.Event()
        self.threads: list[threading.Thread] = []
        self._procs: dict[str, subprocess.Popen] = {}
        self._plock = threading.Lock()

    def start(self) -> None:
        for i in range(self.cfg.max_concurrent):
            t = threading.Thread(target=self._loop, name=f"hangar-worker-{i}", daemon=True)
            t.start()
            self.threads.append(t)

    def shutdown(self) -> None:
        self.stop.set()
        with self._plock:
            procs = list(self._procs.values())
        for p in procs:
            kill_tree(p)  # job stays 'running' in the DB; recover() re-queues it on next start
        for t in self.threads:
            t.join(15)

    def _loop(self) -> None:
        while not self.stop.is_set():
            try:
                job = self.store.claim_next()
            except Exception:  # noqa: BLE001
                job = None
            if job is None:
                self.stop.wait(self.cfg.poll_s)
                continue
            try:
                self._run(job)
            except Exception as e:  # noqa: BLE001
                self.store.finish(job["id"], "failed", f"worker error: {type(e).__name__}: {e}", None)

    def command(self, job_id: str, seed: int, quality: str = "full") -> list[str]:
        d = self.store.run_dir(job_id)
        cmd = [
            sys.executable,
            "-m",
            "runner.scan",
            str(d / "input" / "object.stl"),
            "--out",
            str(d),
            "--seed",
            str(seed),
            "--quality",
            quality if quality in QUALITIES else "full",
        ]
        if self.cfg.sim_module:
            cmd += ["--sim-module", self.cfg.sim_module]
        if self.cfg.ctrl_module:
            cmd += ["--ctrl-module", self.cfg.ctrl_module]
        return cmd

    def _env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k.upper() in ENV_KEEP}
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONPATH"] = str(REPO_ROOT)
        return env

    def _run(self, job: dict) -> None:
        jid = job["id"]
        d = self.store.run_dir(jid)
        flags = {}
        if os.name == "nt":
            flags["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        else:
            flags["start_new_session"] = True
        with open(d / "runner.log", "ab") as log:
            proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
                self.command(jid, job["seed"], job.get("quality") or "full"),
                cwd=REPO_ROOT, env=self._env(), stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, **flags,
            )  # fmt: skip
            with self._plock:
                self._procs[jid] = proc
            self.store.set_progress(jid, "running")
            deadline = time.monotonic() + self.cfg.job_timeout_s
            timed_out = False
            rc: int | None
            try:
                while True:
                    try:
                        rc = proc.wait(timeout=1.0)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    cur = self.store.get(jid)
                    if self.stop.is_set() or cur is None or cur["state"] != "running":
                        kill_tree(proc)
                        rc = None
                        break
                    if time.monotonic() > deadline:
                        timed_out = True
                        kill_tree(proc)
                        rc = None
                        break
            finally:
                with self._plock:
                    self._procs.pop(jid, None)
        if self.stop.is_set():
            return
        has_report = (d / "report.json").is_file()
        if timed_out:
            self.store.finish(jid, "failed", f"timed out after {self.cfg.job_timeout_s:.0f} s", None)
        elif rc == 0 and has_report:
            self.store.finish(jid, "done", None, 0)
        elif rc is None:
            return  # cancelled
        else:
            why = f"runner exited with code {rc}" + ("" if has_report else " and wrote no report.json")
            self.store.finish(jid, "failed", why, rc)
        job = self.store.get(jid)
        for hook in FINISH_HOOKS:
            try:
                hook(job)  # type: ignore[arg-type]
            except Exception:  # noqa: BLE001
                pass
