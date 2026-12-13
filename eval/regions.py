"""Per-region coverage classifiers. All regions are APPROXIMATE (geometric, not CAD labels)."""

from __future__ import annotations

import numpy as np

REGION_LABEL = "approximate regions (geometric classifier, not CAD labels)"
B787_EXTENTS = (68.3, 60.1, 17.0)  # length (x), span (y), height (z) of the 787-10 dev object


def is_787_like(aabb_min: np.ndarray, aabb_max: np.ndarray, tol: float = 0.06) -> bool:
    ext = np.sort(np.asarray(aabb_max) - np.asarray(aabb_min))
    ref = np.sort(np.array(B787_EXTENTS))
    return bool(np.all(np.abs(ext - ref) <= tol * ref))


def generic_regions(points: np.ndarray, normals: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """Height band x normal direction."""
    z = points[:, 2]
    band = np.digitize(z, [1.0, 3.0, 8.0])  # 0:<1 1:1-3 2:3-8 3:>8
    bnames = ["z<1m", "z1-3m", "z3-8m", "z>8m"]
    nz = normals[:, 2]
    d = np.where(nz > 0.5, 0, np.where(nz < -0.5, 1, 2))
    dnames = ["up", "down", "side"]
    names = [f"{b}|{n}" for b in bnames for n in dnames]
    return (band * 3 + d).astype(np.int16), names


B787_NAMES = [
    "fuselage_upper",
    "fuselage_lower",
    "wing_left",
    "wing_right",
    "horizontal_tail",
    "vertical_fin",
    "nacelles",
    "landing_gear",
    "other",
]


def b787_regions(
    points: np.ndarray, aabb_min: np.ndarray, aabb_max: np.ndarray
) -> tuple[np.ndarray, list[str]]:
    """Approximate 787-10 classifier from the AABB alone (fuselage along the longer horizontal axis,
    tail end identified by the highest samples, wings along the other horizontal axis)."""
    p = np.asarray(points, dtype=np.float64)
    ext = aabb_max - aabb_min
    ax = 0 if ext[0] >= ext[1] else 1  # fuselage axis
    lat_ax = 1 - ax
    cen_lat = 0.5 * (aabb_min[lat_ax] + aabb_max[lat_ax])
    length = ext[ax]
    z = p[:, 2]
    zmax = aabb_max[2]
    tail_zone = z > zmax - 1.5
    tail_at_max = (
        bool(p[tail_zone, ax].mean() > 0.5 * (aabb_min[ax] + aabb_max[ax])) if tail_zone.any() else True
    )
    u = (p[:, ax] - aabb_min[ax]) / length
    if tail_at_max is False:
        u = 1.0 - u  # u = 0 at nose, 1 at tail
    lat = np.abs(p[:, lat_ax] - cen_lat)
    # fuselage axis height from the mid-fuselage band
    R = 0.047 * length  # fuselage radius ~3.2 m of 68.3
    mid = (u > 0.3) & (u < 0.5) & (lat < 0.9 * R)
    if mid.sum() > 10:
        z_axis = 0.5 * (z[mid].max() + z[mid].min())
    else:
        z_axis = aabb_min[2] + 5.0
    lab = np.full(len(p), 8, dtype=np.int16)  # other
    fus = lat < R
    lab[fus & (z >= z_axis)] = 0
    lab[fus & (z < z_axis)] = 1
    wing = (lat >= 0.9 * R) & (u > 0.28) & (u < 0.75)
    left = p[:, lat_ax] < cen_lat
    lab[wing & left] = 2
    lab[wing & ~left] = 3
    htail = (u >= 0.80) & (lat >= 0.8 * R) & (lat < 0.2 * length)
    lab[htail] = 4
    fin = (u >= 0.78) & (lat < 0.045 * length) & (z > z_axis + 0.9 * R)
    lab[fin] = 5
    nac = (lat >= 0.08 * length) & (lat < 0.22 * length) & (u > 0.2) & (u < 0.5) & (z < z_axis - 0.2 * R)
    lab[nac & wing] = 6
    main_gear = (u > 0.40) & (u < 0.62) & (lat > 0.3 * R) & (lat < 2.2 * R) & (z < z_axis - 1.15 * R)
    nose_gear = (u < 0.15) & (lat < 0.6 * R) & (z < z_axis - 1.15 * R)
    lab[main_gear | nose_gear] = 7
    return lab, list(B787_NAMES)


def classify(points, normals, aabb_min, aabb_max) -> tuple[np.ndarray, list[str], str]:
    """Return (label per point, names, kind)."""
    if is_787_like(aabb_min, aabb_max):
        lab, names = b787_regions(points, aabb_min, aabb_max)
        return lab, names, "787-10 " + REGION_LABEL
    lab, names = generic_regions(points, normals)
    return lab, names, "height band x normal direction"
