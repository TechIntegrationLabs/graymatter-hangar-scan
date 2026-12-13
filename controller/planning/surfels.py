"""Planning model of the object, built ONLY from the controller's own measured points.

A surfel = one occupied voxel (default 0.15 m) with a centroid, a unit normal (PCA, oriented
toward the sensors that saw it), an area estimate and a coverage state. It is used for
planning (where to look next) and for the controller's *estimated* coverage. It is never
exported: output points are always raw measurements (fusion/export.py).

Coverage state per surfel: `good` = number of measured points whose predicted world sigma is
within budget; the surfel's estimated covered fraction is min(1, good * s_target^2 / area).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree


def _vox_keys(pts: np.ndarray, size: float) -> np.ndarray:
    return np.floor(pts / size).astype(np.int64)


def _pack(keys: np.ndarray) -> np.ndarray:
    k = keys + (1 << 20)
    return (k[:, 0] << 42) | (k[:, 1] << 21) | k[:, 2]


@dataclass
class SurfelModel:
    voxel: float = 0.15
    s_target: float = 0.0025

    def __post_init__(self):
        self.index: dict[int, int] = {}
        self.sum = np.zeros((0, 3))
        self.sumsq = np.zeros((0, 3, 3))
        self.count = np.zeros(0, np.int64)
        self.view = np.zeros((0, 3))  # sum of unit vectors surfel -> sensor
        self.good = np.zeros(0, np.float64)
        self._cache = None

    # ------------------------------------------------------------------ building
    def _ensure(self, keys: np.ndarray) -> np.ndarray:
        packed = _pack(keys)
        ids = np.empty(len(packed), np.int64)
        new = []
        for i, p in enumerate(packed):
            j = self.index.get(int(p))
            if j is None:
                j = len(self.index)
                self.index[int(p)] = j
                new.append(j)
            ids[i] = j
        if new:
            n = len(new)
            self.sum = np.vstack([self.sum, np.zeros((n, 3))])
            self.sumsq = np.concatenate([self.sumsq, np.zeros((n, 3, 3))])
            self.count = np.concatenate([self.count, np.zeros(n, np.int64)])
            self.view = np.vstack([self.view, np.zeros((n, 3))])
            self.good = np.concatenate([self.good, np.zeros(n)])
        return ids

    def add_points(self, world: np.ndarray, sensor_origin: np.ndarray, sigma: np.ndarray | None = None,
                   sigma_max: float = 0.0015, max_geom_pts: int = 400_000) -> None:
        """Integrate measured world points from one capture.

        Geometry (centroid/normal) uses a random subsample; coverage counts use all points."""
        world = np.asarray(world, np.float64)
        if len(world) == 0:
            return
        keys = _vox_keys(world, self.voxel)
        uk, inv = np.unique(keys, axis=0, return_inverse=True)
        inv = inv.ravel()
        ids = self._ensure(uk)[inv]
        # coverage counts (all points within sigma budget)
        if sigma is not None:
            ok = np.asarray(sigma) <= sigma_max
            np.add.at(self.good, ids[ok], 1.0)
        # geometry from a subsample
        rng = np.random.default_rng(len(self.index))
        sel = rng.choice(len(world), min(len(world), max_geom_pts), replace=False) if len(world) > max_geom_pts \
            else np.arange(len(world))
        w, i = world[sel], ids[sel]
        np.add.at(self.sum, i, w)
        np.add.at(self.sumsq, i, w[:, :, None] * w[:, None, :])
        np.add.at(self.count, i, 1)
        v = sensor_origin[None, :] - w
        v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-12
        np.add.at(self.view, i, v)
        self._cache = None

    # ------------------------------------------------------------------ derived
    def arrays(self):
        """centres [M,3], normals [M,3], area [M], covered_fraction [M], valid [M]."""
        if self._cache is not None:
            return self._cache
        n = np.maximum(self.count, 1)[:, None]
        c = self.sum / n
        cov = self.sumsq / n[:, :, None] - c[:, :, None] * c[:, None, :]
        w, V = np.linalg.eigh(cov)
        normals = V[:, :, 0]
        flip = np.einsum("ij,ij->i", normals, self.view) < 0
        normals[flip] *= -1
        planar = (w[:, 0] < 0.25 * np.maximum(w[:, 1], 1e-12)) & (self.count >= 6)
        # area: in-plane extent of the voxel, capped at voxel^2 * 1.5
        ext = 4.0 * np.sqrt(np.maximum(w[:, 1], 0) * np.maximum(w[:, 2], 0))
        area = np.clip(ext, 0.25 * self.voxel**2, 1.5 * self.voxel**2)
        area[~planar] = self.voxel**2
        frac = np.minimum(1.0, self.good * self.s_target**2 / area)
        valid = self.count >= 3
        self._cache = (c, normals, area, frac, valid)
        return self._cache

    def estimated_coverage(self) -> dict:
        c, nrm, area, frac, valid = self.arrays()
        a = area[valid]
        return {
            "surfels": int(valid.sum()),
            "estimated_area_m2": float(a.sum()),
            "estimated_well_sampled_m2": float((a * frac[valid]).sum()),
            "estimated_fraction": float((a * frac[valid]).sum() / max(a.sum(), 1e-9)),
            "label": "estimated by the controller from its own measurements (not ground truth)",
        }

    def occupancy_points(self) -> np.ndarray:
        c, _, _, _, valid = self.arrays()
        return c[valid]

    def kdtree(self) -> cKDTree:
        return cKDTree(self.occupancy_points())
