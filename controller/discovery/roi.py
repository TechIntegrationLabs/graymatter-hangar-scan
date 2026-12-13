"""Region-of-interest discovery from foreground points seen at several stations.

Points are voxel-thinned per station (real points kept, no averaging), clustered with
DBSCAN, and a cluster is accepted when it is seen from several stations or is large
enough from one station (tiny objects). The ROI is the padded axis-aligned box of the
accepted clusters, clipped to the floor area.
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
        if len(thin):
            self._pts.append(thin)
            self._cnt.append(cnt)
            self._sta.append(np.full(len(thin), idx, np.int32))

    def compute(self) -> RoiResult:
        import open3d as o3d

        if not self._pts:
            return RoiResult(False, message="no foreground points")
        pts = np.concatenate(self._pts)
        cnt = np.concatenate(self._cnt)
        sta = np.concatenate(self._sta)
        if len(pts) < self.min_pts:
            return RoiResult(False, message="too few foreground points")
        pcd = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(pts.astype(np.float64)))
        labels = np.asarray(pcd.cluster_dbscan(eps=self.eps, min_points=self.min_pts, print_progress=False))
        keep = np.zeros(len(pts), bool)
        n_ok = n_bad = 0
        for lab in range(labels.max() + 1 if len(labels) and labels.max() >= 0 else 0):
            m = labels == lab
            views = len(np.unique(sta[m]))
            per_station = np.bincount(sta[m], weights=cnt[m]) if m.any() else np.zeros(1)
            if views >= self.views or per_station.max() >= self.single_view_points:
                keep |= m
                n_ok += 1
            else:
                n_bad += 1
        if not keep.any():
            return RoiResult(False, n_clusters=0, n_rejected=n_bad, message="no persistent cluster")
        kp = pts[keep]
        lo = kp.min(0).astype(float) - self.pad
        hi = kp.max(0).astype(float) + self.pad
        lo[0], hi[0] = max(lo[0], FLOOR_X[0]), min(hi[0], FLOOR_X[1])
        lo[1], hi[1] = max(lo[1], FLOOR_Y[0]), min(hi[1], FLOOR_Y[1])
        lo[2], hi[2] = max(lo[2], 0.0), min(hi[2], EAVES_Z)
        return RoiResult(True, lo, hi, kp, n_ok, n_bad)
