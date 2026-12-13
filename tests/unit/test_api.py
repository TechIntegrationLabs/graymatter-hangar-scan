"""Job API tests: validation, upload limits, job lifecycle with the fake sim/ctrl, cancel, recovery."""

from __future__ import annotations

import io
import json
import sys
import time
import zipfile
from pathlib import Path

import pytest
import trimesh
from fastapi.testclient import TestClient

from api import jobs as jobs_mod
from api.app import create_app
from api.jobs import Config, JobStore, Worker
from api.validate import ValidationError, validate_stl


def stl_bytes(mesh: trimesh.Trimesh) -> bytes:
    return mesh.export(file_type="stl")


def box(center=(0, 0, 1), size=(2, 2, 2)) -> trimesh.Trimesh:
    m = trimesh.creation.box(extents=size)
    m.apply_translation(center)
    return m


def make_cfg(tmp_path: Path, **kw) -> Config:
    base = {"runs_dir": tmp_path / "runs", "poll_s": 0.05, "rate_limit": 1000,
            "sim_module": "tests.fixtures.fake_sim", "ctrl_module": "tests.fixtures.fake_ctrl"}  # fmt: skip
    base.update(kw)
    return Config(**base)


def sleeper(self, job_id, seed, quality="full"):  # replaces Worker.command: a long-running stand-in for the runner
    return [sys.executable, "-c", "import time; time.sleep(120)"]


def upload(client, data: bytes, **form):
    return client.post("/api/jobs", files={"file": ("whatever.stl", data, "model/stl")}, data=form)


def wait_state(client, job_id, wanted, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["state"] in wanted:
            return j
        time.sleep(0.2)
    raise AssertionError(f"job stuck in {j['state']}: {j}")


# ------------------------------------------------------------------ validation
def test_validate_accepts_box(tmp_path):
    p = tmp_path / "b.stl"
    p.write_bytes(stl_bytes(box()))
    info = validate_stl(p)
    assert info["triangles"] == 12 and info["format"] == "binary"
    assert info["bbox_size"] == [2.0, 2.0, 2.0] and info["area_m2"] == pytest.approx(24.0)


def test_validate_accepts_ascii(tmp_path):
    p = tmp_path / "a.stl"
    p.write_bytes(box().export(file_type="stl_ascii").encode())
    assert validate_stl(p)["format"] == "ascii"


@pytest.mark.parametrize("data,needle", [
    (b"", "empty"),
    (b"this is definitely not an stl file" * 20, "at least 4"),
    (stl_bytes(box(center=(0, 0, 100))), "outside the hangar"),
    (stl_bytes(box(size=(200, 2, 2))), "outside the hangar"),
    (stl_bytes(box(center=(0, 0, -5))), "outside the hangar"),
])  # fmt: skip
def test_validate_rejects(tmp_path, data, needle):
    p = tmp_path / "x.stl"
    p.write_bytes(data)
    with pytest.raises(ValidationError, match=needle):
        validate_stl(p)


def test_validate_rejects_too_few_and_degenerate(tmp_path):
    p = tmp_path / "x.stl"
    p.write_bytes(
        stl_bytes(trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0]], faces=[[0, 1, 2]], process=False))
    )
    with pytest.raises(ValidationError, match="at least"):
        validate_stl(p)
    verts = [[i, 0, 1] for i in range(4)]
    flat = trimesh.Trimesh(vertices=verts, faces=[[0, 1, 2], [1, 2, 3], [0, 1, 3], [0, 2, 3]], process=False)
    p.write_bytes(stl_bytes(flat))
    with pytest.raises(ValidationError, match="zero surface area"):
        validate_stl(p)


def test_validate_triangle_cap_from_header(tmp_path, monkeypatch):
    p = tmp_path / "x.stl"
    p.write_bytes(stl_bytes(box()))
    monkeypatch.setattr("api.validate.MAX_TRIANGLES", 5)
    with pytest.raises(ValidationError, match="limit"):
        validate_stl(p)


