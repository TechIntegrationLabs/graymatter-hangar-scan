"""Region-of-interest discovery from foreground points seen at several stations.

Points are voxel-thinned per station (real points kept, no averaging), clustered as
connected cells of a grid one cluster radius wide, and a cluster is accepted when it is
seen from several stations or is large enough from one station (tiny objects).
The ROI is the padded axis-aligned box of the accepted clusters, clipped to the floor area.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from common.hangar_map import EAVES_Z, FLOOR_X, FLOOR_Y

VOXEL_M = 0.05


def voxel_thin(points: np.ndarray, voxel: float = VOXEL_M) -> tuple[np.ndarray, np.ndarray]:
    """One real point per voxel (the first one). Returns (points, raw count per voxel)."""
    pts = np.asarray(points, np.float32).reshape(-1, 3)
    if len(pts) == 0:
        return pts, np.zeros(0, np.int64)
    k = np.floor(pts.astype(np.float64) / voxel).astype(np.int64)
    k -= k.min(0)
    dims = k.max(0) + 1
    key = (k[:, 0] * dims[1] + k[:, 1]) * dims[2] + k[:, 2]
    _, first, counts = np.unique(key, return_index=True, return_counts=True)
    return pts[first], counts.astype(np.int64)


@dataclass
class RoiResult:
    ok: bool
    aabb_min: np.ndarray = field(default_factory=lambda: np.zeros(3))
    aabb_max: np.ndarray = field(default_factory=lambda: np.zeros(3))
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.float32))
    n_clusters: int = 0
    n_rejected: int = 0
    message: str = ""

    @property
    def centre(self) -> np.ndarray:
        if len(self.points):
            return self.points.mean(0).astype(float)
        return 0.5 * (self.aabb_min + self.aabb_max)

    @property
    def footprint(self) -> tuple[np.ndarray, np.ndarray]:
        return self.aabb_min[:2], self.aabb_max[:2]


class RoiAccumulator:
    def __init__(self, cluster_eps_m=0.35, min_cluster_points=30, persistence_views=2,
                 roi_pad_m=0.5, single_view_points=500, voxel_m=VOXEL_M):
        self.eps = cluster_eps_m
        self.min_pts = int(min_cluster_points)
        self.views = int(persistence_views)
        self.pad = roi_pad_m
        self.single_view_points = int(single_view_points)
        self.voxel = voxel_m
        self._pts: list[np.ndarray] = []
        self._cnt: list[np.ndarray] = []
        self._sta: list[np.ndarray] = []
        self._stations: dict = {}
        self._kept: tuple[np.ndarray, np.ndarray] | None = None  # box of accepted points
        self._last: RoiResult | None = None  # valid until new points arrive

    @classmethod
    def from_config(cls, cfg: dict) -> RoiAccumulator:
        d = cfg.get("discovery", cfg)
        return cls(d.get("cluster_eps_m", 0.35), d.get("min_cluster_points", 30),
                   d.get("persistence_views", 2), d.get("roi_pad_m", 0.5))

    @property
    def n_stations(self) -> int:
        return len(self._stations)

    def add(self, station_id, *point_sets: np.ndarray) -> None:
        pts = np.concatenate([np.asarray(p, np.float32).reshape(-1, 3) for p in point_sets]) \
            if point_sets else np.zeros((0, 3), np.float32)
        thin, cnt = voxel_thin(pts, self.voxel)
        idx = self._stations.setdefault(station_id, len(self._stations))
        if len(thin) and self._kept is not None:
            # Accepted clusters stay accepted, so a point inside their box cannot move the box.
            out = ((thin < self._kept[0]) | (thin > self._kept[1])).any(1)
            thin, cnt = thin[out], cnt[out]
        if len(thin):
            self._pts.append(thin)
            self._cnt.append(cnt)
            self._sta.append(np.full(len(thin), idx, np.int32))
            self._last = None

    def _labels(self, pts: np.ndarray) -> np.ndarray:
        """Cluster label per point, -1 for noise. A grid version of DBSCAN.

        Cells are half a cluster radius wide. A cell is dense when it and its neighbours hold
        about as many points as DBSCAN asks for inside one radius. Dense cells closer than a
        radius join into one cluster, cells next to a dense cell belong to it, and everything
        else is noise. Without the density test a thin streak of stray returns along a wall
        would count as a cluster."""
        from scipy import ndimage

        h = self.eps / 2.0
        k = np.floor(pts.astype(np.float64) / h).astype(np.int64)
        k -= k.min(0) - 1
        n = np.zeros(tuple(k.max(0) + 2), np.float32)
        np.add.at(n, (k[:, 0], k[:, 1], k[:, 2]), 1.0)
        near = ndimage.uniform_filter(n, size=3, mode="constant") * 27.0
        # the 3x3x3 block covers about 0.7 of the surface area a radius-eps ball does
        core = (n > 0) & (near >= 0.7 * self.min_pts - 0.5)
        reach = ndimage.binary_dilation(core, structure=np.ones((3, 3, 3), bool))
        lab, _ = ndimage.label(reach, structure=np.ones((3, 3, 3), bool))
        return lab[k[:, 0], k[:, 1], k[:, 2]] - 1

    def compute(self) -> RoiResult:
        if self._last is not None:
            return self._last
        if not self._pts:
            return RoiResult(False, message="no foreground points")
        pts = np.concatenate(self._pts)
        cnt = np.concatenate(self._cnt)
        sta = np.concatenate(self._sta)
        self._pts, self._cnt, self._sta = [pts], [cnt], [sta]
        if len(pts) < self.min_pts:
            return RoiResult(False, message="too few foreground points")
        labels = self._labels(pts)
        dense = labels >= 0
        pts, cnt, sta, labels = pts[dense], cnt[dense], sta[dense], labels[dense]
        if len(pts) == 0:
            return RoiResult(False, n_clusters=0, message="no dense cluster")
        n_lab = int(labels.max()) + 1
        n_sta = len(self._stations)
        size = np.bincount(labels, minlength=n_lab)
        raw = np.bincount(labels * n_sta + sta, weights=cnt, minlength=n_lab * n_sta).reshape(n_lab, n_sta)
        views = (raw > 0).sum(1)
        big = size >= self.min_pts
        good = big & ((views >= self.views) | (raw.max(1) >= self.single_view_points))
        n_ok, n_bad = int(good.sum()), int((big & ~good).sum())
        keep = good[labels]
        if not keep.any():
            return RoiResult(False, n_clusters=0, n_rejected=n_bad, message="no persistent cluster")
        kp = pts[keep]
        self._kept = (kp.min(0), kp.max(0))
        lo = kp.min(0).astype(float) - self.pad
        hi = kp.max(0).astype(float) + self.pad
        lo[0], hi[0] = max(lo[0], FLOOR_X[0]), min(hi[0], FLOOR_X[1])
        lo[1], hi[1] = max(lo[1], FLOOR_Y[0]), min(hi[1], FLOOR_Y[1])
        lo[2], hi[2] = max(lo[2], 0.0), min(hi[2], EAVES_Z)
        self._last = RoiResult(True, lo, hi, kp, n_ok, n_bad)
        return self._last
