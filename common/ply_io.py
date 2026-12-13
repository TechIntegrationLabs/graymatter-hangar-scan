"""Streaming PLY I/O for very large point clouds (up to ~2e8 points).

Format written: binary little endian, ``float x, y, z`` + ``uchar sensor_id`` (13 bytes/vertex),
world frame, metres. The vertex count is patched into a fixed-size header on close, so the
writer never needs the whole cloud in memory. The reader parses any binary_little_endian PLY with
scalar vertex properties and memory-maps the vertex block.

Must not import sim / eval / audit / controller.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np

HEADER_BYTES = 256  # fixed so the count can be patched in place
VERTEX_DTYPE = np.dtype([("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("sensor_id", "u1")])

_PLY_TYPES = {
    "char": "i1",
    "int8": "i1",
    "uchar": "u1",
    "uint8": "u1",
    "short": "<i2",
    "int16": "<i2",
    "ushort": "<u2",
    "uint16": "<u2",
    "int": "<i4",
    "int32": "<i4",
    "uint": "<u4",
    "uint32": "<u4",
    "float": "<f4",
    "float32": "<f4",
    "double": "<f8",
    "float64": "<f8",
}


def _header(n: int) -> bytes:
    base = [
        "ply",
        "format binary_little_endian 1.0",
        "comment hangar-scan output, metres, world frame",
        f"element vertex {n}",
        "property float x",
        "property float y",
        "property float z",
        "property uchar sensor_id",
    ]
    tail = "end_header\n"
    body = "\n".join(base) + "\n"
    pad = HEADER_BYTES - len(body) - len(tail)
    if pad < 9:
        raise ValueError("header padding too small")
    body += "comment " + " " * (pad - 9) + "\n"
    out = (body + tail).encode("ascii")
    assert len(out) == HEADER_BYTES
    return out


class PlyWriter:
    """Chunked streaming writer. Use as a context manager; call ``write(xyz, sensor_id)``."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._f = open(self.path, "wb")  # noqa: SIM115
        self._f.write(_header(0))
        self.n = 0

    def write(self, xyz: np.ndarray, sensor_id: np.ndarray | int = 0) -> None:
        xyz = np.asarray(xyz)
        if xyz.size == 0:
            return
        if xyz.ndim != 2 or xyz.shape[1] != 3:
            raise ValueError("xyz must be [N,3]")
        rec = np.empty(len(xyz), dtype=VERTEX_DTYPE)
        rec["x"], rec["y"], rec["z"] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
        rec["sensor_id"] = sensor_id
        self._f.write(rec.tobytes())
        self.n += len(xyz)

    def close(self) -> None:
        if self._f.closed:
            return
        self._f.flush()
        self._f.seek(0)
        self._f.write(_header(self.n))
        self._f.close()

    def __enter__(self) -> PlyWriter:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def write_ply(path: str | Path, xyz: np.ndarray, sensor_id: np.ndarray | int = 0, chunk: int = 4_000_000):
    """Convenience: write an in-memory cloud in chunks."""
    with PlyWriter(path) as w:
        for i in range(0, len(xyz), chunk):
            sid = sensor_id[i : i + chunk] if isinstance(sensor_id, np.ndarray) else sensor_id
            w.write(xyz[i : i + chunk], sid)


class PlyReader:
    """Memory-mapped reader. ``.records`` is a structured memmap; ``.xyz(a, b)`` returns float32 [n,3]."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        with open(self.path, "rb") as f:
            head = b""
            while True:
                line = f.readline()
                if not line:
                    raise ValueError("PLY header not terminated")
                head += line
                if line.strip() == b"end_header":
                    break
                if len(head) > 1 << 16:
                    raise ValueError("PLY header too large")
            self.offset = f.tell()
        n = 0
        props: list[tuple[str, str]] = []
        fmt = None
        in_vertex = False
        for ln in head.decode("ascii", "replace").splitlines():
            t = ln.split()
            if not t:
                continue
            if t[0] == "format":
                fmt = t[1]
            elif t[0] == "element":
                in_vertex = t[1] == "vertex"
                if in_vertex:
                    n = int(t[2])
                elif int(t[2]) > 0:
                    raise ValueError(f"unsupported extra element {t[1]}")
            elif t[0] == "property" and in_vertex:
                if t[1] == "list":
                    raise ValueError("list properties unsupported on vertex")
                props.append((t[2], _PLY_TYPES[t[1]]))
        if fmt != "binary_little_endian":
            raise ValueError(f"only binary_little_endian PLY supported (got {fmt})")
        self.n = n
        self.dtype = np.dtype(props)
        for c in ("x", "y", "z"):
            if c not in self.dtype.names:
                raise ValueError(f"PLY lacks {c}")
        size = self.path.stat().st_size - self.offset
        if size < n * self.dtype.itemsize:
            raise ValueError("PLY truncated")
        self._mm = (
            np.memmap(self.path, dtype=self.dtype, mode="r", offset=self.offset, shape=(n,)) if n else None
        )

    def __len__(self) -> int:
        return self.n

    @property
    def records(self) -> np.ndarray:
        return self._mm if self._mm is not None else np.empty(0, dtype=self.dtype)

    def xyz(self, start: int = 0, stop: int | None = None) -> np.ndarray:
        stop = self.n if stop is None else min(stop, self.n)
        if stop <= start:
            return np.empty((0, 3), dtype=np.float32)
        r = self._mm[start:stop]
        return np.stack([r["x"], r["y"], r["z"]], axis=1).astype(np.float32, copy=False)

    def sensor_id(self, start: int = 0, stop: int | None = None) -> np.ndarray:
        stop = self.n if stop is None else min(stop, self.n)
        if "sensor_id" not in self.dtype.names or stop <= start:
            return np.zeros(max(0, stop - start), dtype=np.uint8)
        return np.asarray(self._mm[start:stop]["sensor_id"])

    def iter_xyz(self, chunk: int = 4_000_000) -> Iterator[tuple[int, np.ndarray]]:
        for a in range(0, self.n, chunk):
            yield a, self.xyz(a, a + chunk)

    def close(self) -> None:
        self._mm = None


def read_xyz(path: str | Path) -> np.ndarray:
    """Load a whole (small) cloud."""
    return PlyReader(path).xyz()