# ------------------------------------------------------------------ HTTP: upload errors, traversal, static
def test_upload_errors_and_static(tmp_path):
    with TestClient(create_app(make_cfg(tmp_path, max_upload_mb=0.01))) as c:
        r = upload(c, b"garbage" * 100)
        assert r.status_code == 422 and "triangles" in r.json()["detail"]
        r = upload(c, stl_bytes(box(center=(0, 0, 100))))
        assert r.status_code == 422 and "hangar" in r.json()["detail"]
        big = stl_bytes(trimesh.creation.icosphere(subdivisions=4, radius=1.0))
        assert len(big) > 0.01 * 1024 * 1024
        assert upload(c, big).status_code == 413
        assert upload(c, stl_bytes(box()), email="not-an-email").status_code == 422
        assert not any(
            p.name != "jobs.sqlite" and not p.name.startswith("jobs.sqlite") for p in (tmp_path / "runs").iterdir()
        )
        h = c.get("/api/health").json()
        assert h["ok"] and h["queue"]["queued"] == 0
        page = c.get("/")
        assert page.status_code == 200 and "Hangar" in page.text
        assert c.get("/?job=abc").status_code == 200
        assert c.get("/api/nope").status_code == 404


def test_rate_limit(tmp_path):
    with TestClient(create_app(make_cfg(tmp_path, rate_limit=2))) as c:
        assert upload(c, b"x").status_code == 422
        assert upload(c, b"x").status_code == 422
        r = upload(c, b"x")
        assert r.status_code == 429 and "Retry-After" in r.headers


# ------------------------------------------------------------------ full lifecycle with the fakes
def test_lifecycle_and_downloads(tmp_path, monkeypatch):
    cfg = make_cfg(tmp_path)
    with TestClient(create_app(cfg)) as c:
        r = upload(c, stl_bytes(box()), seed="7", email="judge@example.org")
        assert r.status_code == 200, r.text
        jid = r.json()["job_id"]
        first = c.get(f"/api/jobs/{jid}").json()
        assert first["state"] in ("queued", "running") and first["validation"]["triangles"] == 12
        assert "email" not in json.dumps(first)
        assert c.get("/api/jobs").status_code == 404  # no public listing: a job id is a capability
        j = wait_state(c, jid, {"done", "failed"})
        assert j["state"] == "done", j
        assert j["report"]["seed"] == 7 and j["report"]["collisions"]["count"] == 1
        assert j["timings"]["run_s"] > 0
        for name in ("report.json", "replay.json", "preview.ply", "object.ply", "runner.log", "collisions.json"):
            r = c.get(f"/api/jobs/{jid}/files/{name}")
            assert r.status_code == 200, name
        assert c.get(f"/api/jobs/{jid}/files/collisions.json").json()["count"] == 1
        part = c.get(f"/api/jobs/{jid}/files/object.ply", headers={"Range": "bytes=0-9"})
        assert part.status_code == 206 and len(part.content) == 10
        z = c.get(f"/api/jobs/{jid}/bundle.zip")
        assert z.status_code == 200
        names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
        assert "report.json" in names and "replay.json" in names and "object.ply" not in names
        # read-only /runs allowlist for the viewer
        assert c.get(f"/runs/{jid}/replay.json").status_code == 200
        assert c.get(f"/runs/{jid}/controller/object_preview.ply").status_code == 200
        assert c.get(f"/runs/{jid}/controller/object.ply").status_code == 404
        assert c.get(f"/runs/{jid}/input/object.stl").status_code == 404
        assert c.delete(f"/api/jobs/{jid}").status_code == 409
        monkeypatch.setenv("HANGAR_ADMIN_TOKEN", "s3cret-admin")
        assert c.get("/api/jobs", headers={"X-Admin-Token": "wrong"}).status_code == 404
        listing = c.get("/api/jobs", headers={"X-Admin-Token": "s3cret-admin"}).json()
        assert any(x["id"] == jid for x in listing["jobs"]) and "judge" not in json.dumps(listing)


