"""The collision rule: every contact is detected, logged with time, unit and parts, and stops the robot.

Drives the three demo situations (object, hangar wall, other rover) in process, using the same
commands as tools/collision_demo/main.py.
"""
import json

import numpy as np

from contracts.messages import MoveBase
from tests.sim_support import box_mesh, make_sim

BOX = box_mesh((2.0, 2.0, 3.0), (0.0, 0.0, 1.5))  # x, y in [-1, 1]


def _read(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def _move(sim, uid, x, y):
    return sim.handle(MoveBase(uid, np.array([[x, y, 0.0]], float)))


def _check(rec, unit, other):
    assert rec["unit"] == unit and rec["other"] == other
    assert rec["t"] > 0.0 and rec["part"].startswith(unit + "/")
    assert len(rec["position"]) == 3 and rec["penetration"] >= 0.0


def test_rover_into_object_is_logged_and_stops(tmp_path):
    sim = make_sim(tmp_path, BOX, rovers=2)
    ack = _move(sim, "rover_0", 0.0, 0.0)
    assert not ack.ok and [s.kind for s in ack.safety] == ["bump"]
    recs = _read(tmp_path / "collisions.jsonl")
    assert len(recs) == 1
    _check(recs[0], "rover_0", "object")
    u = sim.units["rover_0"]
    assert np.hypot(u.true[0], u.true[1]) > 1.0  # did not drive through the box centre


def test_rover_into_wall_is_logged_and_stops(tmp_path):
    sim = make_sim(tmp_path, BOX, rovers=2)
    ack = _move(sim, "rover_1", 45.0, -30.0)
    assert not ack.ok and [s.kind for s in ack.safety] == ["bump"]
    recs = _read(tmp_path / "collisions.jsonl")
    assert len(recs) == 1
    _check(recs[0], "rover_1", "hangar")
    assert sim.units["rover_1"].true[0] < 40.0  # stopped inside the building


def test_rover_into_rover_is_logged_and_stops(tmp_path):
    sim = make_sim(tmp_path, BOX, rovers=2)
    ack_b = _move(sim, "rover_1", 45.0, -30.0)  # parks rover_1 against the wall
    est = ack_b.odometry[0].pose_estimate
    ack = _move(sim, "rover_0", est[0], est[1])
    assert not ack.ok and [s.kind for s in ack.safety] == ["bump"]
    recs = _read(tmp_path / "collisions.jsonl")
    assert len(recs) == 2
    _check(recs[1], "rover_0", "rover_1")
    assert recs[1]["t"] > 0.0
    r0, r1 = sim.units["rover_0"].true, sim.units["rover_1"].true
    assert np.hypot(*(r0[:2] - r1[:2])) > 0.3  # centres never coincide
