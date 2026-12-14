"""Final export: raw store -> object.ply (+ preview, provenance, poses).

Filters (all per point, no averaging, every output row is one real measured point):
  a. drop mixed returns, predicted sigma > max_predicted_sigma_m, incidence > max_incidence_deg
     (PCA normals over 16 neighbours on a 5 mm voxel copy of each packet)
  b. keep only the discovered region of interest; drop points within
     max(hangar_margin_m, hangar_margin_sigmas * sigma) of the hangar surface
  c. keep-best: one voxel grid cell (voxel_m) keeps the real point with the lowest predicted sigma
  d. uniformity: greedy by sigma, drop points closer than min_spacing_m to a better kept point

Memory is bounded: points that survive (a)+(b) are bucketed into voxel-aligned spatial
shards on disk, each shard is reduced by (c)+(d) independently (with a halo of already
finalised neighbour points for (d)) and streamed straight into the PLY.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from controller.fusion.ply_writer import PlyStreamWriter, read_rows, write_ply
from controller.fusion.store import RawPointStore

DEFAULTS = {
    "max_predicted_sigma_m": 0.0025,
    "voxel_m": 0.0015,
    "min_spacing_m": 0.0026,
    "preview_points": 2_000_000,
    "max_incidence_deg": 75.0,
    "normal_voxel_m": 0.005,
    "normal_knn": 16,
    "hangar_margin_m": 0.004,
    "hangar_margin_sigmas": 4.0,
    # clusters that hug the building (catwalk rails, wall fittings and the edge returns around them)
    "structure_filter": True,
    "structure_reach_m": 0.25,      # a point this close to the building, above the floor band, hugs it
    "structure_floor_band_m": 0.4,  # nothing below this height counts as hugging (objects stand on the floor)
    "structure_fraction": 0.8,      # a cluster is building if this share of its points hug it
    "structure_cell_m": 0.5,        # clustering cell
    "structure_min_cell_points": 20,
    "roi_margin_m": 0.05,
    "shard_voxels": 2048,
    "incidence_tile_points": 20_000_000,
    "dist_chunk_points": 2_000_000,
    "flush_rows": 4_000_000,
    "seed": 12345,
}

REC = np.dtype([("xyz", "<f4", 3), ("sig", "<f4"), ("pid", "<i8"), ("idx", "<i4"), ("sid", "u1")])


# ----------------------------------------------------------------------------- incidence
def _incidence_block(world: np.ndarray, origin: np.ndarray, voxel: float, knn: int) -> np.ndarray:
    import open3d as o3d

    n = len(world)
    p = world.astype(np.float64) - origin
    k = np.floor(p / voxel).astype(np.int64)
    k -= k.min(0)
    dims = k.max(0) + 1
    key = (k[:, 0] * dims[1] + k[:, 1]) * dims[2] + k[:, 2]
    _, first, inv = np.unique(key, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    nv = len(first)
    cnt = np.bincount(inv, minlength=nv).astype(np.float64)
    cen = np.stack([np.bincount(inv, weights=p[:, a], minlength=nv) / cnt for a in range(3)], axis=1)
    if nv < 3:
        return np.full(n, 90.0)
    pcd = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(cen))
    pcd.estimate_normals(o3d.geometry.KDTreeSearchParamKNN(min(knn, nv)))
    nrm = np.asarray(pcd.normals)
    bad = ~np.isfinite(nrm).all(1) | (np.linalg.norm(nrm, axis=1) < 0.5)
    d = p / np.maximum(np.linalg.norm(p, axis=1), 1e-9)[:, None]
    cosv = np.abs(np.einsum("ij,ij->i", nrm[inv], d))
    inc = np.degrees(np.arccos(np.clip(cosv, 0.0, 1.0)))
    inc[bad[inv]] = 90.0
    return inc


def incidence_deg(world: np.ndarray, origin: np.ndarray, voxel=0.005, knn=16, tile_points=20_000_000):
    """Angle (deg) between the ray and the local PCA normal, per point."""
    n = len(world)
    if n <= tile_points:
        return _incidence_block(world, origin, voxel, knn)
    margin = 0.05
    az = np.arctan2(world[:, 1] - origin[1], world[:, 0] - origin[0]).astype(np.float64)
    azr = np.mod(az - az.min(), 2 * np.pi)
    nb = int(np.ceil(n / (0.6 * tile_points)))
    edges = np.quantile(azr, np.linspace(0, 1, nb + 1))
    edges[-1] = np.inf
    out = np.empty(n)
    for b in range(nb):
        a0, a1 = edges[b], edges[b + 1]
        core = (azr >= a0) & (azr < a1)
        slab = ((azr >= a0 - margin) & (azr < a1 + margin)) | (azr >= a0 - margin + 2 * np.pi) \
            | (azr < a1 + margin - 2 * np.pi)
        sel = np.nonzero(slab)[0]
        inc = _incidence_block(world[sel], origin, voxel, knn)
        in_core = core[sel]
        out[sel[in_core]] = inc[in_core]
    return out


# ----------------------------------------------------------------------------- reduction
def near_hangar(hangar, world: np.ndarray, sigma: np.ndarray, c: dict) -> np.ndarray:
    """Points too close to the building to be told apart from it (never exported)."""
    thresh = np.maximum(c["hangar_margin_m"], c["hangar_margin_sigmas"] * np.asarray(sigma, float))
    if hasattr(hangar, "near"):
        return hangar.near(world, thresh)
    return hangar.distance(world) < thresh


def best_per_voxel(world: np.ndarray, sigma: np.ndarray, voxel: float) -> np.ndarray:
    """Indices of the lowest-sigma point in each voxel (ties: first). Used to thin one packet
    before it is stored; the final export applies the same rule across packets."""
    if len(world) == 0:
        return np.zeros(0, np.int64)
    k = np.floor(np.asarray(world, np.float64) / voxel).astype(np.int64)
    k -= k.min(0)
    span = k.max(0) + 1
    key = (k[:, 0] * span[1] + k[:, 1]) * span[2] + k[:, 2]
    order = np.lexsort((sigma, key))
    ks = key[order]
    first = np.ones(len(ks), bool)
    first[1:] = ks[1:] != ks[:-1]
    return np.sort(order[first])


def keep_best(rec: np.ndarray, voxel: float, shard_voxels: int) -> np.ndarray:
    """One record per voxel: lowest predicted sigma (ties: lowest packet, index)."""
    vox = np.floor(rec["xyz"].astype(np.float64) / voxel).astype(np.int64)
    vox = np.mod(vox, shard_voxels)
    key = (vox[:, 0] * shard_voxels + vox[:, 1]) * shard_voxels + vox[:, 2]
    order = np.lexsort((rec["idx"], rec["pid"], rec["sig"], key))
    ks = key[order]
    first = np.ones(len(ks), bool)
    first[1:] = ks[1:] != ks[:-1]
    return rec[order[first]]


def _greedy_hash_py(pts, fixed, r):
    """Sequential greedy thinning with a hash grid of cell size r (compiled by numba when present).

    Points are visited in the order given (best first). A point is kept unless a point already
    kept, or a fixed point, lies closer than r. Exact, O(n)."""
    nf, n = len(fixed), len(pts)
    total = nf + n
    keep = np.zeros(n, np.bool_)
    if n == 0:
        return keep
    inv = 1.0 / r
    r2 = r * r
    mn0, mn1, mn2 = pts[0, 0], pts[0, 1], pts[0, 2]
    for i in range(n):
        mn0, mn1, mn2 = min(mn0, pts[i, 0]), min(mn1, pts[i, 1]), min(mn2, pts[i, 2])
    for i in range(nf):
        mn0, mn1, mn2 = min(mn0, fixed[i, 0]), min(mn1, fixed[i, 1]), min(mn2, fixed[i, 2])
    size = 16
    while size < 2 * total + 16:
        size *= 2
    mask = size - 1
    tkey = np.full(size, -1, np.int64)
    thead = np.full(size, -1, np.int64)
    nxt = np.full(total, -1, np.int64)
    for i in range(total):
        if i < nf:
            x, y, z = fixed[i, 0], fixed[i, 1], fixed[i, 2]
        else:
            x, y, z = pts[i - nf, 0], pts[i - nf, 1], pts[i - nf, 2]
        cx, cy, cz = int((x - mn0) * inv) + 1, int((y - mn1) * inv) + 1, int((z - mn2) * inv) + 1
        ok = True
        if i >= nf:
            for dx in range(-1, 2):
                for dy in range(-1, 2):
                    for dz in range(-1, 2):
                        key = ((cx + dx) * 2097152 + (cy + dy)) * 2097152 + (cz + dz)
                        h = (((cx + dx) * 73856093) ^ ((cy + dy) * 19349663) ^ ((cz + dz) * 83492791)) & mask
                        while tkey[h] != -1 and tkey[h] != key:
                            h = (h + 1) & mask
                        if tkey[h] == key:
                            q = thead[h]
                            while q != -1:
                                if q < nf:
                                    ax, ay, az = fixed[q, 0], fixed[q, 1], fixed[q, 2]
                                else:
                                    ax, ay, az = pts[q - nf, 0], pts[q - nf, 1], pts[q - nf, 2]
                                if (ax - x) ** 2 + (ay - y) ** 2 + (az - z) ** 2 < r2:
                                    ok = False
                                    break
                                q = nxt[q]
                        if not ok:
                            break
                    if not ok:
                        break
                if not ok:
                    break
        if ok:
            if i >= nf:
                keep[i - nf] = True
            key = (cx * 2097152 + cy) * 2097152 + cz
            h = ((cx * 73856093) ^ (cy * 19349663) ^ (cz * 83492791)) & mask
            while tkey[h] != -1 and tkey[h] != key:
                h = (h + 1) & mask
            tkey[h] = key
            nxt[i] = thead[h]
            thead[h] = i
    return keep


try:  # compiled path: millions of points per second
    import numba as _numba

    _greedy_hash = _numba.njit(cache=False, nogil=True)(_greedy_hash_py)
except Exception:  # pragma: no cover - numba is a listed dependency; this keeps the export usable without it
    _greedy_hash = None


def _greedy_pairs(pts: np.ndarray, r: float, fixed: np.ndarray | None = None) -> np.ndarray:
    """Reference implementation (KD-tree pairs). Same result as the hash-grid version."""
    n = len(pts)
    state = np.zeros(n, np.int8)
    if n == 0:
        return state == 1
    if fixed is not None and len(fixed):
        d, _ = cKDTree(fixed).query(pts, distance_upper_bound=r)
        state[np.isfinite(d)] = -1
    live = np.nonzero(state == 0)[0]
    if len(live) == 0:
        return state == 1
    pairs = cKDTree(pts[live]).query_pairs(r, output_type="ndarray")
    if len(pairs) == 0:
        state[live] = 1
        return state == 1
    a, b = live[pairs[:, 0]], live[pairs[:, 1]]
    lo, hi = np.minimum(a, b), np.maximum(a, b)  # lo is better (earlier)
    while True:
        und = state == 0
        if not und.any():
            break
        blocked = np.zeros(n, bool)
        m = und[lo] & und[hi]
        blocked[hi[m]] = True
        newkeep = und & ~blocked
        state[newkeep] = 1
        drop = np.zeros(n, bool)
        k_lo = newkeep[lo] & (state[hi] == 0)
        drop[hi[k_lo]] = True
        k_hi = newkeep[hi] & (state[lo] == 0)
        drop[lo[k_hi]] = True
        state[drop] = -1
        keep_pairs = (state[lo] == 0) & (state[hi] == 0)
        lo, hi = lo[keep_pairs], hi[keep_pairs]
    return state == 1


def greedy_spacing(pts: np.ndarray, r: float, fixed: np.ndarray | None = None) -> np.ndarray:
    """pts must be sorted best-first. Returns bool keep mask: the greedy maximal subset in which
    no two kept points are closer than r, preferring earlier (better) points. Points within r of
    a `fixed` point are dropped. Every dropped point therefore has a kept point within r."""
    if r <= 0:
        return np.ones(len(pts), bool)
    if _greedy_hash is None:
        return _greedy_pairs(pts, r, fixed)
    f = np.zeros((0, 3)) if fixed is None else np.ascontiguousarray(fixed, np.float64)
    return _greedy_hash(np.ascontiguousarray(pts, np.float64), f, float(r))


# ----------------------------------------------------------------------------- export
def _roi_bounds(roi):
    if roi is None:
        return None
    if hasattr(roi, "aabb_min"):
        return np.asarray(roi.aabb_min, float), np.asarray(roi.aabb_max, float)
    return np.asarray(roi[0], float), np.asarray(roi[1], float)


class _ShardBuffer:
    def __init__(self, root: Path, shard_voxels: int, voxel: float, flush_rows: int):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.sv = shard_voxels
        self.voxel = voxel
        self.flush_rows = flush_rows
        self.buf: dict[tuple, list[np.ndarray]] = {}
        self.rows = 0
        self.keys: set[tuple] = set()

    def _path(self, k):
        return self.root / f"s_{k[0]}_{k[1]}_{k[2]}.bin"

    def add(self, rec: np.ndarray) -> None:
        if len(rec) == 0:
            return
        vox = np.floor(rec["xyz"].astype(np.float64) / self.voxel).astype(np.int64)
        sh = np.floor_divide(vox, self.sv)
        shmin = sh.min(0)
        dims = sh.max(0) - shmin + 1
        key = (((sh[:, 0] - shmin[0]) * dims[1] + (sh[:, 1] - shmin[1])) * dims[2]) + (sh[:, 2] - shmin[2])
        order = np.argsort(key, kind="stable")
        ks = key[order]
        cuts = np.nonzero(np.diff(ks))[0] + 1
        for grp in np.split(order, cuts):
            s0 = sh[grp[0]]
            self.buf.setdefault((int(s0[0]), int(s0[1]), int(s0[2])), []).append(rec[grp])
        self.rows += len(rec)
        if self.rows >= self.flush_rows:
            self.flush()

    def flush(self) -> None:
        for k, lst in self.buf.items():
            with open(self._path(k), "ab") as f:
                for a in lst:
                    f.write(a.tobytes())
            self.keys.add(k)
        self.buf.clear()
        self.rows = 0

    def load(self, k) -> np.ndarray:
        return np.fromfile(self._path(k), dtype=REC)

_SUB = 5  # fine cells per clustering cell and axis
_OFF = 1 << 20


def _pack(ijk: np.ndarray) -> np.ndarray:
    q = ijk.astype(np.int64) + _OFF
    return (q[:, 0] << 42) | (q[:, 1] << 21) | q[:, 2]


def _unpack(key: np.ndarray) -> np.ndarray:
    m = (1 << 21) - 1
    return np.column_stack([(key >> 42) & m, (key >> 21) & m, key & m]).astype(np.int64) - _OFF


class StructureClusters:
    """Finds clusters of kept points that lie along the building rather than on an object.

    Counts points on a fine grid during the per-packet pass. Afterwards, connected groups of
    occupied clustering cells in which most points are within `structure_reach_m` of the hangar
    (and above the floor band) are marked as building. Uses only the hangar map and the points."""

    def __init__(self, c: dict):
        self.cell = float(c["structure_cell_m"])
        self.fine = self.cell / _SUB
        self.c = c
        self._keys: list[np.ndarray] = []
        self._cnt: list[np.ndarray] = []
        self._rows = 0

    def add(self, world: np.ndarray) -> None:
        if len(world) == 0:
            return
        k, n = np.unique(_pack(np.floor(world / self.fine)), return_counts=True)
        self._keys.append(k)
        self._cnt.append(n)
        self._rows += len(k)
        if self._rows > 20_000_000:
            self._reduce()

    def _reduce(self):
        if not self._keys:
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        k = np.concatenate(self._keys)
        n = np.concatenate(self._cnt)
        u, inv = np.unique(k, return_inverse=True)
        tot = np.bincount(inv, weights=n, minlength=len(u)).astype(np.int64)
        self._keys, self._cnt, self._rows = [u], [tot], len(u)
        return u, tot

    def building_cells(self, hangar) -> np.ndarray:
        """Packed keys of the clustering cells that belong to building-hugging clusters."""
        from scipy import ndimage

        u, tot = self._reduce()
        if len(u) == 0:
            return np.zeros(0, np.int64)
        fijk = _unpack(u)
        centre = (fijk + 0.5) * self.fine
        hug = np.zeros(len(u), bool)
        above = centre[:, 2] > self.c["structure_floor_band_m"]
        if above.any():
            hug[above] = hangar.distance(centre[above]) < self.c["structure_reach_m"]
        cijk = np.floor_divide(fijk, _SUB)
        ck, inv = np.unique(_pack(cijk), return_inverse=True)
        ctot = np.bincount(inv, weights=tot, minlength=len(ck))
        chug = np.bincount(inv, weights=tot * hug, minlength=len(ck))
        cc = _unpack(ck)
        lo = cc.min(0)
        occ = np.zeros(tuple(cc.max(0) - lo + 1), bool)
        solid = ctot >= self.c["structure_min_cell_points"]
        g = cc - lo
        occ[g[solid, 0], g[solid, 1], g[solid, 2]] = True
        lab, n = ndimage.label(occ, structure=np.ones((3, 3, 3), bool))
        cl = lab[g[:, 0], g[:, 1], g[:, 2]]  # 0 for sparse cells, which are left alone
        t = np.bincount(cl, weights=ctot, minlength=n + 1)
        h = np.bincount(cl, weights=chug, minlength=n + 1)
        bad = (h >= self.c["structure_fraction"] * np.maximum(t, 1)) & (np.arange(n + 1) > 0)
        return ck[bad[cl]]

    def keep(self, xyz: np.ndarray, building: np.ndarray) -> np.ndarray:
        if len(building) == 0:
            return np.ones(len(xyz), bool)
        return ~np.isin(_pack(np.floor(xyz.astype(np.float64) / self.cell)), building)


def export(store: RawPointStore, out_dir, cfg: dict | None = None, hangar=None, roi=None) -> dict:
    c = dict(DEFAULTS)
    cfg = cfg or {}
    c.update(cfg.get("export", cfg))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if hangar is None:
        from common.hangar_map import HangarMap

        hangar = HangarMap()
    bounds = _roi_bounds(roi)
    vox, sv = float(c["voxel_m"]), int(c["shard_voxels"])
    shards = _ShardBuffer(out / "_shards", sv, vox, int(c["flush_rows"]))
    stats = {"input": 0, "after_mixed_sigma": 0, "after_roi": 0, "after_hangar": 0, "after_incidence": 0,
             "after_keep_best": 0, "structure_cluster_points": 0, "output": 0}
    clusters = StructureClusters(c) if c["structure_filter"] else None

    # ---------------------------------------------------------------- pass 1: per packet filters
    for pkt in store.iter_packets():
        n = len(pkt.xyz)
        stats["input"] += n
        ok = (pkt.mixed == 0) & (pkt.sigma <= c["max_predicted_sigma_m"]) & np.isfinite(pkt.xyz).all(1)
        idx = np.nonzero(ok)[0].astype(np.int64)
        stats["after_mixed_sigma"] += len(idx)
        if len(idx) == 0:
            continue
        world = pkt.world(idx)
        origin = pkt.T[:3, 3]
        # region of interest first (cheap): the object lives inside the discovered box
        if bounds is not None:
            inb = np.all((world >= bounds[0] - c["roi_margin_m"]) & (world <= bounds[1] + c["roi_margin_m"]), axis=1)
            idx, world = idx[inb], world[inb]
        stats["after_roi"] += len(idx)
        if len(idx) == 0:
            continue
        # hangar-surface proximity. No floor exception: a station's range offset (1.2 mm, 1 sigma)
        # lifts bare floor by a few mm, so anything that close to the building is not exported.
        keep = ~near_hangar(hangar, world, pkt.sigma[idx], c)
        idx, world = idx[keep], world[keep]
        stats["after_hangar"] += len(idx)
        if len(idx) == 0:
            continue
        inc = incidence_deg(world, origin, c["normal_voxel_m"], int(c["normal_knn"]),
                            int(c["incidence_tile_points"]))
        good = inc <= c["max_incidence_deg"]
        idx, world = idx[good], world[good]
        stats["after_incidence"] += len(idx)
        if len(idx) == 0:
            continue
        if clusters is not None:
            clusters.add(world)
        rec = np.empty(len(idx), REC)
        rec["xyz"] = world
        rec["sig"] = pkt.sigma[idx]
        rec["pid"] = pkt.packet_id
        rec["idx"] = pkt.original_index(idx)
        rec["sid"] = pkt.sensor_index
        shards.add(rec)
    shards.flush()

    # ---------------------------------------------------------------- pass 2: shard reduction
    prov_pid = open(out / "_prov_pid.bin", "wb")
    prov_idx = open(out / "_prov_idx.bin", "wb")
    ply = PlyStreamWriter(out / "object.ply")
    contributing: set[int] = set()
    r = float(c["min_spacing_m"])
    borders: dict[tuple, np.ndarray] = {}
    building = clusters.building_cells(hangar) if clusters is not None else np.zeros(0, np.int64)
    for k in sorted(shards.keys):
        rec = keep_best(shards.load(k), vox, sv)
        stats["after_keep_best"] += len(rec)
        if len(building) and len(rec):
            ok = clusters.keep(rec["xyz"], building)
            stats["structure_cluster_points"] += int((~ok).sum())
            rec = rec[ok]
        order = np.lexsort((rec["idx"], rec["pid"], rec["sig"]))
        rec = rec[order]
        pts = rec["xyz"].astype(np.float64)
        # halo: finalised points of neighbouring shards close to this shard
        lo = np.array(k) * sv * vox - r
        hi = (np.array(k) + 1) * sv * vox + r
        halo = [b for kk, b in borders.items() if max(abs(np.array(kk) - np.array(k))) <= 1 and len(b)]
        fixed = None
        if halo:
            h = np.concatenate(halo)
            fixed = h[((h >= lo) & (h <= hi)).all(1)]
        kept = greedy_spacing(pts, r, fixed)
        rec, pts = rec[kept], pts[kept]
        if len(rec):
            ply.write(rec["xyz"], rec["sid"])
            prov_pid.write(rec["pid"].astype("<i8").tobytes())
            prov_idx.write(rec["idx"].astype("<i4").tobytes())
            contributing.update(np.unique(rec["pid"]).tolist())
            slo = np.array(k) * sv * vox
            shi = (np.array(k) + 1) * sv * vox
            edge = ((pts < slo + r) | (pts > shi - r)).any(1)
            borders[k] = pts[edge]
        stats["output"] += len(rec)
    n_out = ply.close()
    prov_pid.close()
    prov_idx.close()

    # ---------------------------------------------------------------- provenance, poses, preview
    pid_arr = np.memmap(out / "_prov_pid.bin", dtype="<i8", mode="r") if n_out else np.zeros(0, "<i8")
    idx_arr = np.memmap(out / "_prov_idx.bin", dtype="<i4", mode="r") if n_out else np.zeros(0, "<i4")
    np.savez(out / "provenance.npz", packet_id=pid_arr, index=idx_arr)
    del pid_arr, idx_arr
    (out / "poses.json").write_text(json.dumps(
        {str(p): store.pose(p).tolist() for p in sorted(contributing)}))
    ro = getattr(store, "range_offset", None)
    (out / "packet_calibration.json").write_text(json.dumps(
        {str(p): {"range_offset_m": float(ro(p)) if ro else 0.0} for p in sorted(contributing)}))
    (out / "poses_meta.json").write_text(json.dumps(
        {str(p): {"sensor_index": store.sensor_index(p),
                  "cov6": None if store.cov6(p) is None else np.asarray(store.cov6(p)).tolist()}
         for p in sorted(contributing)}))
    if n_out:
        rows = read_rows(out / "object.ply", mmap=True)
        k = int(c["preview_points"])
        if n_out <= k:
            sel = np.arange(n_out)
        else:
            sel = np.sort(np.random.default_rng(c["seed"]).choice(n_out, size=k, replace=False))
        sub = np.asarray(rows[sel])
        write_ply(out / "object_preview.ply", np.stack([sub["x"], sub["y"], sub["z"]], 1), sub["s"])
        del rows
    else:
        write_ply(out / "object_preview.ply", np.zeros((0, 3), np.float32), 0)
    for f in ("_prov_pid.bin", "_prov_idx.bin"):
        (out / f).unlink(missing_ok=True)
    shutil.rmtree(out / "_shards", ignore_errors=True)
    stats["n_packets_contributing"] = len(contributing)
    (out / "export_stats.json").write_text(json.dumps(stats, indent=1))
    return stats
