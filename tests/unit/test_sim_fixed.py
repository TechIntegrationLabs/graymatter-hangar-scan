"""Fixed catwalk scanners: platform behaviour, simulator wiring, fleet flag plumbing."""
import json

import numpy as np
import yaml

from common import se3
from contracts.messages import Capture, Dock, FleetInfo, Hello, MoveBase, MoveCrane, PointBatch, ScanTargets, TargetScan
from runner import scan
from sim.config import load_all
from sim.platforms.fixed import Fixed
from tests.sim_support import box_mesh, make_sim

CFG = load_all()["platforms"]["installed"]["catwalk_scanner"]


def test_mounts_are_on_the_decks():
    mounts = CFG["mounts"]
    assert len(mounts) == 6
    heights = {m["xyz"][2] for m in mounts}
    assert heights == {7.5, 13.5}  # 1.5 m above the 6 m and 12 m decks
    assert all(abs(m["xyz"][0]) > 38.0 or abs(m["xyz"][1]) > 34.0 for m in mounts)  # on a wall-side deck
    # N=2: opposite corners at different heights
    a, b = mounts[0]["xyz"], mounts[1]["xyz"]
    assert a[0] * b[0] < 0 and a[1] * b[1] < 0 and a[2] != b[2]


def test_fixed_install_error_is_small_seeded_and_not_nominal():
    m = CFG["mounts"][0]
    a = Fixed("fixed_0", m["xyz"], m["yaw_rad"], CFG["install_error"], seed=3)
    b = Fixed("fixed_0", m["xyz"], m["yaw_rad"], CFG["install_error"], seed=3)
    c = Fixed("fixed_0", m["xyz"], m["yaw_rad"], CFG["install_error"], seed=4)
    assert np.array_equal(a.carrier_T(), b.carrier_T()) and not np.array_equal(a.carrier_T(), c.carrier_T())
    d = np.linalg.norm(a.carrier_T()[:3, 3] - np.asarray(m["xyz"]))
    assert 1e-6 < d < 0.02  # millimetres, but not zero
    assert se3.angle_between(a.carrier_T(), a.nominal_T()) < 3e-3
    assert a.proxy is None and a.battery_soc() == 1.0 and a.kind == "fixed"
    a.consume(active_s=1e6, scan_s=1e6)
    assert a.battery_soc() == 1.0  # mains powered


def test_default_has_no_fixed_units(tmp_path):
    sim = make_sim(tmp_path, box_mesh((2.0, 2.0, 2.0), (0.0, 0.0, 1.0)), rovers=2)
    assert not any(k.startswith("fixed") for k in sim.units)


def test_simulator_serves_fixed_units(tmp_path):
    sim = make_sim(tmp_path, box_mesh((2.0, 2.0, 2.0), (0.0, 0.0, 1.0)), rovers=0, catwalk=2, seed=5)
    fi = sim.handle(Hello())
    assert isinstance(fi, FleetInfo)
    assert [u.unit_id for u in fi.units] == ["fixed_0", "fixed_1"]
    assert [u.kind for u in fi.units] == ["fixed", "fixed"]
    u0 = fi.units[0]
    assert u0.sensor_ids == ["tls_0"] and np.allclose(np.asarray(u0.sensor_mounts["tls_0"]).reshape(4, 4), np.eye(4))
    assert np.allclose(u0.start_estimate, CFG["mounts"][0]["xyz"])
    # no way to move a fixed unit
    for cmd in (MoveBase("fixed_0", np.array([[0.0, 0.0, 0.0]])), MoveCrane("fixed_0", 0, 0, 10), Dock("fixed_0")):
        assert not sim.handle(cmd).ok
    # the true scanner is near the surveyed point but not on it, and sees the survey spheres
    true = sim.sensors["tls_0"].true_pose()
    d = np.linalg.norm(true[:3, 3] - np.asarray(CFG["mounts"][0]["xyz"]))
    assert 1e-4 < d < 0.02
    ts = sim.handle(ScanTargets("tls_0"))
    assert isinstance(ts, TargetScan) and len(ts.observations) >= 12
    pb = sim.handle(Capture("tls_1", -3.0, -2.0, -0.5, -0.1, 0.002))
    assert isinstance(pb, PointBatch) and len(pb.xyz) > 0
    t0 = sim.clock.now("fixed_0")
    assert t0 > 0 and sim.clock.now("fixed_1") > 0  # their scan times count towards the mission time
    assert sim.clock.mission_time() >= max(t0, sim.clock.now("fixed_1"))
    assert sim.units["fixed_0"].battery_soc() == 1.0 and sim.stats["collisions"] == 0
    sim.handle(__import__("contracts.messages", fromlist=["Finish"]).Finish())
    rep = json.loads((tmp_path / "sim_report.json").read_text())
    assert rep["units"] == ["fixed_0", "fixed_1"]


def test_fixed_does_not_become_an_obstacle_for_rovers(tmp_path):
    sim = make_sim(tmp_path, box_mesh((2.0, 2.0, 2.0), (0.0, 0.0, 1.0)), rovers=1, catwalk=1)
    assert len(sim._others("rover_0")) == 0
    assert len(sim._others("fixed_0")) == 1


def test_fleet_defaults_and_flag(monkeypatch, tmp_path):
    d = scan._fleet_defaults()
    assert d["catwalk"] == 0
    assert yaml.safe_load((scan.REPO_ROOT / "config" / "fleet.yaml").read_text())["catwalk"] == 0
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "fleet.yaml").write_text("rovers: 2\ncrane: 0\ncatwalk: 3\n")
    assert scan._fleet_defaults(tmp_path)["catwalk"] == 3
    (tmp_path / "config" / "fleet.yaml").write_text("rovers: 2\n")
    assert scan._fleet_defaults(tmp_path)["catwalk"] == 0  # key absent: unchanged behaviour


def test_runner_passes_catwalk_to_the_sim(monkeypatch, tmp_path):
    seen = {}

    class Boom(Exception):
        pass

    def fake_popen(cmd, *a, **k):
        seen["cmd"] = cmd
        raise Boom

    import trimesh

    stl = tmp_path / "o.stl"
    trimesh.creation.box((0.1, 0.1, 0.1)).export(stl)
    monkeypatch.setattr(scan.subprocess, "Popen", fake_popen)
    monkeypatch.setenv("HANGAR_RUNS_DIR", str(tmp_path / "runs"))
    for extra, want in (([], "0"), (["--catwalk", "4"], "4")):
        try:
            scan.main([str(stl), "--out", "x", "--quiet", *extra])
        except Boom:
            pass
        cmd = seen["cmd"]
        assert cmd[cmd.index("--catwalk") + 1] == want