def test_traversal_is_impossible(tmp_path):
    with TestClient(create_app(make_cfg(tmp_path))) as c:
        for url in (
            "/api/jobs/..%2F..%2Fetc/files/report.json",
            "/api/jobs/0123456789abcdef/files/..%2Fjobs.sqlite",
            "/api/jobs/0123456789abcdef/files/input%2Fobject.stl",
            "/api/jobs/0123456789abcdef/files/jobs.sqlite",
            "/api/jobs/0123456789abcdef/files/../../jobs.sqlite",
            "/runs/..%2F/jobs.sqlite",
            "/runs/0123456789abcdef/../jobs.sqlite",
            "/runs/0123456789abcdef/replay.json",
            "/assets/..%2Fpyproject.toml",
        ):
            assert c.get(url).status_code in (404, 422), url
        assert "[project]" not in c.get("/assets/../pyproject.toml").text
        assert "[project]" not in c.get("/%2e%2e/pyproject.toml").text
        assert "[project]" not in c.get("/assets/..%2Fpyproject.toml").text


# ------------------------------------------------------------------ cancel, timeout, restart recovery
def test_cancel_running_and_queued(tmp_path, monkeypatch):
    monkeypatch.setattr(Worker, "command", sleeper)
    with TestClient(create_app(make_cfg(tmp_path))) as c:
        a = upload(c, stl_bytes(box())).json()["job_id"]
        b = upload(c, stl_bytes(box())).json()["job_id"]
        wait_state(c, a, {"running"})
        assert c.get(f"/api/jobs/{b}").json()["queue_position"] == 1
        assert c.delete(f"/api/jobs/{b}").json()["previous_state"] == "queued"
        assert c.delete(f"/api/jobs/{a}").json()["previous_state"] == "running"
        assert wait_state(c, a, {"cancelled"})["state"] == "cancelled"
        assert c.get(f"/api/jobs/{b}").json()["state"] == "cancelled"
        time.sleep(2.5)  # worker must not resurrect either job
        assert c.get(f"/api/jobs/{a}").json()["state"] == "cancelled"
        assert c.get("/api/health").json()["queue"]["running"] == 0
        assert c.delete("/api/jobs/zzzz").status_code == 404


def test_timeout_marks_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(Worker, "command", sleeper)
    with TestClient(create_app(make_cfg(tmp_path, job_timeout_s=1.5))) as c:
        jid = upload(c, stl_bytes(box())).json()["job_id"]
        j = wait_state(c, jid, {"failed"})
        assert "timed out" in j["error"]


def test_restart_recovery(tmp_path):
    runs = tmp_path / "runs"
    store = JobStore(runs)
    for jid in ("aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"):
        (store.run_dir(jid) / "input").mkdir(parents=True)
        (store.run_dir(jid) / "input" / "object.stl").write_bytes(stl_bytes(box()))
        (store.run_dir(jid) / "controller").mkdir()
        (store.run_dir(jid) / "controller" / "partial.txt").write_text("x")
        store.create(jid, 0, None, {"triangles": 12})
        assert store.claim_next()["id"] == jid
    store._exec("UPDATE jobs SET attempts=? WHERE id='bbbbbbbbbbbbbbbb'", (jobs_mod.MAX_ATTEMPTS,))
    rec = JobStore(runs).recover()
    assert rec == {"requeued": ["aaaaaaaaaaaaaaaa"], "failed": ["bbbbbbbbbbbbbbbb"]}
    s = JobStore(runs)
    assert s.get("aaaaaaaaaaaaaaaa")["state"] == "queued" and s.get("bbbbbbbbbbbbbbbb")["state"] == "failed"
    assert (s.run_dir("aaaaaaaaaaaaaaaa") / "input" / "object.stl").exists()
    assert not (s.run_dir("aaaaaaaaaaaaaaaa") / "controller").exists()


