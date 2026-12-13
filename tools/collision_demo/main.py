"""Collision demo controller.

A stand-in controller (not a real mission) that says Hello and then deliberately commands
unsafe moves, to show that the simulator detects, logs and stops on contact:

  a. rover_0 driven straight at the object (position supplied by the person running the demo),
  b. rover_1 driven at the hangar wall (+X wall, x = 45 is beyond the inner wall at x = 40),
  c. rover_0 driven straight at rover_1's last known position (after a plain retreat move
     that backs rover_0 off the object).

It follows the same boundary as the real controller: it imports only ``contracts`` and
``common`` and never the simulator, evaluator or auditor. It never reads an object STL.

Usage:
  python -m tools.collision_demo.main --endpoint ... --out ... [--object-xy X Y]
The runner cannot pass extra arguments to a controller module, so the object position can
also come from the environment variable COLLISION_DEMO_OBJECT_XY="X,Y".
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

from common.ply_io import write_ply
from common.transport import Client
from contracts.messages import Finish, Hello, MoveBase

WALL_TARGET_XY = (45.0, -30.0)  # beyond the +X inner wall (x = 40), same y as rover_1's dock


def _line(label: str, uid: str, target, ack) -> str:
    kinds = ",".join(s.kind for s in ack.safety) or "-"
    est = ack.odometry[0].pose_estimate if ack.odometry else None
    est_s = "(%.2f, %.2f)" % (est[0], est[1]) if est else "n/a"
    return (f"[{label}] {uid} -> ({target[0]:.1f}, {target[1]:.1f}): ok={ack.ok} t={ack.t:.2f}s "
            f"safety={kinds} est_after={est_s} msg='{ack.message}'")


def _drive(c: Client, label: str, uid: str, target, log: list[dict], yaw: float = 0.0):
    ack = c.call(MoveBase(uid, np.array([[target[0], target[1], yaw]], float)))
    print(_line(label, uid, target, ack), flush=True)
    log.append({"scenario": label, "unit": uid, "target": list(map(float, target)), "ok": bool(ack.ok),
                "t": float(ack.t), "safety": [{"kind": s.kind, "t": s.t, "message": s.message} for s in ack.safety],
                "message": ack.message})
    return ack


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--object-xy", nargs=2, type=float, default=None, metavar=("X", "Y"))
    a = ap.parse_args(argv)
    if a.object_xy is not None:
        ox, oy = a.object_xy
    elif os.environ.get("COLLISION_DEMO_OBJECT_XY"):
        ox, oy = (float(v) for v in os.environ["COLLISION_DEMO_OBJECT_XY"].split(","))
    else:
        ox, oy = 0.0, 0.0
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    c = Client(a.endpoint, timeout_ms=60_000)
    fleet = c.call(Hello())
    rovers = [u.unit_id for u in fleet.units if u.kind == "rover"]
    log: list[dict] = []
    if rovers:
        # (a) straight at the object
        _drive(c, "a-object", rovers[0], (ox, oy), log)
    if len(rovers) >= 2:
        # (b) straight at the hangar wall
        ack_b = _drive(c, "b-wall", rovers[1], WALL_TARGET_XY, log)
        # rover_0 is still touching the object after (a), so back it out to open floor first
        _drive(c, "retreat", rovers[0], (-20.0, -30.0), log)
        # (c) rover_0 straight at rover_1 (its pose estimate after the wall stop)
        est = ack_b.odometry[0].pose_estimate if ack_b.odometry else WALL_TARGET_XY
        _drive(c, "c-rover", rovers[0], (est[0], est[1]), log)
    elif rovers:
        print("only one rover: scenarios b and c skipped", flush=True)

    # Minimum outputs the runner/auditor expect: an empty cloud (no measurements were taken).
    empty = np.zeros((0, 3), np.float32)
    write_ply(out / "object.ply", empty, 1)
    write_ply(out / "object_preview.ply", empty, 1)
    np.savez(out / "provenance.npz", packet_id=np.zeros(0, np.int64), index=np.zeros(0, np.int32))
    (out / "poses.json").write_text("{}")
    (out / "plan.jsonl").write_text("")
    (out / "controller_report.json").write_text(json.dumps(
        {"estimated_coverage_3mm": 0.0, "mission_time_s": 0.0, "sensors_used": [],
         "note": "collision demo, no scan", "moves": log}))
    c.call(Finish(reason="collision demo done"))
    c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
