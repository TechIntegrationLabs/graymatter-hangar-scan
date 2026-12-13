"""Raw point store: every PointBatch is kept (sensor frame) with its estimated pose.

World coordinates are never stored: they are recomputed as float32(T @ xyz) in float64
math, so every output row is traceable to (packet_id, index). Packets beyond the memory
budget are spilled to uncompressed npz files in the controller out dir.
"""
from __future__ import annotations

import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from contracts.messages import PointBatch
from controller.localization.station import StationPose

ANGULAR_SIGMA_RAD = 4.85e-5 * 1.5  # RTC angular accuracy (10 arcsec) x realism factor


@dataclass
class Packet:
    packet_id: int
    sensor_index: int
    T: np.ndarray  # float64 [4,4] world <- sensor (estimated)
    xyz: np.ndarray  # float32 [N,3] sensor frame
    sigma: np.ndarray  # float32 [N] predicted world sigma
    mixed: np.ndarray  # uint8 [N]
    rng: np.ndarray  # float32 [N] range
    cov6: np.ndarray | None = None
    index: np.ndarray | None = None  # uint32 [N] row in the original packet (None = all rows kept)
    range_offset: float = 0.0  # per-setup range constant, removed before the pose is applied

    def original_index(self, sel: np.ndarray) -> np.ndarray:
        return sel if self.index is None else self.index[sel]

    def world(self, sel: slice | np.ndarray | None = None) -> np.ndarray:
        p = self.xyz if sel is None else self.xyz[sel]
        p = p.astype(np.float64)
        if self.range_offset:
            p = p * (1.0 - self.range_offset / np.maximum(np.linalg.norm(p, axis=1, keepdims=True), 1e-9))
        return (p @ self.T[:3, :3].T + self.T[:3, 3]).astype(np.float32)


class RawPointStore:
    def __init__(self, out_dir=None, spill_points: int = 20_000_000):
        self.spill_points = int(spill_points)
        self._dir = Path(out_dir) if out_dir is not None else Path(tempfile.mkdtemp(prefix="rawstore_"))
        self._spool = self._dir / "_spool"
        self._mem: dict[int, Packet] = {}
        self._disk: dict[int, Path] = {}
        self._meta: dict[int, tuple[int, np.ndarray, int, np.ndarray | None]] = {}
        self._range_offset: dict[int, float] = {}
        self._mem_points = 0
        self.total_points = 0

    # ------------------------------------------------------------------ writing
    def add(self, batch: PointBatch, station: StationPose, sensor_index: int, keep: np.ndarray | None = None) -> int:
        """Store a packet. `keep` (bool [N]) stores a subset; rows remember their original index."""
        if not station.ok:
            raise ValueError("refusing to store points for an unlocalized station")
        xyz = np.ascontiguousarray(batch.xyz, dtype=np.float32).reshape(-1, 3)
        q = np.asarray(batch.quality, np.float64)
        mixed = np.asarray(batch.mixed, np.uint8)
        index = None
        if keep is not None and not keep.all():
            index = np.flatnonzero(keep).astype(np.uint32)
            xyz, q, mixed = xyz[index], q[index], mixed[index]
        r = np.linalg.norm(xyz.astype(np.float64), axis=1)
        b = float(getattr(station, "range_offset", 0.0))
        sb = float(getattr(station, "sigma_range_offset", 0.0))
        sig = np.sqrt(q**2 + station.sigma_pos**2 + (station.sigma_rot * r) ** 2
                      + (ANGULAR_SIGMA_RAD * r) ** 2 + sb**2).astype(np.float32)
        pkt = Packet(int(batch.packet_id), int(sensor_index), np.array(station.T_world_sensor, float),
                     xyz, sig, mixed, r.astype(np.float32), station.cov6, index, b)
        self._range_offset[pkt.packet_id] = b
        self._meta[pkt.packet_id] = (len(xyz), pkt.T, pkt.sensor_index, station.cov6)
        self._mem[pkt.packet_id] = pkt
        self._mem_points += len(xyz)
        self.total_points += len(xyz)
        if self._mem_points > self.spill_points:
            self._spill()
        return pkt.packet_id

    def _spill(self) -> None:
        self._spool.mkdir(parents=True, exist_ok=True)
        for pid, pkt in list(self._mem.items()):
            path = self._spool / f"packet_{pid}.npz"
            extra = {} if pkt.index is None else {"index": pkt.index}
            np.savez(path, xyz=pkt.xyz, sigma=pkt.sigma, mixed=pkt.mixed, rng=pkt.rng, **extra)
            self._disk[pid] = path
            del self._mem[pid]
        self._mem_points = 0

    # ------------------------------------------------------------------ reading
    @property
    def packet_ids(self) -> list[int]:
        return sorted(self._meta)

    def __len__(self) -> int:
        return len(self._meta)

    def pose(self, pid: int) -> np.ndarray:
        return self._meta[pid][1]

    def sensor_index(self, pid: int) -> int:
        return self._meta[pid][2]

    def cov6(self, pid: int):
        return self._meta[pid][3]

    def range_offset(self, pid: int) -> float:
        return self._range_offset.get(pid, 0.0)

    def n_points(self, pid: int) -> int:
        return self._meta[pid][0]

    def get(self, pid: int) -> Packet:
        if pid in self._mem:
            return self._mem[pid]
        with np.load(self._disk[pid]) as z:
            n, T, si, cov = self._meta[pid]
            index = z["index"] if "index" in z.files else None
            return Packet(pid, si, T, z["xyz"], z["sigma"], z["mixed"], z["rng"], cov, index,
                          self._range_offset.get(pid, 0.0))

    def iter_packets(self) -> Iterator[Packet]:
        for pid in self.packet_ids:
            yield self.get(pid)

    def iter_world_chunks(self, chunk_points: int = 4_000_000) -> Iterator[tuple[int, int, np.ndarray]]:
        """Yield (packet_id, start_index, world float32 [m,3]) in bounded chunks."""
        for pkt in self.iter_packets():
            for s in range(0, len(pkt.xyz), chunk_points):
                e = min(len(pkt.xyz), s + chunk_points)
                yield pkt.packet_id, s, pkt.world(slice(s, e))

    def cleanup_spool(self) -> None:
        for p in self._disk.values():
            p.unlink(missing_ok=True)
        self._disk.clear()
