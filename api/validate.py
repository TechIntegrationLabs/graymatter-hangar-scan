"""STL validation for uploaded objects.

The object's coordinates ARE its world placement (metres, +Z up), so the bounding box must fit
inside the hangar interior. Returns a plain dict for the job record; raises ValidationError with a
message that is safe to show to the uploader.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

HANGAR_BOUNDS = {"x": (-40.0, 40.0), "y": (-36.0, 36.0), "z": (-0.05, 24.0)}
MAX_TRIANGLES = 5_000_000
MIN_TRIANGLES = 4
MIN_AREA_M2 = 1e-6


class ValidationError(ValueError):
    pass


def _binary_triangle_count(path: Path) -> int | None:
    """Triangle count if the file is a well-formed binary STL (size matches header), else None."""
    size = path.stat().st_size
    if size < 84:
        return None
    with open(path, "rb") as f:
        f.seek(80)
        (n,) = struct.unpack("<I", f.read(4))
    return n if size == 84 + 50 * n else None


def validate_stl(path: Path) -> dict:
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise ValidationError("The uploaded file is empty.")
    n_bin = _binary_triangle_count(path)
    if n_bin is not None and n_bin > MAX_TRIANGLES:
        raise ValidationError(f"The mesh has {n_bin:,} triangles; the limit is {MAX_TRIANGLES:,}.")
    try:
        import trimesh

        mesh = trimesh.load(str(path), file_type="stl", force="mesh", process=False)
        tris = np.asarray(mesh.triangles, dtype=np.float64)
    except Exception as e:  # noqa: BLE001
        raise ValidationError(f"The file could not be parsed as an STL (binary or ASCII): {type(e).__name__}.") from e
    n = int(len(tris))
    if n < MIN_TRIANGLES:
        raise ValidationError(f"The mesh has {n} triangles; at least {MIN_TRIANGLES} are required.")
    if n > MAX_TRIANGLES:
        raise ValidationError(f"The mesh has {n:,} triangles; the limit is {MAX_TRIANGLES:,}.")
    if not np.isfinite(tris).all():
        raise ValidationError("The mesh contains NaN or infinite coordinates.")
    lo = tris.reshape(-1, 3).min(axis=0)
    hi = tris.reshape(-1, 3).max(axis=0)
    cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    area = float(0.5 * np.linalg.norm(cross, axis=1).sum())
    if not np.isfinite(area) or area < MIN_AREA_M2:
        raise ValidationError("The mesh has zero surface area (all triangles are degenerate).")
    for i, ax in enumerate("xyz"):
        a, b = HANGAR_BOUNDS[ax]
        if lo[i] < a or hi[i] > b:
            raise ValidationError(
                f"The object lies outside the hangar interior on {ax}: it spans [{lo[i]:.2f}, {hi[i]:.2f}] m but "
                f"must stay within [{a}, {b}] m. Coordinates are used as world placement in metres (+Z up, "
                "origin at hangar floor centre); do not export in millimetres or inches."
            )
    return {
        "triangles": n,
        "bbox_min": [round(float(v), 4) for v in lo],
        "bbox_max": [round(float(v), 4) for v in hi],
        "bbox_size": [round(float(v), 4) for v in (hi - lo)],
        "area_m2": round(area, 4),
        "format": "binary" if n_bin is not None else "ascii",
    }
