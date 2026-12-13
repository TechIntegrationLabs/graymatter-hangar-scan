"""Next-best-view selection for stop-and-scan TLS stations.

Gain of a candidate station = area of surfels that are (a) not yet well sampled, (b) visible
from the station (line of sight against the hangar map + the planning occupancy built from
our own points), (c) within range so that the finest TLS step gives on-surface spacing
<= s_target at that incidence, (d) incidence <= max_incidence.

Batch selection is lazy-greedy on gain / (capture time + travel time), with the gains of later
picks discounted by what earlier picks already cover (submodular set cover).
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass, field

import numpy as np
import open3d as o3d

FINEST_STEP = 0.0003  # RTC500 3 mm @ 10 m
COLUMN_RATE = 116.0  # columns/s; replaced by the sim-calibrated value at integration
POINT_RATE = 2.0e6
SETUP_S = 8.0


@dataclass
class Candidate:
    xyz: np.ndarray  # sensor optical centre (world, planned)
    carrier: str  # "rover" | "crane"
    base: tuple = ()  # (x, y, yaw) for rover; (bx, ty, hz) for crane
    visible: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int64))
    weights: np.ndarray = field(default_factory=lambda: np.zeros(0))  # quality weight per visible surfel
    window: tuple | None = None  # (az_min, az_max, el_min, el_max, step) in a levelled frame
    capture_s: float = 0.0


class OcclusionScene:
    """Hangar mesh + planning occupancy (surfel voxels as small boxes) for line-of-sight tests."""

    def __init__(self, hangar_vertices, hangar_faces, occ_points: np.ndarray, voxel: float):
        self.scene = o3d.t.geometry.RaycastingScene()
        self.scene.add_triangles(o3d.core.Tensor(np.asarray(hangar_vertices, np.float32)),
                                 o3d.core.Tensor(np.asarray(hangar_faces, np.uint32)))
        if len(occ_points):
            box = o3d.geometry.TriangleMesh.create_box(voxel * 1.02, voxel * 1.02, voxel * 1.02)
            bv = np.asarray(box.vertices) - voxel * 0.51
            bf = np.asarray(box.triangles)
            V = (occ_points[:, None, :] + bv[None]).reshape(-1, 3)
            F = (bf[None] + (np.arange(len(occ_points)) * len(bv))[:, None, None]).reshape(-1, 3)
            self.scene.add_triangles(o3d.core.Tensor(V.astype(np.float32)), o3d.core.Tensor(F.astype(np.uint32)))

    def visible(self, origin: np.ndarray, targets: np.ndarray, stop_short: float) -> np.ndarray:
        d = targets - origin[None]
        dist = np.linalg.norm(d, axis=1)
        dirs = d / dist[:, None]
        rays = np.hstack([np.repeat(origin[None], len(targets), 0), dirs]).astype(np.float32)
        t_hit = self.scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy()
        return t_hit >= dist - stop_short


def evaluate_candidate(c: Candidate, centres, normals, need, occ: OcclusionScene, s_target: float,
                       max_inc_deg: float = 70.0, max_range: float = 25.0, min_range: float = 0.8,
                       voxel: float = 0.15) -> Candidate:
    d = centres - c.xyz[None]
    r = np.linalg.norm(d, axis=1)
    u = d / r[:, None]
    cosi = -np.einsum("ij,ij->i", u, normals)
    max_r_spacing = s_target * np.clip(cosi, 1e-3, 1) / FINEST_STEP
    cand = need & (cosi >= np.cos(np.radians(max_inc_deg))) & (r <= np.minimum(max_range, max_r_spacing)) \
        & (r >= min_range)
    idx = np.nonzero(cand)[0]
    if len(idx) == 0:
        c.visible, c.weights, c.window, c.capture_s = idx, np.zeros(0), None, 0.0
        return c
    vis = occ.visible(c.xyz, centres[idx] + normals[idx] * voxel * 0.95, stop_short=0.02)
    idx = idx[vis]
    c.visible = idx
    # quality weight: closer + more normal is better (predicted sigma proxy)
    c.weights = np.clip(cosi[idx], 0.2, 1.0) / (1.0 + 0.05 * r[idx])
    if len(idx) == 0:
        c.window, c.capture_s = None, 0.0
        return c
    c.window, c.capture_s = scan_window(c.xyz, centres[idx], r[idx], cosi[idx], s_target, voxel)
    return c


def scan_window(origin, pts, rng, cosi, s_target, voxel):
    """Azimuth/elevation window (levelled sensor frame, az measured from world +X) covering pts."""
    d = pts - origin[None]
    az = np.arctan2(d[:, 1], d[:, 0])
    el = np.arcsin(np.clip(d[:, 2] / rng, -1, 1))
    pad = np.arctan2(voxel, rng).max()
    # handle wrap: rotate so the largest empty gap is at +-pi
    a = np.sort(az)
    gaps = np.diff(np.concatenate([a, [a[0] + 2 * np.pi]]))
    k = int(np.argmax(gaps))
    start = a[(k + 1) % len(a)]
    rel = np.mod(az - start, 2 * np.pi)
    az_min, az_max = start - pad, start + rel.max() + pad
    el_min, el_max = max(el.min() - pad, np.radians(-60)), min(el.max() + pad, np.radians(90))
    # Step for the bulk of the window: surfels at poor incidence are better served by another
    # station, so they must not force the finest step on everything else.
    need = s_target * np.clip(cosi, 0.5, 1) / rng
    step = float(np.clip(np.percentile(need, 15), FINEST_STEP, 0.005))
    ncol = (az_max - az_min) / step
    nrow = (el_max - el_min) / step
    t = max(ncol * nrow / POINT_RATE, ncol / COLUMN_RATE) + SETUP_S
    return (float(az_min), float(az_max), float(el_min), float(el_max), step), float(t)


def select_batch(cands: list[Candidate], area: np.ndarray, need_frac: np.ndarray, start_xy: np.ndarray,
                 travel_speed: float, max_batch: int = 8, min_gain_per_s: float = 0.0) -> list[Candidate]:
    """Lazy-greedy: maximise (new weighted area) / (capture + travel) with diminishing returns."""
    remaining = need_frac.copy()  # 1 - covered fraction, per surfel
    pos = np.asarray(start_xy, float)
    chosen: list[Candidate] = []

    def score(c):
        g = float(np.sum(area[c.visible] * remaining[c.visible] * c.weights))
        travel = np.linalg.norm(np.asarray(c.xyz[:2]) - pos) / travel_speed
        return g, g / (c.capture_s + travel + 1e-6)

    heap = []
    for i, c in enumerate(cands):
        if len(c.visible):
            g, s = score(c)
            heapq.heappush(heap, (-s, i, g))
    while heap and len(chosen) < max_batch:
        _, i, _ = heapq.heappop(heap)
        c = cands[i]
        g, s = score(c)
        if heap and s < -heap[0][0] - 1e-12:
            heapq.heappush(heap, (-s, i, g))
            continue
        if g <= 0 or s < min_gain_per_s:
            break
        chosen.append(c)
        # assume a chosen view samples its visible surfels to ~weight quality
        remaining[c.visible] *= (1.0 - np.clip(c.weights, 0, 1))
        pos = np.asarray(c.xyz[:2], float)
    return chosen


def order_route(cands: list[Candidate], start_xy) -> list[Candidate]:
    """Nearest-neighbour + 2-opt ordering (OR-Tools unnecessary at batch sizes <= 12)."""
    if len(cands) <= 2:
        return cands
    pts = np.array([np.asarray(start_xy)] + [c.xyz[:2] for c in cands])
    n = len(pts)
    D = np.linalg.norm(pts[:, None] - pts[None], axis=2)
    route = [0]
    left = set(range(1, n))
    while left:
        j = min(left, key=lambda k: D[route[-1], k])
        route.append(j)
        left.remove(j)
    improved = True
    while improved:
        improved = False
        for a in range(1, n - 2):
            for b in range(a + 1, n - 1):
                if D[route[a - 1], route[a]] + D[route[b], route[b + 1]] > \
                        D[route[a - 1], route[b]] + D[route[a], route[b + 1]] + 1e-9:
                    route[a:b + 1] = route[a:b + 1][::-1]
                    improved = True
    return [cands[k - 1] for k in route[1:]]
