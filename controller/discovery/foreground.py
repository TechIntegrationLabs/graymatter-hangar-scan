"""Foreground extraction: returns that are in front of the known hangar surface.

For each coarse-scan return the expected hangar range along the same ray is cast against
the public hangar map. A return that is clearly shorter AND not on the hangar surface AND
not a surveyed target sphere is foreground (candidate object point). A second path finds
very flat objects lying on the floor (a 5 mm plate), which never satisfy the margin test.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from common.hangar_map import FLOOR_X, FLOOR_Y, HangarMap
from contracts.messages import PointBatch
from controller.localization.station import StationPose, sensor_to_world

TARGET_EXCLUDE_M = 0.12
FLOOR_BAND_M = 0.25


@dataclass
class ForegroundResult:
    fg_mask: np.ndarray  # bool [N]
    floor_mask: np.ndarray  # bool [N]
    fg_points: np.ndarray  # float32 [M,3] world
    floor_points: np.ndarray  # float32 [K,3] world
    world: np.ndarray  # float32 [N,3] all points in world frame

    @property
    def points(self) -> np.ndarray:
        m = self.fg_mask | self.floor_mask
        return self.world[m]


def extract_foreground(
    batch: PointBatch,
    station: StationPose,
    hangar: HangarMap,
    target_xyz: np.ndarray | None = None,
    margin_m: float = 0.08,
    min_range_m: float = 0.5,
    chunk: int = 2_000_000,
) -> ForegroundResult:
    xyz = np.asarray(batch.xyz, np.float32).reshape(-1, 3)
    q = np.asarray(batch.quality, np.float64)
    n = len(xyz)
    world = sensor_to_world(station.T_world_sensor, xyz)
    fg = np.zeros(n, bool)
    fl = np.zeros(n, bool)
    if n == 0 or not station.ok:
        return ForegroundResult(fg, fl, world[:0], world[:0], world)

    origin = station.T_world_sensor[:3, 3]
    Rm = station.T_world_sensor[:3, :3]
    tree = cKDTree(np.asarray(target_xyz, float)) if target_xyz is not None and len(target_xyz) else None

    for s in range(0, n, chunk):
        e = min(n, s + chunk)
        p = xyz[s:e].astype(np.float64)
        r = np.linalg.norm(p, axis=1)
        valid = (r >= min_range_m) & np.isfinite(r)
        # mixed-pixel returns at depth edges float in free space: never evidence of an object
        valid &= ~np.asarray(batch.mixed[s:e], bool)
        d_world = (p / np.maximum(r, 1e-9)[:, None]) @ Rm.T
        w = world[s:e]
        zq = q[s:e]

        # --- floor-object candidates (independent of the range test)
        z = w[:, 2].astype(np.float64)
        zmin = np.maximum(0.003, 6.0 * zq)
        cf = (valid & (z >= zmin) & (z <= FLOOR_BAND_M)
              & (w[:, 0] > FLOOR_X[0]) & (w[:, 0] < FLOOR_X[1])
              & (w[:, 1] > FLOOR_Y[0]) & (w[:, 1] < FLOOR_Y[1]))

        fi = np.nonzero(cf)[0]
        if len(fi):  # wall/column bases are not floor objects: the point must sit above the FLOOR,
            # i.e. its distance to the hangar surface is about its height, not about zero
            cf[fi[hangar.distance(w[fi]) < 0.5 * z[fi]]] = False

        # --- range test against the expected hangar range
        idx = np.nonzero(valid)[0]
        rh = np.full(e - s, np.inf)
        if len(idx):
            rh[idx] = hangar.cast(np.broadcast_to(origin, (len(idx), 3)), d_world[idx])
        thr = np.maximum(margin_m, 4.0 * zq)
        cand = valid & (r < rh - thr)
        ci = np.nonzero(cand)[0]
        if len(ci):
            dist = hangar.distance(w[ci])
            keep = dist > margin_m
            cand[ci[~keep]] = False

        if tree is not None:
            near_t = np.zeros(e - s, bool)
            sel = np.nonzero(cand | cf)[0]
            if len(sel):
                dd, _ = tree.query(w[sel].astype(np.float64), distance_upper_bound=TARGET_EXCLUDE_M)
                near_t[sel] = np.isfinite(dd)
            cand &= ~near_t
            cf &= ~near_t
        fg[s:e] = cand
        fl[s:e] = cf
    return ForegroundResult(fg, fl, world[fg], world[fl], world)
