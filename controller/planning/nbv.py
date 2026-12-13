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
MIRROR_RATE = 52.36  # mirror turns per second: RTC full dome (half a head turn) at 0.6 mrad in 100 s
POINT_RATE = 2.0e6


def turn_rate(step: float) -> float:
    """Mirror turns per second at this step. Each turn measures the column ahead and the column
    behind, so a full circle costs half a head turn; the pulse rate caps the finest steps."""
    return min(MIRROR_RATE, POINT_RATE * step / (2 * np.pi))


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
    explore: bool = False  # a place to look at a side of the object nobody has stood next to yet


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
                       voxel: float = 0.15, finest_step: float = FINEST_STEP,
                       el_floor: float | None = None) -> Candidate:
    d = centres - c.xyz[None]
    r = np.linalg.norm(d, axis=1)
    u = d / r[:, None]
    cosi = -np.einsum("ij,ij->i", u, normals)
    if el_floor is not None:  # upright scanner: nothing below its usable dome can be measured
        need = need & (u[:, 2] >= np.sin(el_floor))
    max_r_spacing = s_target * np.clip(cosi, 1e-3, 1) / finest_step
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
    c.window, c.capture_s = scan_window(c.xyz, centres[idx], r[idx], cosi[idx], s_target, voxel, finest_step)
    return c


def scan_window(origin, pts, rng, cosi, s_target, voxel, finest_step: float = FINEST_STEP):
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
    need = s_target * np.clip(cosi, 0.7, 1) / rng
    step = float(np.clip(np.percentile(need, 15), finest_step, 0.005))
    # head rotation: an arc wider than half a turn gets its far part from the back of the mirror
    t = min(az_max - az_min, np.pi) / step / turn_rate(step) + SETUP_S
    return (float(az_min), float(az_max), float(el_min), float(el_max), step), float(t)


def select_batch(cands: list[Candidate], area: np.ndarray, need_frac: np.ndarray, start_xy: np.ndarray,
                 travel_speed: float, max_batch: int = 8, min_gain_per_s: float = 0.0,
                 travel_time=None, station_overhead_s: float = 0.0) -> list[Candidate]:
    """Lazy-greedy: maximise (new weighted area) / (capture + travel) with diminishing returns."""
    remaining = need_frac.copy()  # 1 - covered fraction, per surfel
    pos = np.asarray(start_xy, float)
    chosen: list[Candidate] = []

    def score(c):
        g = float(np.sum(area[c.visible] * remaining[c.visible] * c.weights))
        if travel_time is not None:
            travel = travel_time(pos, c)
        else:
            travel = np.linalg.norm(np.asarray(c.xyz[:2]) - pos[:2]) / travel_speed
        return g, g / (c.capture_s + travel + station_overhead_s + 1e-6)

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
        pos = np.asarray(c.xyz if travel_time is not None else c.xyz[:2], float)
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


STEP_LADDER = 2.0 ** (0.5 * np.arange(0, 9))  # step classes: finest x sqrt(2)^k


EL_LIMITS = (float(np.radians(-60.0)), float(np.radians(90.0)))  # instrument dome, sensor frame
TILE_RAD = float(np.radians(3.0))


EL_SLACK = float(np.radians(6.0))


def sweep_plan(az, el, rng, need_step, pad, finest_step: float, tile_rad: float = TILE_RAD, el_lim=EL_LIMITS,
               el_slack: float = EL_SLACK, step_quantile: float = 0.1):
    """One azimuth sweep, split into runs of constant angular step.

    A spinning-mirror scanner takes the same time per azimuth column whatever the elevation
    window, so the fastest way to sample a set of surface patches is to visit every azimuth
    once, at the step its most demanding patch needs, with the elevation window shrunk to
    what is needed there. Inputs are per patch, in the sensor frame: direction (az, el),
    range, the angular step that gives the target spacing on it, and its angular half-size.

    Returns [(az0, az1, el0, el1, step), ...] with az in [-pi, pi], non-overlapping in azimuth.
    Each run's elevation window hugs what its own tiles need (within el_slack), so a tall
    feature in one direction does not widen the window everywhere else.
    """
    n_t = int(round(2 * np.pi / tile_rad))
    tile = 2 * np.pi / n_t
    cls = np.full(n_t, -1, int)
    lo = np.full(n_t, np.inf)
    hi = np.full(n_t, -np.inf)
    if len(az) == 0:
        return []
    ladder = finest_step * STEP_LADDER
    k = np.clip(np.searchsorted(ladder, need_step, side="right") - 1, 0, len(ladder) - 1)
    # every tile a patch touches (centre +- pad), at most 3 tiles either side
    span = np.minimum(np.ceil(pad / tile).astype(int), 3)
    centre = np.floor((az + np.pi) / tile).astype(int)
    for d in range(-3, 4):
        sel = np.abs(d) <= span
        if not sel.any():
            continue
        t = (centre[sel] + d) % n_t
        ks, e0, e1 = k[sel], el[sel] - pad[sel], el[sel] + pad[sel]
        order = np.argsort(ks)  # robust class per tile: a low quantile of what is asked for
        t, ks, e0, e1 = t[order], ks[order], e0[order], e1[order]
        np.minimum.at(lo, t, e0)
        np.maximum.at(hi, t, e1)
        for ti in np.unique(t):
            kk = ks[t == ti]
            c = int(kk[min(len(kk) - 1, int(len(kk) * step_quantile))])
            cls[ti] = c if cls[ti] < 0 else min(cls[ti], c)
    # One mirror turn measures a direction and the one opposite, so two opposite tiles cost one
    # rotation when they use the same step: give both the finer of the two.
    half = n_t // 2
    both = (cls[:half] >= 0) & (cls[half:2 * half] >= 0)
    finer = np.minimum(cls[:half], cls[half:2 * half])
    cls[:half][both] = finer[both]
    cls[half:2 * half][both] = finer[both]
    # merge neighbouring tiles into one run only while that wastes few rays: same step class and
    # an elevation window that grows by no more than `el_slack` beyond what each tile needs
    runs = []
    i = 0
    while i < n_t:
        if cls[i] < 0:
            i += 1
            continue
        j = i
        e0, e1 = lo[i], hi[i]
        while j + 1 < n_t and cls[j + 1] == cls[i]:
            n0, n1 = min(e0, lo[j + 1]), max(e1, hi[j + 1])
            need = np.maximum(hi[i:j + 2] - lo[i:j + 2], 1e-6)
            if np.any((n1 - n0) - need > el_slack):
                break
            e0, e1 = n0, n1
            j += 1
        e0, e1 = max(float(e0), el_lim[0]), min(float(e1), el_lim[1])
        if e1 > e0:
            runs.append((-np.pi + i * tile, -np.pi + (j + 1) * tile, e0, e1, float(ladder[cls[i]])))
        i = j + 1
    return runs


