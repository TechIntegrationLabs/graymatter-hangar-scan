"""Independent evaluator metrics (metres everywhere internally; mm in the report).

Scoring rules (official): a ground-truth (GT) surface sample is covered when an output point is
within 3 mm. Output points more than 100 mm from the GT surface are ignored; points 3-100 mm away do
not cover but count in the RMS.
"""

from __future__ import annotations

import csv
import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

from common.ply_io import PlyReader
from eval import regions as regions_mod
from eval.sample import Samples, default_sample_count, load_mesh, oriented_face_normals, sample_surface

COVER_M = 3e-3
EXCLUDE_M = 100e-3
THRESHOLDS_MM = (1, 2, 3, 5, 10, 100)
AABB_MARGIN = 0.1
TILE_THRESHOLD = 50_000_000
TILE_CELL_M = 4.0
DUP_M = 0.5e-3
DUP_CAP = 15_000_000
SPACING_SUBSAMPLE = 1_000_000
MAX_ERROR_POINTS = 30_000_000
OBSERVABLE_SUBSET = 200_000
OBSERVABLE_RAYS = 32
OBSERVABLE_ESCAPE_M = 0.5
FLOOR_Z = 0.002


def sha256_file(path, chunk: int = 1 << 24) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


# ----------------------------------------------------------------------------- object model
class ObjectModel:
    """The GT object: trimesh mesh plus an Open3D raycasting scene for exact distance queries."""

    def __init__(self, mesh: trimesh.Trimesh):
        import open3d as o3d

        self.mesh = mesh
        self.aabb_min = np.asarray(mesh.bounds[0], dtype=np.float64)
        self.aabb_max = np.asarray(mesh.bounds[1], dtype=np.float64)
        self.normals, self.normals_reliable = oriented_face_normals(mesh)
        self._o3d = o3d
        self.scene = o3d.t.geometry.RaycastingScene()
        self.scene.add_triangles(
            o3d.core.Tensor(np.asarray(mesh.vertices, dtype=np.float32)),
            o3d.core.Tensor(np.asarray(mesh.faces, dtype=np.uint32)),
        )

    @classmethod
    def from_path(cls, path) -> ObjectModel:
        return cls(load_mesh(path))

    def distance(self, pts: np.ndarray, chunk: int = 2_000_000) -> np.ndarray:
        """Unsigned point-to-mesh distance (metres, float32)."""
        o3d = self._o3d
        out = np.empty(len(pts), dtype=np.float32)
        for a in range(0, len(pts), chunk):
            q = o3d.core.Tensor(np.ascontiguousarray(pts[a : a + chunk], dtype=np.float32))
            out[a : a + chunk] = self.scene.compute_distance(q).numpy()
        return out

    def escapes(self, origins: np.ndarray, dirs: np.ndarray, dist: float) -> np.ndarray:
        o3d = self._o3d
        rays = np.concatenate([origins, dirs], axis=1).astype(np.float32)
        t = self.scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy()
        return t > dist


# ----------------------------------------------------------------------------- coverage
@dataclass
class NearestResult:
    d_gt: np.ndarray  # nearest output distance per GT sample, inf beyond the cap
    nn_dist: np.ndarray  # sampled nearest-other-point distance among output points
    n_dup_checked: int
    mode: str
    tiles: int


def _cell_keys(p: np.ndarray, lo: np.ndarray, cell: float, dims: np.ndarray) -> np.ndarray:
    idx = np.floor((p - lo) / cell).astype(np.int64) + 1
    return (idx[:, 0] * dims[1] + idx[:, 1]) * dims[2] + idx[:, 2]


