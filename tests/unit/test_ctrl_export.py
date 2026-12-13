import json

import numpy as np
import pytest

from common import se3
from contracts import signing
from contracts.messages import PointBatch
from controller.fusion.export import export, greedy_spacing, incidence_deg
from controller.fusion.ply_writer import read_ply
from controller.fusion.store import RawPointStore
from controller.localization.station import StationPose


class _NoHangar:
    def distance(self, p):
        return np.full(len(p), 10.0)


CFG = {"max_predicted_sigma_m": 0.0025, "voxel_m": 0.0015, "min_spacing_m": 0.001, "preview_points": 1000}


def _plane_batch(rng, pid, n, x0, T_inv, q=0.0003):
    """Points on the plane x = x0 seen from the sensor (world = sensor-mounted at pose T)."""
    ww = np.column_stack([np.full(n, x0), rng.uniform(-0.2, 0.2, n), rng.uniform(0.3, 0.7, n)])
    p = se3.apply(T_inv, ww).astype(np.float32)
    return PointBatch(pid, signing.GENESIS, "", "tls0", 0.0, p, np.full(n, q, np.float32),
                      np.zeros(n, np.uint8))


def _station(T):
    return StationPose(T, np.eye(6) * 1e-10, True)


def _build(n_packets=10, n=10_000, seed=0, spill=20_000_000, tmp=None):
    rng = np.random.default_rng(seed)
    store = RawPointStore(tmp, spill_points=spill)
    for pid in range(n_packets):
        ox, oy, yaw = rng.uniform(-0.5, 0.5), rng.uniform(-0.5, 0.5), rng.uniform(-0.2, 0.2)
        T = se3.from_xyz_rpy(ox, oy, 1.6, 0, 0, yaw)
        T[:3, 3] += [-3.0, 0.0, 0.0]
        b = _plane_batch(rng, pid, n, 0.0, se3.inv(T), q=rng.uniform(0.0002, 0.001))
        store.add(b, _station(T), sensor_index=pid % 3)
    return store


def test_exact_provenance_and_properties(tmp_path):
    store = _build(10, 10_000, tmp=tmp_path / "raw")
    out = tmp_path / "out"
    stats = export(store, out, CFG, hangar=_NoHangar())
    xyz, sid = read_ply(out / "object.ply")
    prov = np.load(out / "provenance.npz")
    pid, idx = prov["packet_id"], prov["index"]
    poses = json.loads((out / "poses.json").read_text())
    assert pid.dtype == np.int64 and idx.dtype == np.int32
    assert len(xyz) == len(pid) == len(idx) == stats["output"] > 1000
    for p in np.unique(pid):
        m = pid == p
        pkt = store.get(int(p))
        T = np.array(poses[str(int(p))])
        expect = (pkt.xyz[idx[m]].astype(np.float64) @ T[:3, :3].T + T[:3, 3]).astype(np.float32)
        assert np.array_equal(xyz[m], expect)
        assert (sid[m] == store.sensor_index(int(p))).all()
    # spacing + one point per voxel
    from scipy.spatial import cKDTree

    d, _ = cKDTree(xyz.astype(np.float64)).query(xyz.astype(np.float64), k=2)
    assert d[:, 1].min() >= CFG["min_spacing_m"] - 1e-9
    vox = np.floor(xyz.astype(np.float64) / CFG["voxel_m"]).astype(np.int64)
    assert len(np.unique(vox, axis=0)) == len(xyz)
    assert (out / "object_preview.ply").exists()
    assert len(read_ply(out / "object_preview.ply")[0]) == min(1000, len(xyz))


