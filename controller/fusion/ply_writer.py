"""Minimal streaming binary PLY writer (float x,y,z + uchar sensor_id), little endian.

The vertex count is not known while streaming, so the header is written with a fixed
size (padded with a comment line) and rewritten in place on close().
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

ROW_DTYPE = np.dtype([("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("s", "u1")])
HEADER_SIZE = 256


def _header(n: int) -> bytes:
    lines = [
        "ply",
        "format binary_little_endian 1.0",
        f"element vertex {n}",
        "property float x",
        "property float y",
        "property float z",
        "property uchar sensor_id",
        "end_header",
    ]
    body = "\n".join(lines) + "\n"
    pad = HEADER_SIZE - len(body) - len("comment \n")
    assert pad >= 0
    lines.insert(2, "comment " + "." * pad)
    out = ("\n".join(lines) + "\n").encode("ascii")
    assert len(out) == HEADER_SIZE, len(out)
    return out


def pack_rows(xyz: np.ndarray, sensor: np.ndarray) -> np.ndarray:
    rows = np.empty(len(xyz), ROW_DTYPE)
    rows["x"], rows["y"], rows["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    rows["s"] = sensor
    return rows


class PlyStreamWriter:
    def __init__(self, path):
        self.path = Path(path)
        self.n = 0
        self._f = open(self.path, "wb")
        self._f.write(_header(0))

    def write(self, xyz: np.ndarray, sensor: np.ndarray | int = 0, chunk: int = 4_000_000) -> None:
        xyz = np.asarray(xyz, np.float32).reshape(-1, 3)
        sensor = np.broadcast_to(np.asarray(sensor, np.uint8), (len(xyz),))
        for i in range(0, len(xyz), chunk):
            self._f.write(pack_rows(xyz[i:i + chunk], sensor[i:i + chunk]).tobytes())
        self.n += len(xyz)

    def close(self) -> int:
        if self._f.closed:
            return self.n
        self._f.seek(0)
        self._f.write(_header(self.n))
        self._f.close()
        return self.n

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def write_ply(path, xyz: np.ndarray, sensor: np.ndarray | int = 0) -> int:
    with PlyStreamWriter(path) as w:
        w.write(xyz, sensor)
    return w.n


def read_ply(path, mmap: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """Read a PLY produced by this writer. Returns (xyz float32 [N,3], sensor uint8 [N])."""
    rows = read_rows(path, mmap=mmap)
    xyz = np.stack([rows["x"], rows["y"], rows["z"]], axis=1)
    return xyz, np.asarray(rows["s"])


def read_rows(path, mmap: bool = False) -> np.ndarray:
    with open(path, "rb") as f:
        head = b""
        while not head.endswith(b"end_header\n"):
            line = f.readline()
            if not line:
                raise ValueError("bad ply header")
            head += line
    n = int([ln for ln in head.decode("ascii").splitlines() if ln.startswith("element vertex")][0].split()[2])
    if mmap and n > 0:
        return np.memmap(path, dtype=ROW_DTYPE, mode="r", offset=len(head), shape=(n,))
    return np.fromfile(path, dtype=ROW_DTYPE, count=n, offset=len(head))
