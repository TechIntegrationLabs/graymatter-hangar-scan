import json
import math

import numpy as np
import pytest

from contracts.messages import Dock, MoveBase
from sim.collision import CollisionWorld
from sim.config import load_all
from sim.platforms.rover import Rover
from tests.sim_support import box_mesh, hangar_mesh, make_sim

DOCK = (-36.0, -30.0, 0.0)


@pytest.fixture(scope="module")
def col():
    return CollisionWorld(hangar_mesh(), None)


def _rover(col, seed=0, uid="rover_0"):
    return Rover(uid, load_all()["platforms"]["ranger_mini"], DOCK, seed, col)


def test_ten_metre_straight_move_takes_at_least_v_limited_time(col):
    r = _rover(col)
    out = r.drive(np.array([[-26.0, -30.0, 0.0]]), ())
    assert out.hits is None
    assert out.duration >= 10.0 / 1.5
    assert out.duration == pytest.approx(2 * 1.5 / 0.5 + (10.0 - 1.5**2 / 0.5) / 1.5, rel=1e-6)
    assert np.allclose(r.est[:2], [-26.0, -30.0])


def test_rotation_takes_yaw_rate_time(col):
    r = _rover(col)
    out = r.drive(np.array([[-36.0, -30.0, math.pi / 2]]), ())
    assert out.duration == pytest.approx(math.pi / 2 / 1.0, rel=1e-6)


def test_true_pose_drifts_from_estimate_with_gmr_prior(col):
    dx, dy, dyaw = [], [], []
    for seed in range(200):
        r = _rover(col, seed)
        r.drive(np.array([[-26.0, -30.0, 0.0]]), ())
        e = r.true - r.est
        dx.append(e[0])
        dy.append(e[1])
        dyaw.append(e[2])
    for s in (np.std(dx), np.std(dy)):
        assert s == pytest.approx(0.015, rel=0.3)
    assert np.std(dyaw) == pytest.approx(math.radians(0.2), rel=0.3)
    assert abs(np.mean(dx)) < 0.005


def test_error_accumulates_per_station(col):
    ends = []
    for seed in range(60):
        r = _rover(col, seed)
        for x in (-34.0, -32.0, -30.0, -28.0):
            r.drive(np.array([[x, -30.0, 0.0]]), ())
        ends.append(r.true[:2] - r.est[:2])
    assert np.std(np.array(ends)[:, 0]) == pytest.approx(0.015 * 2.0, rel=0.35)


def test_moves_are_deterministic_per_seed(col):
    a, b = _rover(col, 5), _rover(col, 5)
    for r in (a, b):
        r.drive(np.array([[-30.0, -25.0, 0.3], [-20.0, -25.0, 1.0]]), ())
    assert np.array_equal(a.true, b.true) and a.z == b.z


def test_battery_drain_and_dock_charge(col):
    r = _rover(col)
    r.consume(active_s=3600.0)
    assert r.soc == pytest.approx(1 - 1 / 6.0)
    assert r.charge_seconds() == pytest.approx(1 / 6.0 * 2.5 * 3600.0)


def test_dock_start_is_collision_free_and_away_from_walls(col):
    for p in [(-36.0, -30.0, 0.0), (36.0, -30.0, math.pi)]:
        r = Rover("rover_0", load_all()["platforms"]["ranger_mini"], p, 0, col)
        assert not col.hits(r.proxy)


# ---------------------------------------------------------------- collisions through the simulator
def _read(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def test_driving_into_object_gives_exactly_one_bump(tmp_path):
    sim = make_sim(tmp_path, box_mesh((2.0, 2.0, 3.0), (-30.0, -30.0, 1.5)))
    ack = sim.handle(MoveBase("rover_0", np.array([[-20.0, -30.0, 0.0]])))
    assert not ack.ok
    assert [s.kind for s in ack.safety] == ["bump"]
    rec = _read(tmp_path / "collisions.jsonl")
    assert len(rec) == 1 and rec[0]["other"] == "object" and rec[0]["part"].startswith("rover_0/")
    assert rec[0]["t"] > 0 and 0.0 <= rec[0]["penetration"] <= 0.05
    u = sim.units["rover_0"]
    assert u.true[0] + 0.36 <= -31.0 + 1e-6  # stopped in front of the face, no penetration
    assert u.true[0] > -33.0  # but it did drive up to the object
    # the estimate is where the robot knows it stopped, and it can back away afterwards
    assert ack.odometry[0].pose_estimate[0] == pytest.approx(u.est[0])
    ack2 = sim.handle(MoveBase("rover_0", np.array([[-36.0, -30.0, 0.0]])))
    assert ack2.ok and len(_read(tmp_path / "collisions.jsonl")) == 1


def test_driving_into_hangar_wall_gives_exactly_one_bump(tmp_path):
    sim = make_sim(tmp_path, None)
    ack = sim.handle(MoveBase("rover_0", np.array([[-45.0, -30.0, 0.0]])))
    assert not ack.ok and [s.kind for s in ack.safety] == ["bump"]
    rec = _read(tmp_path / "collisions.jsonl")
    assert len(rec) == 1 and rec[0]["other"] == "hangar" and rec[0]["t"] > 0
    assert -40.0 < sim.units["rover_0"].true[0] < -39.0


def test_scanner_head_hits_overhead_object_part_is_named(tmp_path):
    # a low beam at scanner height (1.4..1.9 m) clips the scanner and mast but not the base
    sim = make_sim(tmp_path, box_mesh((1.0, 3.0, 0.5), (-30.0, -30.0, 1.65)))
    ack = sim.handle(MoveBase("rover_0", np.array([[-25.0, -30.0, 0.0]])))
    assert not ack.ok
    rec = _read(tmp_path / "collisions.jsonl")
    assert len(rec) == 1 and rec[0]["part"] in ("rover_0/scanner", "rover_0/mast")


def test_rover_rover_collision_logged(tmp_path):
    sim = make_sim(tmp_path, None, rovers=2)
    # rover_1 parked right in rover_0's way
    ack1 = sim.handle(MoveBase("rover_1", np.array([[-30.0, -30.0, 0.0]])))
    assert ack1.ok
    ack = sim.handle(MoveBase("rover_0", np.array([[-25.0, -30.0, 0.0]])))
    assert not ack.ok
    rec = _read(tmp_path / "collisions.jsonl")
    assert len(rec) == 1 and rec[0]["other"] == "rover_1"


def test_dock_returns_and_charges(tmp_path):
    sim = make_sim(tmp_path, None)
    sim.handle(MoveBase("rover_0", np.array([[-20.0, -20.0, 1.0]])))
    u = sim.units["rover_0"]
    u.consume(active_s=3600.0)
    soc0 = u.battery_soc()
    ack = sim.handle(Dock("rover_0"))
    assert ack.ok and ack.battery[0].soc == 1.0 and soc0 < 1.0
    assert np.allclose(u.true, DOCK) and np.allclose(u.est, DOCK)
    assert ack.t > (1 - soc0) * 2.5 * 3600 * 0.99