def split_heads(az, inv_step, bearings, bins: int = 180) -> np.ndarray:
    """Share one station's work between several scanners hanging from the same carrier.

    A sweep costs time per azimuth column, so the fair split is by azimuth: contiguous arcs
    about the carrier that each take about the same sweep time. az [P] is the direction of each
    patch seen from the carrier, inv_step [P] is 1 / (angular step it needs), bearings [N] is
    the side each scanner hangs on (nan for one at the centre). Each arc goes to the scanner on
    its own side where there is a choice. Returns the scanner index of every patch.
    """
    from itertools import permutations

    az = np.asarray(az, float)
    n = len(bearings)
    if n <= 1 or len(az) == 0:
        return np.zeros(len(az), int)
    b = np.floor((az + np.pi) / (2 * np.pi) * bins).astype(int) % bins
    cost = np.zeros(bins)
    np.maximum.at(cost, b, np.asarray(inv_step, float))
    total = cost.sum()
    if total <= 0:
        return np.zeros(len(az), int)
    centre = -np.pi + (np.arange(bins) + 0.5) * 2 * np.pi / bins
    want = np.asarray(bearings, float)
    best = None
    for s0 in range(bins):
        order = (np.arange(bins) + s0) % bins
        cs = cost[order]
        mid = np.cumsum(cs) - 0.5 * cs
        arc = np.minimum((mid / total * n).astype(int), n - 1)  # arc of each bin, in sweep order
        ang = np.full(n, np.nan)  # the middle of each arc, measured along the sweep
        width = 0.0  # total angle the arcs span: smallest when no arc straddles an empty stretch
        for k in range(n):
            w = np.nonzero((arc == k) & (cs > 0))[0]
            if len(w):
                ang[k] = centre[order[w[0]]] + 0.5 * (w[-1] - w[0]) * 2 * np.pi / bins
                width += (w[-1] - w[0] + 1) * 2 * np.pi / bins
        for perm in permutations(range(n)):  # perm[k] = scanner that takes arc k
            miss = 2.0 * width
            for k, h in enumerate(perm):
                if np.isfinite(want[h]) and np.isfinite(ang[k]):
                    miss += abs((ang[k] - want[h] + np.pi) % (2 * np.pi) - np.pi)
            if best is None or miss < best[0] - 1e-9:
                head_of_bin = np.empty(bins, int)
                head_of_bin[order] = np.asarray(perm)[arc]
                best = (miss, head_of_bin)
    return best[1][b]


def split_heads_paired(az, inv_step, n_heads: int, bins: int = 180) -> np.ndarray:
    """Share a station between scanners mounted close together under one carrier.

    One mirror turn measures a direction and the direction opposite, so the unit of work is a
    pair of opposite arcs. Folding the azimuth onto half a turn and splitting that into arcs of
    equal sweep time gives every scanner two opposite arcs: N scanners finish a full circle in
    1/N of the half turn one scanner needs. Returns the scanner index of every patch."""
    az = np.asarray(az, float)
    folded = np.arctan2(np.sin(2 * az), np.cos(2 * az))
    return split_heads(folded, inv_step, [np.nan] * int(n_heads), bins)


def sweep_time(runs, tile_rad: float = TILE_RAD) -> float:
    """Seconds of head rotation for a sweep plan: opposite tiles at the same step share it."""
    n_t = int(round(2 * np.pi / tile_rad))
    tile = 2 * np.pi / n_t
    half = n_t // 2
    total = 0.0
    for step in {r[4] for r in runs}:
        on = np.zeros(n_t, bool)
        for a0, a1, _e0, _e1, s in runs:
            if s == step:
                on[np.arange(int(round((a0 + np.pi) / tile)), int(round((a1 + np.pi) / tile))) % n_t] = True
        total += float((on[:half] | on[half:2 * half]).sum()) * tile / step / turn_rate(step)
    return total
