"""Minimal stand-in for sim.server used by runner tests (ZeroMQ Hello/Capture/Finish)."""

from __future__ import annotations

import argparse
import json
import secrets
import sys
from pathlib import Path

import numpy as np
import trimesh

from common.transport import Server
from contracts import signing
from contracts.messages import CONTRACT_VERSION, Ack, Capture, Finish, FleetInfo, Hello, PointBatch, UnitInfo

SENSOR_OFFSET = np.array([1.0, 2.0, 0.5])  # fake "true" sensor translation (identity rotation)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--object", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--endpoint", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--rovers", type=int, default=1)
    ap.add_argument("--crane", type=int, default=0)
    ap.add_argument("--crane-heads", type=int, default=1)
    ap.add_argument("--catwalk", type=int, default=0)
    a = ap.parse_args(argv)
    run = Path(a.run)
    run.mkdir(parents=True, exist_ok=True)
    mesh = trimesh.load(a.object, force="mesh")
    key = secrets.token_bytes(32)
    (run / "hmac.key").write_bytes(key.hex().encode())
    srv = Server(a.endpoint)
    prev = signing.GENESIS
    pid = 0
    timeline = []
    t_mission = 0.0
    print("fake_sim ready", flush=True)
    while True:
        msg = srv.recv()
        if isinstance(msg, Hello):
            srv.send(
                FleetInfo(
                    contract_version=CONTRACT_VERSION,
                    units=[
                        UnitInfo(
                            unit_id="R1",
                            kind="rover",
                            product="fake",
                            sensor_ids=["S1"],
                            sensor_mounts={"S1": [0, 0, 1, 0, 0, 0]},
                            start_estimate=[0, 0, 0],
                        )
                    ],
                    hangar_sha256="0" * 64,
                )
            )
        elif isinstance(msg, Capture):
            pts, _ = trimesh.sample.sample_surface(mesh, 3000, seed=a.seed)
            xyz = (np.asarray(pts) - SENSOR_OFFSET).astype(np.float32)
            t_mission += 10.0
            digest = signing.payload_digest(pid, msg.sensor_id, t_mission, xyz)
            mac = signing.sign(key, prev, digest)
            np.savez(
                run / f"packets_{pid:03d}.npz",
                packet_id=pid,
                sensor_id=msg.sensor_id,
                t=t_mission,
                xyz=xyz,
                prev_hash=prev,
                hmac=mac,
            )
            timeline.append(
                {
                    "type": "capture",
                    "t": t_mission,
                    "packet_id": pid,
                    "sensor_id": msg.sensor_id,
                    "pose": [*SENSOR_OFFSET.tolist(), 0, 0, 0],
                }
            )
            timeline.append({"type": "pose", "t": t_mission, "unit": "R1", "xyz": SENSOR_OFFSET.tolist()})
            pb = PointBatch(
                packet_id=pid,
                prev_hash=prev,
                hmac=mac,
                sensor_id=msg.sensor_id,
                t=t_mission,
                xyz=xyz,
                quality=np.full(len(xyz), 1e-3, np.float32),
                mixed=np.zeros(len(xyz), np.uint8),
            )
            prev = signing.link_hash(prev, digest)
            pid += 1
            srv.send(pb)
        elif isinstance(msg, Finish):
            srv.send(Ack(ok=True, t=t_mission, mission_time=t_mission))
            break
        else:
            srv.send(Ack(ok=False, t=t_mission, mission_time=t_mission, message="unsupported"))
    (run / "timeline.jsonl").write_text("\n".join(json.dumps(e) for e in timeline) + "\n")
    (run / "sim_report.json").write_text(json.dumps({"mission_time_s": t_mission, "sensors_used": ["S1"]}))
    coll = []
    if a.seed == 7:
        coll.append({"t": 5.0, "a": "rover R1", "b": "object", "message": "fake bump"})
    (run / "collisions.jsonl").write_text("".join(json.dumps(c) + "\n" for c in coll))
    srv.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