def test_requeued_job_runs_after_restart(tmp_path):
    cfg = make_cfg(tmp_path)
    store = JobStore(cfg.runs_dir)
    jid = "cccccccccccccccc"
    (store.run_dir(jid) / "input").mkdir(parents=True)
    (store.run_dir(jid) / "input" / "object.stl").write_bytes(stl_bytes(box()))
    store.create(jid, 0, None, {"triangles": 12})
    store.claim_next()  # simulates a crash while running
    with TestClient(create_app(cfg)) as c:
        assert wait_state(c, jid, {"done", "failed"})["state"] == "done"


# ------------------------------------------------------------------ scan quality option
def test_quality_default_full_and_fast_passthrough(tmp_path):
    cfg = make_cfg(tmp_path)
    with TestClient(create_app(cfg)) as c:
        store = c.app.state.shared["store"]
        worker = c.app.state.shared["worker"]
        worker.stop.set()  # keep jobs queued; we only inspect what would be launched
        r = upload(c, stl_bytes(box()))
        assert r.status_code == 200, r.text
        j = c.get(f"/api/jobs/{r.json()['job_id']}").json()
        assert j["quality"] == "full"
        cmd = worker.command(r.json()["job_id"], 0, store.get(r.json()["job_id"])["quality"])
        assert cmd[cmd.index("--quality") + 1] == "full"
        r = upload(c, stl_bytes(box()), quality="fast")
        assert r.status_code == 200, r.text
        jid = r.json()["job_id"]
        assert c.get(f"/api/jobs/{jid}").json()["quality"] == "fast"
        cmd = worker.command(jid, 0, store.get(jid)["quality"])
        assert cmd[cmd.index("--quality") + 1] == "fast"


def test_quality_invalid_rejected(tmp_path):
    with TestClient(create_app(make_cfg(tmp_path))) as c:
        r = upload(c, stl_bytes(box()), quality="ultra")
        assert r.status_code == 422 and "quality" in r.json()["detail"]
        assert c.get(f"/api/jobs/{'0' * 16}").status_code == 404  # nothing was queued


def test_old_database_without_quality_column_opens(tmp_path):
    import sqlite3

    runs = tmp_path / "runs"
    runs.mkdir()
    db = sqlite3.connect(runs / "jobs.sqlite")
    db.executescript(
        """CREATE TABLE jobs (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, created REAL NOT NULL, started REAL, finished REAL,
  seed INTEGER NOT NULL DEFAULT 0, email TEXT, progress TEXT, error TEXT, validation TEXT,
  exit_code INTEGER, attempts INTEGER NOT NULL DEFAULT 0
);
INSERT INTO jobs(id,state,created,seed) VALUES('0123456789abcdef','done',1.0,3);"""
    )
    db.commit()
    db.close()
    store = JobStore(runs)
    assert store.get("0123456789abcdef")["quality"] == "full"
    JobStore(runs)  # opening twice must not fail on the already-added column
    store.create("fedcba9876543210", 1, None, {}, "fast")
    assert store.get("fedcba9876543210")["quality"] == "fast"


def test_runs_allowlist_serves_small_viewer_artifacts(tmp_path):
    cfg = make_cfg(tmp_path)
    run = cfg.runs_dir / "demo_run"
    for rel, body in {
        "eval/metrics.json": "{}", "eval/coverage_curve.json": "{}", "eval/regions.csv": "region\n",
        "audit/audit.json": "{}", "controller/export_stats.json": "{}", "controller/object.ply": "ply",
        "controller/provenance.npz": "x",
    }.items():
        (run / rel).parent.mkdir(parents=True, exist_ok=True)
        (run / rel).write_text(body)
    with TestClient(create_app(cfg)) as c:
        for rel in ("eval/metrics.json", "eval/coverage_curve.json", "eval/regions.csv",
                    "audit/audit.json", "controller/export_stats.json"):
            assert c.get(f"/runs/demo_run/{rel}").status_code == 200, rel
        for rel in ("controller/object.ply", "controller/provenance.npz", "eval/../controller/object.ply"):
            assert c.get(f"/runs/demo_run/{rel}").status_code == 404, rel
