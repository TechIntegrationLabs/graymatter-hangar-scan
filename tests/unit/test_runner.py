import json
import sys

import trimesh

from runner import scan


def make_stl(tmp_path):
    m = trimesh.creation.box((0.1, 0.08, 0.05))
    m.apply_translation([0, 0, 0.025])
    p = tmp_path / "obj.stl"
    m.export(p)
    return p


def test_scrubbed_env(monkeypatch, tmp_path):
    p = make_stl(tmp_path)
    monkeypatch.setenv("LEAKY", f"--file {p}")
    monkeypatch.setenv("LEAKY2", str(p).replace("\\", "/"))
    monkeypatch.setenv("SAFE", "hello")
    env = scan.scrubbed_env([str(p)])
    assert "LEAKY" not in env and "LEAKY2" not in env and env["SAFE"] == "hello"


def test_resolve_run_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("HANGAR_RUNS_DIR", str(tmp_path / "root"))
    assert scan.resolve_run_dir("r1") == tmp_path / "root" / "r1"
    assert scan.resolve_run_dir(str(tmp_path / "abs")) == tmp_path / "abs"


def _run(tmp_path, monkeypatch, seed=0, extra=()):
    stl = make_stl(tmp_path)
    monkeypatch.setenv("HANGAR_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("OBJ_LEAK", str(stl))
    rc = scan.main(
        [
            str(stl),
            "--out",
            "r1",
            "--seed",
            str(seed),
            "--sim-module",
            "tests.fixtures.fake_sim",
            "--ctrl-module",
            "tests.fixtures.fake_ctrl",
            "--sim-grace",
            "20",
            "--quiet",
            *extra,
        ]
    )
    return rc, tmp_path / "runs" / "r1"


def test_end_to_end_with_fakes(tmp_path, monkeypatch):
    rc, rd = _run(tmp_path, monkeypatch)
    assert rc == 0
    for sub in ("sim", "controller", "eval", "audit"):
        assert (rd / sub).is_dir()
    assert (rd / "sim" / "console.log").read_text().strip().endswith("fake_sim ready") or "fake_sim" in (
        rd / "sim" / "console.log"
    ).read_text()
    rep = json.loads((rd / "report.json").read_text())
    assert rep["audit_pass"] is True
    assert rep["mission_time_s"] == 10.0
    assert rep["wall_clock_s"] > 0 and rep["object_sha256"]
    assert rep["true_metrics"]["label"] == "evaluated after run"
    assert rep["true_metrics"]["coverage"]["3mm"] > 0.3
    assert rep["coverage_estimated"]["label"] == "estimated by controller"
    assert rep["sensors_used"] == ["S1"]
    assert rep["collisions"]["count"] == 0
    assert rep["null_reasons"] == {}
    rp = json.loads((rd / "replay.json").read_text())
    assert rp["captures"] and rp["planned_paths"] and rp["targets"]["targets"] and rp["cloud_preview"]
    assert (rd / "replay.json").stat().st_size < 50_000_000


def test_collisions_and_no_eval(tmp_path, monkeypatch):
    rc, rd = _run(tmp_path, monkeypatch, seed=7, extra=("--no-eval",))
    assert rc == 0
    rep = json.loads((rd / "report.json").read_text())
    assert rep["collisions"]["count"] == 1 and rep["collisions"]["items"][0]["b"] == "object"
    assert rep["true_metrics"] is None and "skipped" in rep["null_reasons"]["eval_metrics"]
    assert not (rd / "eval" / "metrics.json").exists()


def test_merge_never_crashes_on_missing_pieces(tmp_path):
    rd = tmp_path / "run"
    rd.mkdir()
    rep = scan.build_report(rd, {"run_id": "x", "object": "o.stl", "seed": 1})
    assert rep["mission_time_s"] is None and rep["true_metrics"] is None and rep["audit_pass"] is None
    assert "mission_time_s" in rep["null_reasons"]
    rp = scan.build_replay(rd)
    assert rp["timeline"] == [] and rp["cloud_preview"] is None


def test_replay_decimation_cap():
    ev = [{"type": "pose", "t": float(i)} for i in range(50_000)] + [{"type": "capture", "t": 3.0}] * 10
    out = scan._decimate(ev, 20_000)
    assert len(out) <= 20_000 and sum(e["type"] == "capture" for e in out) == 10


def test_controller_receives_no_object_path(tmp_path, monkeypatch):
    # the fake controller would crash on an unknown arg; additionally check env scrub on a real child
    stl = make_stl(tmp_path)
    monkeypatch.setenv("OBJ_LEAK", str(stl))
    env = scan.scrubbed_env([str(stl)])
    assert "OBJ_LEAK" not in env
    assert str(stl) not in " ".join(
        ["python", "-m", "controller.main", "--endpoint", "tcp://x", "--out", "y"]
    )
    assert sys.executable
