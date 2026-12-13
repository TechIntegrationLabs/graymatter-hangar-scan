"""Minimal stand-in for controller.main used by runner tests."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from common.ply_io import write_ply
from common.transport import Client
from contracts.messages import Capture, Finish, Hello

SENSOR_OFFSET = np.array([1.0, 2.0, 0.5])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    c = Client(a.endpoint, timeout_ms=60_000)
    c.call(Hello())
    pb = c.call(Capture(sensor_id="S1", az_min=-1, az_max=1, el_min=-1, el_max=1, step=0.01))
    T = np.eye(4)
    T[:3, 3] = SENSOR_OFFSET
    world = (pb.xyz.astype(np.float64) @ T[:3, :3].T + T[:3, 3]).astype(np.float32)
    write_ply(out / "object.ply", world, 1)
    write_ply(out / "object_preview.ply", world[::10], 1)
    np.savez(
        out / "provenance.npz",
        packet_id=np.full(len(world), pb.packet_id, np.int64),
        index=np.arange(len(world), dtype=np.int32),
    )
    (out / "poses.json").write_text(json.dumps({str(pb.packet_id): T.tolist()}))
    (out / "plan.jsonl").write_text(json.dumps({"unit": "R1", "path": [[0, 0], [1, 1]]}) + "\n")
    (out / "controller_report.json").write_text(
        json.dumps({"estimated_coverage_3mm": 0.5, "mission_time_s": pb.t, "sensors_used": ["S1"]})
    )
    c.call(Finish())
    c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
