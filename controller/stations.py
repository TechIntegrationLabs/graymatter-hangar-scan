"""Candidate TLS stations around an ROI and scan-window estimation.

Stations are floor positions for the rover (scanner on the mast at scanner_height_m).
Windows are az/el boxes in the sensor frame (az = atan2(y, x), el = asin(z / r)) that
cover the ROI points visible from a station, with a step that keeps the on-surface
spacing at the farthest point within target_spacing_m (clamped to the finest step).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from common import se3
from common.hangar_map import FLOOR_X, FLOOR_Y, HangarMap

ROVER_HALF_DIAGONAL_M = 0.44
SCANNER_HEIGHT_M = 1.60
EL_MIN, EL_MAX = np.radians(-60.0), np.pi / 2
RANGE_MIN_M, RANGE_MAX_M = 0.5, 85.0


@dataclass
class Station:
    x: float
    y: float
    yaw: float
    standoff_m: float
    azimuth: float  # position angle around the ROI centre
    height_m: float = SCANNER_HEIGHT_M
    ring: int = 0

    @property
    def T_world_sensor(self) -> np.ndarray:
        return se3.from_planar(self.x, self.y, self.yaw, self.height_m)

    @property
    def origin(self) -> np.ndarray:
        return np.array([self.x, self.y, self.height_m])


def _rounded_rect(lo: np.ndarray, hi: np.ndarray, d: float, n: int) -> np.ndarray:
    """n points equally spaced in arc length on the rectangle [lo,hi] offset outwards by d."""
    w, h = hi[0] - lo[0], hi[1] - lo[1]
    seg = [w, 0.5 * np.pi * d, h, 0.5 * np.pi * d, w, 0.5 * np.pi * d, h, 0.5 * np.pi * d]
    total = sum(seg)
    s = (np.arange(n) + 0.5) * total / n
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    out = np.zeros((n, 2))
    corners = [(hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1]), (lo[0], lo[1])]
    for i, si in enumerate(s):
        k = int(np.searchsorted(cum, si, side="right") - 1)
        k = min(k, 7)
        t = si - cum[k]
        if k == 0:  # bottom edge, moving +x at y = lo - d
            out[i] = (lo[0] + t, lo[1] - d)
        elif k == 2:  # right edge, +y at x = hi + d
            out[i] = (hi[0] + d, lo[1] + t)
        elif k == 4:  # top edge, -x at y = hi + d
            out[i] = (hi[0] - t, hi[1] + d)
        elif k == 6:  # left edge, -y at x = lo - d
            out[i] = (lo[0] - d, hi[1] - t)
        else:  # arcs
            c = corners[(k - 1) // 2]
            a0 = (-0.5 * np.pi, 0.0, 0.5 * np.pi, np.pi)[(k - 1) // 2]
            ang = a0 + t / d
            out[i] = (c[0] + d * np.cos(ang), c[1] + d * np.sin(ang))
    return out


def candidate_stations(
    roi_min: np.ndarray,
    roi_max: np.ndarray,
    object_points: np.ndarray | None,
    hangar: HangarMap,
    standoffs=(2.0, 7.0),
    clearance_m: float = 0.35,
    scanner_height_m: float = SCANNER_HEIGHT_M,
    n_min: int = 8,
    n_max: int = 16,
    max_ring_spacing_m: float = 6.0,
    max_per_ring: int = 96,
    centre: np.ndarray | None = None,
) -> list[Station]:
    """Ring(s) around the ROI box at each standoff. Small ROIs get 8-16 azimuths per ring; large
    ROIs get one candidate per max_ring_spacing_m of ring length (up to max_per_ring)."""
    lo, hi = np.asarray(roi_min, float)[:2], np.asarray(roi_max, float)[:2]
    if centre is None:
        centre = (np.mean(object_points, axis=0) if object_points is not None and len(object_points)
                  else 0.5 * (np.asarray(roi_min) + np.asarray(roi_max)))
    centre = np.asarray(centre, float)
    need = clearance_m + ROVER_HALF_DIAGONAL_M
    has_obj = object_points is not None and len(object_points) > 0
    tree = cKDTree(np.asarray(object_points, float)) if has_obj else None
    heights = np.array([1.0, 1.6, 2.0])  # hangar: floor distance equals height, so sample above need
    oheights = np.array([0.1, 0.5, 1.0, scanner_height_m])
    out: list[Station] = []
    for ring, d in enumerate(standoffs):
        perim = 2 * ((hi[0] - lo[0]) + (hi[1] - lo[1])) + 2 * np.pi * d
        cap = max_per_ring if perim > n_max * max_ring_spacing_m else n_max
        n = int(np.clip(np.ceil(perim / max_ring_spacing_m), n_min, cap))
        pts = _rounded_rect(lo, hi, d, n)
        # hangar clearance at several heights, object clearance in 3D
        P = np.concatenate([np.column_stack([pts, np.full(len(pts), h)]) for h in heights])
        dh = hangar.distance(P).reshape(len(heights), len(pts))
        ok = (dh >= need).all(0)
        ok &= (pts[:, 0] > FLOOR_X[0] + need) & (pts[:, 0] < FLOOR_X[1] - need)
        ok &= (pts[:, 1] > FLOOR_Y[0] + need) & (pts[:, 1] < FLOOR_Y[1] - need)
        if tree is not None:
            PO = np.concatenate([np.column_stack([pts, np.full(len(pts), h)]) for h in oheights])
            do, _ = tree.query(PO)
            ok &= (do.reshape(len(oheights), len(pts)) >= need).all(0)
        for i in np.nonzero(ok)[0]:
            yaw = float(np.arctan2(centre[1] - pts[i, 1], centre[0] - pts[i, 0]))
            az = float(np.arctan2(pts[i, 1] - centre[1], pts[i, 0] - centre[0]))
            out.append(Station(float(pts[i, 0]), float(pts[i, 1]), yaw, float(d), az,
                               scanner_height_m, ring))
    return out


def _circular_cut(az: np.ndarray, gap: float) -> tuple[float, bool]:
    """Find the largest circular gap in az; return (cut angle, has_gap>=gap)."""
    s = np.sort(az)
    gaps = np.diff(np.concatenate([s, [s[0] + 2 * np.pi]]))
    i = int(np.argmax(gaps))
    return float(s[(i + 1) % len(s)]), bool(gaps[i] >= gap)


def estimate_scan_windows(
    station: Station,
    roi_points: np.ndarray,
    target_spacing_m: float = 0.0025,
    min_step_rad: float = 0.0003,
    max_step_rad: float = 0.002,
    pad_rad: float = 0.004,
    gap_rad: float = 0.06,
    hangar: HangarMap | None = None,
) -> list[tuple[float, float, float, float, float]]:
    """Windows (az_min, az_max, el_min, el_max, step) in the sensor frame, az in [-pi, pi].
    A window that crosses +-pi is split in two. Points outside the instrument range / dome, or
    hidden behind the hangar, are not covered."""
    pts = np.asarray(roi_points, float).reshape(-1, 3)
    if len(pts) == 0:
        return []
    T = station.T_world_sensor
    p = (pts - T[:3, 3]) @ T[:3, :3]  # world -> sensor (R^T applied to row vectors)
    r = np.linalg.norm(p, axis=1)
    vis = (r >= RANGE_MIN_M) & (r <= RANGE_MAX_M)
    if hangar is not None and vis.any():
        rh = hangar.cast(np.broadcast_to(T[:3, 3], (vis.sum(), 3)), p[vis] / r[vis, None] @ T[:3, :3].T)
        v2 = np.zeros(len(p), bool)
        v2[vis] = r[vis] < rh - 0.05
        vis = v2
    p, r = p[vis], r[vis]
    if len(p) == 0:
        return []
    az = np.arctan2(p[:, 1], p[:, 0])
    el = np.arcsin(np.clip(p[:, 2] / r, -1, 1))
    in_dome = (el >= EL_MIN) & (el <= EL_MAX)
    az, el, r = az[in_dome], el[in_dome], r[in_dome]
    if len(az) == 0:
        return []

    cut, has_gap = _circular_cut(az, gap_rad)
    azr = np.mod(az - cut, 2 * np.pi) if has_gap else az + np.pi  # contiguous coordinate
    base = cut if has_gap else -np.pi
    order = np.argsort(azr)
    azr, el_s, r_s = azr[order], el[order], r[order]
    breaks = np.nonzero(np.diff(azr) > gap_rad)[0] + 1
    windows = []
    for g in np.split(np.arange(len(azr)), breaks):
        e = el_s[g]
        eo = np.argsort(e)
        ebreaks = np.nonzero(np.diff(e[eo]) > gap_rad)[0] + 1
        for h in np.split(g[eo], ebreaks):
            a0, a1 = azr[h].min() - pad_rad, azr[h].max() + pad_rad
            e0 = max(el_s[h].min() - pad_rad, EL_MIN)
            e1 = min(el_s[h].max() + pad_rad, EL_MAX)
            far = float(r_s[h].max())
            step = float(np.clip(target_spacing_m / far, min_step_rad, max_step_rad))
            if not has_gap or a1 - a0 >= 2 * np.pi:
                windows.append((-np.pi, np.pi, e0, e1, step))
                continue
            lo_az, hi_az = base + a0, base + a1  # in an unwrapped frame
            lo_w = (lo_az + np.pi) % (2 * np.pi) - np.pi
            hi_w = (hi_az + np.pi) % (2 * np.pi) - np.pi
            if lo_w <= hi_w:
                windows.append((lo_w, hi_w, e0, e1, step))
            else:  # crosses +-pi
                windows.append((lo_w, np.pi, e0, e1, step))
                windows.append((-np.pi, hi_w, e0, e1, step))
    return windows
