"""Private simulator logs (PRIVILEGED: ground truth lives here and only here).

Written into the run's sim/ directory:
  gt_poses.jsonl   true sensor pose per capture / target scan
  collisions.jsonl one record per bump {t, unit, part, other, position, penetration}
  timeline.jsonl   true carrier poses at motion start/end and every 0.5 s of mission time,
                   capture / target-scan events with the FOV window, collisions
  packets_XXXX.npz every PointBatch (xyz float32, ids, hashes, hmac) so the auditor can verify
  hmac.key         random 32 bytes per run
  sim_report.json  summary
"""
from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path

import numpy as np

TICK_S = 0.5
CHUNK_BYTES = 64 * 1024 * 1024


class SimLogs:
    def __init__(self, run_dir: str | Path, key: bytes):
        self.dir = Path(run_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "hmac.key").write_bytes(key)
        self._gt = open(self.dir / "gt_poses.jsonl", "w", buffering=1, encoding="utf-8")
        self._col = open(self.dir / "collisions.jsonl", "w", buffering=1, encoding="utf-8")
        self._tl = open(self.dir / "timeline.jsonl", "w", buffering=1, encoding="utf-8")
        self._pk: list[tuple] = []
        self._pk_bytes = 0
        self._chunk = 0
        self.n_packets = 0

    @staticmethod
    def _dump(f, rec: dict) -> None:
        f.write(json.dumps(rec, separators=(",", ":")) + "\n")

    def gt_pose(self, rec: dict) -> None:
        self._dump(self._gt, rec)

    def collision(self, rec: dict) -> None:
        self._dump(self._col, rec)

    def timeline(self, rec: dict) -> None:
        self._dump(self._tl, rec)

    def span(self, unit: str, t0: float, t1: float, pose_fn: Callable[[float], list[float]]) -> None:
        """Pose ticks at multiples of TICK_S inside [t0, t1] (mission time)."""
        k0, k1 = math.ceil(t0 / TICK_S - 1e-9), math.floor(t1 / TICK_S + 1e-9)
        for k in range(k0, k1 + 1):
            t = k * TICK_S
            self.timeline({"ev": "pose", "t": t, "unit": unit, "pose": pose_fn(min(max(t, t0), t1) - t0)})

    # ------------------------------------------------------------------ packets
    def packet(self, pid: int, sensor_id: str, t: float, xyz: np.ndarray, prev_hash: str, mac: str) -> None:
        self._pk.append((pid, sensor_id, t, np.ascontiguousarray(xyz, np.float32), prev_hash, mac))
        self._pk_bytes += xyz.nbytes
        self.n_packets += 1
        if self._pk_bytes >= CHUNK_BYTES:
            self.flush_packets()

    def flush_packets(self) -> None:
        if not self._pk:
            return
        pk = self._pk
        offsets = np.cumsum([0] + [len(p[3]) for p in pk]).astype(np.int64)
        np.savez(
            self.dir / f"packets_{self._chunk:04d}.npz",
            packet_id=np.array([p[0] for p in pk], np.int64),
            sensor_id=np.array([p[1] for p in pk]),
            t=np.array([p[2] for p in pk], np.float64),
            prev_hash=np.array([p[4] for p in pk]),
            hmac=np.array([p[5] for p in pk]),
            offsets=offsets,
            xyz=np.concatenate([p[3] for p in pk]) if offsets[-1] else np.zeros((0, 3), np.float32),
        )
        self._chunk += 1
        self._pk, self._pk_bytes = [], 0

    def close(self, report: dict) -> None:
        self.flush_packets()
        (self.dir / "sim_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        for f in (self._gt, self._col, self._tl):
            f.close()