def nearest_to_gt(
    gt: np.ndarray,
    out: np.ndarray,
    cap: float = EXCLUDE_M,
    tile_threshold: int = TILE_THRESHOLD,
    cell: float = TILE_CELL_M,
    dup_cap: int = DUP_CAP,
    seed: int = 0,
) -> NearestResult:
    """Nearest output-point distance for every GT sample (point to point, as the rules state).

    Uses one cKDTree for up to ``tile_threshold`` points, otherwise tiles space into ``cell`` cubes
    and queries each GT tile against its 27-cell neighbourhood (margin >= cap, so exact within cap).
    Also samples nearest-other-point distances among the output points for duplicate/uniformity stats
    (single mode: all output points; tiled mode: output points in cells that contain surface)."""
    rng = np.random.default_rng(seed)
    ub = cap * (1 + 1e-9)
    M = len(out)
    if M == 0:
        return NearestResult(np.full(len(gt), np.inf), np.empty(0), 0, "empty", 0)
    rate = min(1.0, dup_cap / M)
    if M <= tile_threshold:
        tree = cKDTree(out)
        d, _ = tree.query(gt, k=1, distance_upper_bound=ub, workers=-1)
        sel = out if rate >= 1.0 else out[rng.random(M) < rate]
        if len(sel) and M > 1:
            nn = tree.query(sel, k=2, workers=-1)[0][:, 1]
        else:
            nn = np.empty(0)
        return NearestResult(d, nn, len(sel), "single", 1)
    # ---- tiled
    lo = np.minimum(gt.min(0), out.min(0)) - cap
    hi = np.maximum(gt.max(0), out.max(0)) + cap
    dims = np.floor((hi - lo) / cell).astype(np.int64) + 3
    okeys = np.empty(M, dtype=np.int64)
    step = 10_000_000
    for a in range(0, M, step):
        okeys[a : a + step] = _cell_keys(out[a : a + step].astype(np.float64), lo, cell, dims)
    order = np.argsort(okeys, kind="stable")
    okeys = okeys[order]
    osorted = out[order]
    del order
    ukeys, ustart = np.unique(okeys, return_index=True)
    uend = np.append(ustart[1:], M)
    del okeys
    gkeys = _cell_keys(gt, lo, cell, dims)
    gorder = np.argsort(gkeys, kind="stable")
    gk_sorted = gkeys[gorder]
    gu, gstart = np.unique(gk_sorted, return_index=True)
    gend = np.append(gstart[1:], len(gt))
    d_gt = np.full(len(gt), np.inf)
    nn_list = []
    n_checked = 0
    offs = np.array(
        [(dx * dims[1] + dy) * dims[2] + dz for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)],
        dtype=np.int64,
    )
    for k, s, e in zip(gu, gstart, gend, strict=True):
        nk = k + offs
        pos = np.searchsorted(ukeys, nk)
        pos_c = np.minimum(pos, len(ukeys) - 1)
        ok = ukeys[pos_c] == nk
        if not ok.any():
            continue
        # Of the 26 neighbouring cells only the shell within `cap` of this cell can hold a nearest
        # point closer than `cap`. Taking whole neighbours put every output point into 27 trees,
        # which is what made a 787-sized evaluation take hours.
        iz = k % dims[2]
        iy = (k // dims[2]) % dims[1]
        ix = k // (dims[1] * dims[2])
        c_lo = lo + (np.array([ix, iy, iz], dtype=np.float64) - 1.0) * cell
        b_lo, b_hi = c_lo - ub, c_lo + cell + ub
        parts = []
        for i in pos_c[ok]:
            seg = osorted[ustart[i] : uend[i]]
            if ukeys[i] != k:
                seg = seg[np.all((seg >= b_lo) & (seg <= b_hi), axis=1)]
            if len(seg):
                parts.append(seg)
        if not parts:
            continue
        pts = np.concatenate(parts) if len(parts) > 1 else parts[0]
        tree = cKDTree(pts)
        gi = gorder[s:e]
        d, _ = tree.query(gt[gi], k=1, distance_upper_bound=ub, workers=-1)
        d_gt[gi] = d
        own = np.searchsorted(ukeys, k)
        if own < len(ukeys) and ukeys[own] == k and len(pts) > 1:
            q = osorted[ustart[own] : uend[own]]
            if rate < 1.0:
                q = q[rng.random(len(q)) < rate]
            if len(q):
                nn_list.append(tree.query(q, k=2, workers=-1)[0][:, 1])
                n_checked += len(q)
    nn = np.concatenate(nn_list) if nn_list else np.empty(0)
    return NearestResult(d_gt, nn, n_checked, "tiled", len(gu))


def coverage_at(d_gt: np.ndarray, thr_m: float) -> float:
    if len(d_gt) == 0:
        return 0.0
    return float(np.mean(d_gt <= thr_m + 1e-12))


# ----------------------------------------------------------------------------- accuracy
def accuracy_stats(d: np.ndarray, n_total: int, n_filtered_out: int, subsampled: bool) -> dict:
    """d: point-to-mesh distances (m) for the evaluated points inside the AABB margin."""
    if len(d):
        within = d <= EXCLUDE_M
        band = (d > COVER_M) & within
        n_gt100 = int((~within).sum())
    else:
        within = band = np.zeros(0, bool)
        n_gt100 = 0
    dw = d[within].astype(np.float64)
    out = {
        "points_total": int(n_total),
        "points_outside_aabb_margin": int(n_filtered_out),
        "points_evaluated_for_error": int(len(d)),
        "error_metrics_subsampled": bool(subsampled),
        "points_gt_100mm_in_aabb": n_gt100,
        "points_gt_100mm_total": int(n_filtered_out) + n_gt100,
        "points_within_3mm": int((d <= COVER_M).sum()) if len(d) else 0,
        "points_3_100mm": int(band.sum()),
    }
    out["rms_3_100mm_mm"] = float(np.sqrt(np.mean(dw[(dw > COVER_M)] ** 2)) * 1e3) if band.any() else 0.0
    out["rms_0_100mm_mm"] = float(np.sqrt(np.mean(dw**2)) * 1e3) if len(dw) else 0.0
    out["median_mm"] = float(np.median(dw) * 1e3) if len(dw) else 0.0
    out["p95_mm"] = float(np.percentile(dw, 95) * 1e3) if len(dw) else 0.0
    out["p99_mm"] = float(np.percentile(dw, 99) * 1e3) if len(dw) else 0.0
    return out


# ----------------------------------------------------------------------------- observability
def observable_mask(
    model: ObjectModel,
    pts: np.ndarray,
    normals: np.ndarray,
    n_rays: int = OBSERVABLE_RAYS,
    escape: float = OBSERVABLE_ESCAPE_M,
    seed: int = 0,
) -> np.ndarray:
    """A sample is observable when at least one of ``n_rays`` hemisphere rays around its outward
    normal travels > ``escape`` m without hitting the object. Open / inconsistent meshes have no
    reliable outward side, so both sides are tried. Samples on the floor facing down are unobservable."""
    rng = np.random.default_rng(seed)
    n = np.asarray(normals, dtype=np.float64)
    sides = (1.0,) if model.normals_reliable else (1.0, -1.0)
    vis = np.zeros(len(pts), dtype=bool)
    for side in sides:
        nn = n * side
        for _ in range(n_rays):
            todo = np.nonzero(~vis)[0]
            if not len(todo):
                break
            d = rng.normal(size=(len(todo), 3))
            d /= np.linalg.norm(d, axis=1, keepdims=True)
            dot = (d * nn[todo]).sum(1)
            d[dot < 0] *= -1.0
            d = d + 0.15 * nn[todo]
            d /= np.linalg.norm(d, axis=1, keepdims=True)
            o = pts[todo] + nn[todo] * 1e-4
            vis[todo[model.escapes(o, d, escape)]] = True
    floor_down = (pts[:, 2] < FLOOR_Z) & (n[:, 2] < 0)
    if model.normals_reliable:
        vis &= ~floor_down
    else:
        vis &= ~((pts[:, 2] < FLOOR_Z) & (np.abs(n[:, 2]) > 0.5))  # open mesh: floor contact either way
    return vis


# ----------------------------------------------------------------------------- driver
def load_points_near(reader: PlyReader, lo: np.ndarray, hi: np.ndarray, chunk: int = 8_000_000) -> np.ndarray:
    """Chunked read of the PLY keeping only points inside the (margin-expanded) AABB."""
    parts = []
    for _, xyz in reader.iter_xyz(chunk):
        m = np.all((xyz >= lo) & (xyz <= hi) & np.isfinite(xyz), axis=1)
        if m.any():
            parts.append(xyz[m])
    return np.concatenate(parts) if parts else np.empty((0, 3), np.float32)


def evaluate_points(
    model: ObjectModel,
    samples: Samples,
    pts: np.ndarray,
    n_total: int | None = None,
    seed: int = 2026,
    tile_threshold: int = TILE_THRESHOLD,
    tile_cell: float = TILE_CELL_M,
    max_error_points: int = MAX_ERROR_POINTS,
    dup_cap: int = DUP_CAP,
    observable_subset: int = OBSERVABLE_SUBSET,
    with_regions: bool = True,
) -> tuple[dict, list[dict]]:
    """Evaluate an in-memory cloud. ``pts`` may be the AABB-margin prefiltered set; ``n_total`` is the
    size of the unfiltered cloud (defaults to len(pts))."""
    t0 = time.perf_counter()
    pts = np.asarray(pts, dtype=np.float32).reshape(-1, 3)
    lo, hi = model.aabb_min - AABB_MARGIN, model.aabb_max + AABB_MARGIN
    keep = np.all((pts >= lo) & (pts <= hi) & np.isfinite(pts), axis=1)
    if not keep.all():
        pts = pts[keep]
    n_total = len(keep) if n_total is None else int(n_total)
    n_out_aabb = n_total - len(pts)
    timing: dict[str, float] = {}

    near = nearest_to_gt(samples.points, pts, EXCLUDE_M, tile_threshold, tile_cell, dup_cap, seed)
    d_gt = near.d_gt
    timing["coverage_s"] = time.perf_counter() - t0
    cov = {f"{t}mm": coverage_at(d_gt, t * 1e-3) for t in THRESHOLDS_MM}

    t1 = time.perf_counter()
    sub = False
    ep = pts
    if len(pts) > max_error_points:
        ep = pts[np.random.default_rng(seed + 1).choice(len(pts), max_error_points, replace=False)]
        sub = True
    d_pts = model.distance(ep) if len(ep) else np.empty(0, np.float32)
    acc = accuracy_stats(d_pts, n_total, n_out_aabb, sub)
    if sub:
        frac_gt100 = acc["points_gt_100mm_in_aabb"] / max(1, len(ep))
        acc["points_gt_100mm_total"] = int(n_out_aabb + round(frac_gt100 * len(pts)))
    else:
        acc["points_gt_100mm_total"] = int(n_out_aabb + acc["points_gt_100mm_in_aabb"])
    timing["accuracy_s"] = time.perf_counter() - t1

    nn = near.nn_dist
    dup = {
        "points_checked": int(near.n_dup_checked),
        "duplicate_fraction_lt_0p5mm": float(np.mean(nn < DUP_M)) if len(nn) else 0.0,
        "nn_mode": near.mode,
    }
    if len(nn):
        s = (
            nn
            if len(nn) <= SPACING_SUBSAMPLE
            else nn[np.random.default_rng(seed + 2).choice(len(nn), SPACING_SUBSAMPLE, replace=False)]
        )
        q1, med, q3 = np.percentile(s, [25, 50, 75])
        dup.update(
            nn_spacing_median_mm=float(med * 1e3),
            nn_spacing_iqr_mm=float((q3 - q1) * 1e3),
            nn_spacing_p25_mm=float(q1 * 1e3),
            nn_spacing_p75_mm=float(q3 * 1e3),
        )

    t2 = time.perf_counter()
    rng = np.random.default_rng(seed + 3)
    nsub = min(observable_subset, len(samples.points))
    idx = rng.choice(len(samples.points), nsub, replace=False)
    vis = observable_mask(model, samples.points[idx], samples.normals[idx], seed=seed + 4)
    obs = {
        "subset_size": int(nsub),
        "observable_fraction": float(vis.mean()) if nsub else 0.0,
        "coverage_3mm_over_observable": float(np.mean(d_gt[idx][vis] <= COVER_M + 1e-12))
        if vis.any()
        else 0.0,
        "rays_per_sample": OBSERVABLE_RAYS,
        "escape_distance_m": OBSERVABLE_ESCAPE_M,
        "two_sided_open_mesh": not model.normals_reliable,
    }
    timing["observable_s"] = time.perf_counter() - t2

    rows: list[dict] = []
    reg_meta: dict = {}
    if with_regions:
        lab, names, kind = regions_mod.classify(
            samples.points, samples.normals, model.aabb_min, model.aabb_max
        )
        reg_meta = {"kind": kind}
        for i, nm in enumerate(names):
            m = lab == i
            if m.any():
                rows.append(
                    {
                        "region": nm,
                        "n_samples": int(m.sum()),
                        "coverage_3mm": float(np.mean(d_gt[m] <= COVER_M + 1e-12)),
                    }
                )
    timing["total_s"] = time.perf_counter() - t0
    metrics = {
        "n_gt_samples": int(len(samples.points)),
        "gt_area_m2": samples.area_m2,
        "coverage": cov,
        "coverage_3mm": cov["3mm"],
        "accuracy": acc,
        "duplicates_uniformity": dup,
        "observable": obs,
        "regions": {**reg_meta, "rows": rows},
        "tiling": {"mode": near.mode, "tiles": near.tiles, "threshold_points": tile_threshold},
        "timing_s": {k: round(v, 3) for k, v in timing.items()},
    }
    return metrics, rows


def evaluate(
    object_path,
    ply_path,
    out_dir,
    seed: int = 2026,
    n_samples: int | None = None,
    **kw,
) -> dict:
    t0 = time.perf_counter()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mesh = load_mesh(object_path)
    model = ObjectModel(mesh)
    n = n_samples or default_sample_count(float(mesh.area))
    samples = sample_surface(mesh, n, seed)
    t_prep = time.perf_counter() - t0
    reader = PlyReader(ply_path)
    pts = load_points_near(reader, model.aabb_min - AABB_MARGIN, model.aabb_max + AABB_MARGIN)
    t_load = time.perf_counter() - t0 - t_prep
    metrics, rows = evaluate_points(model, samples, pts, n_total=len(reader), seed=seed, **kw)
    metrics.update(
        label="evaluated after run (true metrics from ground truth)",
        object=str(object_path),
        object_sha256=sha256_file(object_path),
        ply=str(ply_path),
        ply_sha256=sha256_file(ply_path),
        seed=seed,
        sample_count_rule="max(1e6, area/(2mm)^2) capped at 5e6",
        scoring={"cover_mm": 3.0, "exclude_mm": 100.0},
        mesh={
            "faces": int(len(mesh.faces)),
            "watertight": bool(mesh.is_watertight),
            "aabb_min": model.aabb_min.tolist(),
            "aabb_max": model.aabb_max.tolist(),
        },
    )
    metrics["timing_s"].update(
        prepare_s=round(t_prep, 3),
        load_ply_s=round(t_load, 3),
        wall_total_s=round(time.perf_counter() - t0, 3),
    )
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    with open(out_dir / "regions.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["region", "n_samples", "coverage_3mm"])
        w.writeheader()
        w.writerows(rows)
    return metrics


def summary_lines(m: dict) -> list[str]:
    c, a, d, o = m["coverage"], m["accuracy"], m["duplicates_uniformity"], m["observable"]
    nan = float("nan")
    cov = "  ".join(f"{k} {c[k] * 100:.2f}" for k in ("1mm", "2mm", "5mm", "10mm", "100mm"))
    spacing = f"{d.get('nn_spacing_median_mm', nan):.3f} mm IQR {d.get('nn_spacing_iqr_mm', nan):.3f} mm"
    return [
        f"coverage@3mm {c['3mm'] * 100:.2f}%  ({cov})",
        f"RMS 3-100mm {a['rms_3_100mm_mm']:.3f} mm | RMS 0-100mm {a['rms_0_100mm_mm']:.3f} mm | "
        f"median {a['median_mm']:.3f} p95 {a['p95_mm']:.3f} p99 {a['p99_mm']:.3f} mm",
        f"points {a['points_total']} | >100mm {a['points_gt_100mm_total']} | "
        f"within 3mm {a['points_within_3mm']}",
        f"duplicates(<0.5mm) {d['duplicate_fraction_lt_0p5mm'] * 100:.2f}% | NN spacing median {spacing}",
        f"observable {o['observable_fraction'] * 100:.1f}% of surface | coverage@3mm over observable "
        f"{o['coverage_3mm_over_observable'] * 100:.2f}% | eval {m['timing_s']['wall_total_s']:.1f}s",
    ]
