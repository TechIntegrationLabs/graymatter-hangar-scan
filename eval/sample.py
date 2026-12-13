"""Area-weighted ground-truth surface sampling (never face centroids)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import trimesh

DEFAULT_MIN_SAMPLES = 1_000_000
DEFAULT_MAX_SAMPLES = 5_000_000
TARGET_SPACING_M = 2e-3


@dataclass
class Samples:
    points: np.ndarray  # float64 [N,3]
    normals: np.ndarray  # float32 [N,3] face normals (outward when the mesh is closed + consistent)
    face_ids: np.ndarray  # int64 [N]
    seed: int
    area_m2: float


def default_sample_count(area_m2: float, lo: int = DEFAULT_MIN_SAMPLES, hi: int = DEFAULT_MAX_SAMPLES) -> int:
    n = int(np.ceil(area_m2 / TARGET_SPACING_M**2))
    return int(min(max(n, lo), hi))


def load_mesh(path) -> trimesh.Trimesh:
    m = trimesh.load(str(path), force="mesh", process=False)
    if not isinstance(m, trimesh.Trimesh):
        raise ValueError("object file did not load as a single mesh")
    return m


def oriented_face_normals(mesh: trimesh.Trimesh) -> tuple[np.ndarray, bool]:
    """Return (normals, reliable). Reliable means the mesh is consistently wound so
    normals point outward (flipped if the signed volume is negative)."""
    n = np.asarray(mesh.face_normals, dtype=np.float64).copy()
    reliable = bool(mesh.is_winding_consistent)
    if reliable:
        with np.errstate(all="ignore"):
            vol = float(mesh.volume)
        if np.isfinite(vol) and vol < 0:
            n = -n
    return n, reliable


def sample_surface(mesh: trimesh.Trimesh, n: int, seed: int = 2026) -> Samples:
    """Uniform barycentric samples on triangles, chosen proportionally to triangle area."""
    tri = np.asarray(mesh.triangles, dtype=np.float64)
    area = np.asarray(mesh.area_faces, dtype=np.float64)
    total = float(area.sum())
    if total <= 0 or n <= 0:
        raise ValueError("object has no surface area")
    rng = np.random.default_rng(seed)
    cum = np.cumsum(area)
    cum /= cum[-1]
    fid = np.minimum(np.searchsorted(cum, rng.random(n)), len(area) - 1)
    u = rng.random(n)
    v = rng.random(n)
    flip = u + v > 1.0
    u[flip], v[flip] = 1.0 - u[flip], 1.0 - v[flip]
    t = tri[fid]
    pts = t[:, 0] + u[:, None] * (t[:, 1] - t[:, 0]) + v[:, None] * (t[:, 2] - t[:, 0])
    normals, _ = oriented_face_normals(mesh)
    return Samples(
        points=pts, normals=normals[fid].astype(np.float32), face_ids=fid, seed=seed, area_m2=total
    )