def test_best_sigma_kept_and_sigma_cut(tmp_path):
    store = _build(10, 10_000, seed=1, tmp=tmp_path / "raw")
    out = tmp_path / "out"
    export(store, out, {**CFG, "min_spacing_m": 0.0}, hangar=_NoHangar())
    xyz, _ = read_ply(out / "object.ply")
    prov = np.load(out / "provenance.npz")
    # brute force: every input point with sigma<=cut, grouped by voxel -> min sigma
    best = {}
    all_sig = {}
    for pkt in store.iter_packets():
        w = pkt.world()
        ok = pkt.sigma <= CFG["max_predicted_sigma_m"]
        v = np.floor(w.astype(np.float64) / CFG["voxel_m"]).astype(np.int64)
        for i in np.nonzero(ok)[0]:
            k = tuple(v[i])
            if k not in best or pkt.sigma[i] < best[k]:
                best[k] = pkt.sigma[i]
        all_sig[pkt.packet_id] = pkt.sigma
    # incidence ~0 here (plane facing the sensors), so no incidence drops expected except at edges
    pairs = zip(prov["packet_id"], prov["index"], strict=True)
    out_sig = np.array([all_sig[int(p)][int(i)] for p, i in pairs])
    assert out_sig.max() <= CFG["max_predicted_sigma_m"]
    v = np.floor(xyz.astype(np.float64) / CFG["voxel_m"]).astype(np.int64)
    for k, s in zip(map(tuple, v), out_sig, strict=True):
        assert s == pytest.approx(best[k], abs=0) or s <= best[k] + 1e-12
    # every output point exists in the input (float32 membership)
    inp = set()
    for pkt in store.iter_packets():
        inp.update(map(tuple, pkt.world().tolist()))
    assert all(tuple(r) in inp for r in xyz.tolist())


def test_filters_mixed_incidence_hangar(tmp_path):
    rng = np.random.default_rng(4)
    store = RawPointStore(tmp_path / "raw")
    T = se3.from_planar(-3.0, 0.0, 0.0, 1.6)
    b = _plane_batch(rng, 0, 4000, 0.0, se3.inv(T))
    b.mixed[:1000] = 1
    store.add(b, _station(T), 0)
    # grazing plane (almost parallel to the ray): incidence ~ 88 deg
    n = 4000
    ww = np.column_stack([rng.uniform(-2.9, 2.0, n), np.full(n, 0.1) + rng.uniform(-1e-4, 1e-4, n),
                          rng.uniform(1.55, 1.65, n)])
    ww = ww[np.argsort(ww[:, 0])]
    pb = PointBatch(1, signing.GENESIS, "", "tls0", 0.0, se3.apply(se3.inv(T), ww).astype(np.float32),
                    np.full(n, 0.0003, np.float32), np.zeros(n, np.uint8))
    store.add(pb, _station(T), 0)
    out = tmp_path / "o"
    export(store, out, {**CFG, "min_spacing_m": 0.0}, hangar=_NoHangar())
    prov = np.load(out / "provenance.npz")
    p0 = prov["index"][prov["packet_id"] == 0]
    assert p0.min() >= 1000  # mixed dropped
    assert (prov["packet_id"] == 1).sum() < 0.08 * 4000  # grazing dropped by incidence

    class Near:
        def distance(self, p):
            return np.full(len(p), 0.001)  # everything lies on the hangar surface

    out2 = tmp_path / "o2"
    export(store, out2, {**CFG, "min_spacing_m": 0.0}, hangar=Near())
    assert len(read_ply(out2 / "object.ply")[0]) == 0


def test_roi_crop_and_no_floor_leak(tmp_path):
    """Only the discovered region is exported, and bare floor lifted a few mm by a station's
    range offset never is (there is deliberately no floor exception)."""
    rng = np.random.default_rng(6)
    store = RawPointStore(tmp_path / "raw")
    T = se3.from_planar(-3.0, 0.0, 0.0, 1.6)
    n = 3000
    inside = np.column_stack([rng.uniform(0, 0.4, n), rng.uniform(-0.2, 0.2, n), rng.uniform(0.05, 0.2, n)])
    outside = inside + np.array([5.0, 0.0, 0.0])
    lifted_floor = np.column_stack([rng.uniform(0, 0.4, n), rng.uniform(-0.2, 0.2, n), rng.uniform(0.0025, 0.0035, n)])
    for pid, ww in enumerate((inside, outside, lifted_floor)):
        pb = PointBatch(pid, signing.GENESIS, "", "tls0", 0.0, se3.apply(se3.inv(T), ww).astype(np.float32),
                        np.full(n, 0.0003, np.float32), np.zeros(n, np.uint8))
        store.add(pb, _station(T), 0)

    class Floor:
        def distance(self, p):
            return np.abs(np.asarray(p)[:, 2])

    roi = (np.array([-0.5, -0.5, 0.0]), np.array([1.0, 0.5, 1.0]))
    export(store, tmp_path / "a", {**CFG, "min_spacing_m": 0.0, "max_incidence_deg": 90.0}, hangar=Floor(), roi=roi)
    prov = np.load(tmp_path / "a" / "provenance.npz")
    assert (prov["packet_id"] == 0).sum() > 100
    assert (prov["packet_id"] == 1).sum() == 0  # outside the region of interest
    assert (prov["packet_id"] == 2).sum() == 0  # within the hangar margin of the floor


