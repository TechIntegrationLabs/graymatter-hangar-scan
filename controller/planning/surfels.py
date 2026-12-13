"""Planning model of the object, built ONLY from the controller's own measured points.

A surfel = one occupied voxel (default 0.15 m) with a centroid, a unit normal (PCA, oriented
toward the sensors that saw it) and a coverage bitmap. It is used for planning (where to
look next) and for the controller's *estimated* coverage. It is never exported: output
points are always raw measurements (fusion/export.py).

Coverage is measured, not counted. Each surfel owns a 2-D bitmap of cells (2.5 mm by
default, `sweep.coverage_cell_m`) in the axis plane most parallel to its surface:
  bit 0  "seen"  a measured point fell in the cell (any quality)
  bit 1  "good"  a point within the sigma budget fell in the cell
How many cells the surface really occupies is decided per 25 mm block of the bitmap:
  * a block that has been scanned densely is "resolved": its extent is the morphological
    closing of its seen cells (holes up to ~1 cm bridged, outline not grown), so a sliver of
    surface that only clips the voxel can be finished;
  * a block with only a few stray returns (a coarse discovery scan) is assumed to be full
    of surface until a dense scan says otherwise, so a half-scanned patch reads as half done.
  covered fraction = good cells / expected cells.
Counting points instead would call a patch finished once one corner had been scanned three
times over.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

GRID = 60  # default bitmap cells per voxel edge
NB = 6  # blocks per voxel edge (25 mm at the default voxel)
SEEN, GOOD = 1, 2
MIN_AXIS_POINTS = 12  # points needed before a surfel's projection axis is fixed
_CLOSE = np.ones((1, 5, 5), bool)
RESOLVED_FRACTION = 0.10  # share of a block's cells that must be seen for its extent to be trusted


def grid_for(voxel: float, cell: float) -> int:
    """Bitmap size for a wanted cell size: the nearest multiple of NB cells per voxel edge."""
    return max(NB, NB * int(round(voxel / cell / NB)))


def _vox_keys(pts: np.ndarray, size: float) -> np.ndarray:
    return np.floor(pts / size).astype(np.int64)


def _pack(keys: np.ndarray) -> np.ndarray:
    k = keys + (1 << 20)
    return (k[:, 0] << 42) | (k[:, 1] << 21) | k[:, 2]


def _grow(a: np.ndarray, n: int) -> np.ndarray:
    """Return `a` with room for at least n rows (amortised growth, zero filled)."""
    if n <= len(a):
        return a
    cap = max(n, int(len(a) * 1.5) + 64)
    out = np.zeros((cap, *a.shape[1:]), a.dtype)
    out[: len(a)] = a
    return out


@dataclass
class SurfelModel:
    voxel: float = 0.15
    s_target: float = 0.0025
    grid: int = GRID

    def __post_init__(self):
        self.index: dict[int, int] = {}
        self.n = 0
        self.sum = np.zeros((0, 3))
        self.sumsq = np.zeros((0, 3, 3))
        self.count = np.zeros(0, np.int64)
        self.view = np.zeros((0, 3))  # sum of unit vectors surfel -> sensor
        self.origin = np.zeros((0, 3))  # voxel min corner
        self.axis = np.zeros(0, np.int8)  # projection axis, -1 = not fixed yet
        self.bits = np.zeros((0, self.grid, self.grid), np.uint8)
        self.n_good = np.zeros(0, np.int64)
        self.n_patch = np.zeros(0, np.int64)
        # times a station aimed at this surfel without finishing it, per carrier kind (rover, crane):
        # a patch the rovers cannot finish from the floor may still be easy from above
        self.tries = np.zeros((0, 2), np.int16)
        self._dirty: set[int] = set()
        self._cache = None

    @property
    def cell(self) -> float:
        return self.voxel / self.grid

    # ------------------------------------------------------------------ building
    def _ensure(self, packed: np.ndarray, keys: np.ndarray) -> np.ndarray:
        ids = np.empty(len(packed), np.int64)
        new = []
        for i, p in enumerate(packed.tolist()):
            j = self.index.get(p)
            if j is None:
                j = self.n + len(new)
                self.index[p] = j
                new.append(i)
            ids[i] = j
        if new:
            n0, n1 = self.n, self.n + len(new)
            for name in ("sum", "sumsq", "count", "view", "origin", "axis", "bits", "n_good", "n_patch", "tries"):
                setattr(self, name, _grow(getattr(self, name), n1))
            self.origin[n0:n1] = keys[new] * self.voxel
            self.axis[n0:n1] = -1
            self.n = n1
        return ids

    def _normals_for(self, ids: np.ndarray) -> np.ndarray:
        n = np.maximum(self.count[ids], 1)[:, None]
        c = self.sum[ids] / n
        cov = self.sumsq[ids] / n[:, :, None] - c[:, :, None] * c[:, None, :]
        _, V = np.linalg.eigh(cov)
        return V[:, :, 0]

    def add_points(self, world: np.ndarray, sensor_origin: np.ndarray, sigma: np.ndarray | None = None,
                   sigma_max: float = 0.0015, max_geom_pts: int = 400_000) -> None:
        """Integrate measured world points from one capture.

        Geometry (centroid/normal) uses a random subsample; coverage bitmaps use all points."""
        world = np.asarray(world, np.float64)
        if len(world) == 0:
            return
        keys = _vox_keys(world, self.voxel)
        packed = _pack(keys)
        uk, first, inv = np.unique(packed, return_index=True, return_inverse=True)
        uid = self._ensure(uk, keys[first])
        ids = uid[inv.ravel()]
        # geometry from a subsample
        rng = np.random.default_rng(self.n)
        sel = rng.choice(len(world), max_geom_pts, replace=False) if len(world) > max_geom_pts \
            else np.arange(len(world))
        w, i = world[sel], ids[sel]
        np.add.at(self.sum, i, w)
        np.add.at(self.sumsq, i, w[:, :, None] * w[:, None, :])
        np.add.at(self.count, i, 1)
        v = np.asarray(sensor_origin, float)[None, :] - w
        v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-12
        np.add.at(self.view, i, v)
        # fix the projection axis of surfels that now have enough points
        todo = uid[(self.axis[uid] < 0) & (self.count[uid] >= MIN_AXIS_POINTS)]
        if len(todo):
            self.axis[todo] = np.argmax(np.abs(self._normals_for(todo)), axis=1)
        # coverage bitmaps
        ax = self.axis[ids]
        has = ax >= 0
        if has.any():
            pi, pa = ids[has], ax[has]
            local = np.clip(((world[has] - self.origin[pi]) / self.cell).astype(np.int64), 0, self.grid - 1)
            u = np.where(pa == 0, local[:, 1], local[:, 0])
            vv = np.where(pa == 2, local[:, 1], local[:, 2])
            flag = np.full(len(pi), SEEN, np.uint8)
            if sigma is not None:
                flag[np.asarray(sigma)[has] <= sigma_max] |= GOOD
            np.bitwise_or.at(self.bits, (pi, u, vv), flag)
            self._dirty.update(np.unique(pi).tolist())
        self._cache = None

    def _refresh(self) -> None:
        if not self._dirty:
            return
        ids = np.fromiter(self._dirty, np.int64, len(self._dirty))
        self._dirty.clear()
        for s in range(0, len(ids), 4096):
            k = ids[s:s + 4096]
            b = self.bits[k]
            seen = (b & SEEN) > 0
            patch = ndimage.binary_erosion(ndimage.binary_dilation(seen, _CLOSE), _CLOSE, border_value=1) | seen
            blk = self.grid // NB
            seen_b = seen.reshape(len(k), NB, blk, NB, blk).sum(axis=(2, 4))
            patch_b = patch.reshape(len(k), NB, blk, NB, blk).sum(axis=(2, 4))
            resolved = seen_b >= RESOLVED_FRACTION * blk * blk
            expected = np.where(resolved, patch_b, np.where(seen_b > 0, blk * blk, 0))
            self.n_patch[k] = expected.sum(axis=(1, 2))
            self.n_good[k] = ((b & GOOD) > 0).sum(axis=(1, 2))

    # ------------------------------------------------------------------ derived
    def arrays(self):
        """centres [M,3], normals [M,3], area [M], covered_fraction [M], valid [M]."""
        if self._cache is not None:
            return self._cache
        self._refresh()
        m = self.n
        n = np.maximum(self.count[:m], 1)[:, None]
        c = self.sum[:m] / n
        cov = self.sumsq[:m] / n[:, :, None] - c[:, :, None] * c[:, None, :]
        _, V = np.linalg.eigh(cov)
        normals = V[:, :, 0].copy()
        flip = np.einsum("ij,ij->i", normals, self.view[:m]) < 0
        normals[flip] *= -1
        axis = self.axis[:m]
        has = axis >= 0
        # the bitmap is a projection: divide by the normal's component along the projection axis
        proj = np.ones(m)
        proj[has] = np.clip(np.abs(normals[has, axis[has]]), 0.5, 1.0)
        area = np.where(has, self.n_patch[:m] * self.cell**2 / proj, self.voxel**2)
        frac = np.where(has, self.n_good[:m] / np.maximum(self.n_patch[:m], 1), 0.0)
        valid = self.count[:m] >= 3
        self._cache = (c, normals, area, np.minimum(frac, 1.0), valid)
        return self._cache

    def mark_tried(self, ids: np.ndarray, kind: int = 0) -> None:
        self.tries[np.asarray(ids, np.int64), kind] += 1

    def worth_trying(self, max_tries: int = 3, kind: int = 0) -> np.ndarray:
        return self.tries[: self.n, kind] < max_tries

    def estimated_coverage(self) -> dict:
        c, nrm, area, frac, valid = self.arrays()
        a = area[valid]
        return {
            "surfels": int(valid.sum()),
            "estimated_area_m2": float(a.sum()),
            "estimated_well_sampled_m2": float((a * frac[valid]).sum()),
            "estimated_fraction": float((a * frac[valid]).sum() / max(a.sum(), 1e-9)),
            "cell_m": self.cell,
            "label": "estimated by the controller from its own measurements (not ground truth)",
        }

    def occupancy_points(self) -> np.ndarray:
        c, _, _, _, valid = self.arrays()
        return c[valid]

    def kdtree(self) -> cKDTree:
        return cKDTree(self.occupancy_points())
