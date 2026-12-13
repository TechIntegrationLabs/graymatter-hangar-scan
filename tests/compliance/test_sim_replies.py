"""Rules 1-2: nothing that looks like ground truth leaves the simulator."""
import dataclasses
import math

import numpy as np

from contracts.codec import decode, encode
from contracts.messages import (
    FORBIDDEN_FIELD_PATTERN,
    Capture,
    Hello,
    MoveBase,
    MoveCrane,
    ScanTargets,
)
from tests.sim_support import box_mesh, make_sim, write_binary_stl


def _names(o, acc):
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        for f in dataclasses.fields(o):
            acc.add(f.name)
            _names(getattr(o, f.name), acc)
    elif isinstance(o, (list, tuple)):
        for v in o:
            _names(v, acc)
    return acc


def test_every_reply_type_encodes_with_no_forbidden_names(tmp_path):
    sim = make_sim(tmp_path, box_mesh((2.0, 2.0, 2.0), (-30.0, -30.0, 1.0)), crane=1)
    replies = [
        sim.handle(Hello()),
        sim.handle(ScanTargets("tls_0")),
        sim.handle(Capture("tls_0", -0.3, 0.3, -0.2, 0.2, 0.002)),
        sim.handle(MoveBase("rover_0", np.array([[-20.0, -30.0, 0.0]]))),  # bump -> SafetyEvent
        sim.handle(MoveCrane("crane_0", -5.0, 5.0, 15.0)),
        sim.handle(Capture("tls_1", 0.0, 1.0, -0.5, 0.0, 0.01)),
    ]
    seen = set()
    for r in replies:
        raw = encode(r)  # codec enforces the denylist
        back = decode(raw)
        assert type(back) is type(r)
        seen |= _names(r, set())
    assert not [n for n in seen if FORBIDDEN_FIELD_PATTERN.search(n)]
    types = {type(x).__name__ for r in replies for x in [r] + list(getattr(r, "safety", []) or [])}
    assert {"FleetInfo", "TargetScan", "PointBatch", "Ack", "SafetyEvent"} <= types


def test_canary_object_header_never_in_any_reply(tmp_path):
    canary = b"CANARY_OBJ_7f3a"
    box = box_mesh((2.0, 2.0, 2.0), (-30.0, -30.0, 1.0))
    stl = write_binary_stl(box, tmp_path / "canary_obj.stl", canary)
    from sim.server import Simulator

    sim = Simulator(tmp_path / "sim", stl, seed=0)
    raws = []
    for m in (
        Hello(), ScanTargets("tls_0"), Capture("tls_0", -math.pi, math.pi, -0.5, 0.5, 0.004),
        MoveBase("rover_0", np.array([[-20.0, -30.0, 0.0]])), Capture("tls_0", -1.0, 1.0, -0.2, 0.2, 0.002),
    ):  # fmt: skip
        raws.append(encode(sim.handle(m)))
    blob = b"".join(raws)
    assert canary not in blob and b"CANARY" not in blob and b"canary_obj" not in blob


def test_replies_never_carry_sensor_world_pose_or_target_truth(tmp_path):
    sim = make_sim(tmp_path, None)
    sim.handle(MoveBase("rover_0", np.array([[-30.0, -25.0, 0.7]])))
    ts = sim.handle(ScanTargets("tls_0"))
    # observations are sensor-frame vectors, never world coordinates of the surveyed spheres
    for o in ts.observations:
        assert np.linalg.norm(o.centre) < 76.0
    pb = sim.handle(Capture("tls_0", 0.0, 0.5, -0.2, 0.2, 0.002))
    assert pb.xyz.dtype == np.float32 and pb.xyz.shape[1] == 3
    assert np.linalg.norm(pb.xyz, axis=1).max() <= 85.0 + 0.01