def test_subset_store_keeps_original_row_index(tmp_path):
    """A packet stored through a keep-mask must still export the row numbers of the original
    packet, or the provenance audit could not find the measurement."""
    rng = np.random.default_rng(7)
    store = RawPointStore(tmp_path / "raw", spill_points=10)  # force the spill path
    T = se3.from_planar(-3.0, 0.0, 0.0, 1.6)
    n = 2000
    ww = np.column_stack([rng.uniform(0, 0.4, n), rng.uniform(-0.2, 0.2, n), rng.uniform(0.05, 0.2, n)])
    pb = PointBatch(0, signing.GENESIS, "", "tls0", 0.0, se3.apply(se3.inv(T), ww).astype(np.float32),
                    np.full(n, 0.0003, np.float32), np.zeros(n, np.uint8))
    keep = np.zeros(n, bool)
    keep[1000:] = True
    store.add(pb, _station(T), 0, keep=keep)
    assert store.get(0).xyz.shape[0] == 1000
    export(store, tmp_path / "a", {**CFG, "min_spacing_m": 0.0, "max_incidence_deg": 90.0}, hangar=_NoHangar())
    prov = np.load(tmp_path / "a" / "provenance.npz")
    assert len(prov["index"]) > 100 and prov["index"].min() >= 1000
    xyz = read_ply(tmp_path / "a" / "object.ply")[0]
    back = se3.apply(T, pb.xyz[prov["index"]].astype(np.float64)).astype(np.float32)
    assert np.abs(back - xyz).max() < 1e-5


def test_spill_and_greedy_spacing(tmp_path):
    store = _build(4, 5000, seed=2, spill=1000, tmp=tmp_path / "raw")
    assert store._disk and not store._mem
    out = tmp_path / "out"
    stats = export(store, out, CFG, hangar=_NoHangar())
    assert stats["output"] > 0
    pts = np.random.default_rng(0).uniform(0, 0.01, (3000, 3))
    keep = greedy_spacing(pts, 0.001)
    from scipy.spatial import cKDTree

    k = pts[keep]
    d, _ = cKDTree(k).query(k, k=2)
    assert d[:, 1].min() >= 0.001
    # maximal: every dropped point is within r of a kept one
    dd, _ = cKDTree(k).query(pts[~keep])
    assert (dd < 0.001).all()


def test_incidence_tiling_matches_block():
    rng = np.random.default_rng(0)
    n = 30000
    ang = rng.uniform(-1.0, 1.0, n)
    w = np.column_stack([3 * np.cos(ang), 3 * np.sin(ang), rng.uniform(0, 1, n)]).astype(np.float32)
    o = np.zeros(3)
    a = incidence_deg(w, o, tile_points=10**9)
    b = incidence_deg(w, o, tile_points=8000)
    assert np.mean(np.abs(a - b) < 2.0) > 0.98


def test_hangar_near_matches_exact_distance():
    from common.hangar_map import HangarMap

    hm = HangarMap()
    rng = np.random.default_rng(3)
    n = 20000
    floor = np.column_stack([rng.uniform(-39, 39, n), rng.uniform(-35, 35, n), rng.uniform(0, 0.02, n)])
    free = np.column_stack([rng.uniform(-39, 39, n), rng.uniform(-35, 35, n), rng.uniform(0, 30, n)])
    wall = np.column_stack([rng.uniform(39.9, 40.05, n), rng.uniform(-35, 35, n), rng.uniform(0, 20, n)])
    pts = np.vstack([floor, free, wall])
    thresh = rng.uniform(0.004, 0.012, len(pts))
    assert np.array_equal(hm.near(pts, thresh), hm.distance(pts) < thresh)


def test_best_per_voxel_keeps_lowest_sigma_in_each_cell():
    from controller.fusion.export import best_per_voxel

    rng = np.random.default_rng(4)
    w = rng.uniform(0, 0.03, (5000, 3))
    s = rng.uniform(0.0005, 0.002, 5000)
    keep = best_per_voxel(w, s, 0.0015)
    cells = {}
    for i, c in enumerate(map(tuple, np.floor(w / 0.0015).astype(int))):
        if c not in cells or s[i] < s[cells[c]]:
            cells[c] = i
    assert sorted(cells.values()) == keep.tolist()
