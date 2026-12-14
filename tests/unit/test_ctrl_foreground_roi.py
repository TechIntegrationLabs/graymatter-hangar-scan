import numpy as np
import pytest

from common import se3
from common.hangar_map import HangarMap
from contracts import signing
from contracts.messages import PointBatch
from controller.discovery.foreground import extract_foreground
from controller.discovery.roi import RoiAccumulator
from controller.localization.station import StationPose


@pytest.fixture(scope="module")
def hangar():
    return HangarMap()


def _station(x, y, yaw=0.0, z=1.6):
    return StationPose(se3.from_planar(x, y, yaw, z), np.eye(6) * 1e-8, True)


def _batch(station, world_pts, q=0.0004):
    p = se3.apply(se3.inv(station.T_world_sensor), world_pts).astype(np.float32)
    n = len(p)
    return PointBatch(1, signing.GENESIS, "", "tls0", 0.0, p, np.full(n, q, np.float32),
                      np.zeros(n, np.uint8))


def _rays(hangar, station, az, el, boxes=(), plates=()):
    """Analytic scene: hangar by ray cast, boxes (lo, hi) and floor plates by slab tests."""
    o = station.T_world_sensor[:3, 3]
    AZ, EL = np.meshgrid(az, el)
    d_s = np.stack([np.cos(EL) * np.cos(AZ), np.cos(EL) * np.sin(AZ), np.sin(EL)], -1).reshape(-1, 3)
    d = d_s @ station.T_world_sensor[:3, :3].T
    r = hangar.cast(np.broadcast_to(o, d.shape), d)
    for lo, hi in list(boxes) + list(plates):
        lo, hi = np.asarray(lo, float), np.asarray(hi, float)
        with np.errstate(divide="ignore", invalid="ignore"):
            t1, t2 = (lo - o) / d, (hi - o) / d
        tn = np.nanmax(np.minimum(t1, t2), axis=1)
        tf = np.nanmin(np.maximum(t1, t2), axis=1)
        hit = (tn <= tf) & (tn > 0) & (tn < r)
        r = np.where(hit, tn, r)
    return o + d * r[:, None], r


def test_foreground_only_on_box(hangar):
    st = _station(0.0, 0.0)
    az = np.linspace(-0.3, 0.3, 160)
    el = np.linspace(-0.25, 0.05, 120)
    box = ([8.0, -0.6, 0.0], [8.5, 0.6, 1.2])
    world, r = _rays(hangar, st, az, el, boxes=[box])
    on_box = ((world >= np.array(box[0]) - 1e-6) & (world <= np.array(box[1]) + 1e-6)).all(1)
    assert on_box.sum() > 200
    rng = np.random.default_rng(0)
    world = world + rng.normal(0, 0.0004, world.shape)
    res = extract_foreground(_batch(st, world), st, hangar, margin_m=0.08)
    high = on_box & (world[:, 2] > 0.09)  # lowest 8 cm lie within the hangar-surface margin
    assert res.fg_mask[high].mean() > 0.97
    assert (res.fg_mask | res.floor_mask)[on_box].mean() > 0.97  # floor path recovers the base
    assert res.fg_mask[~on_box].sum() == 0
    assert res.floor_mask[~on_box].sum() == 0


def test_floor_plate_candidates(hangar):
    st = _station(0.0, 0.0)
    az = np.linspace(-0.4, 0.4, 300)
    el = np.linspace(-0.25, -0.05, 120)
    plate = ([6.0, -1.0, 0.0], [8.0, 0.0, 0.005])
    world, r = _rays(hangar, st, az, el, plates=[plate])
    on_plate = ((world[:, 2] > 0.0045) & (world[:, 0] > 5.9) & (world[:, 0] < 8.1)
                & (np.abs(world[:, 1] + 0.5) < 0.5))
    assert on_plate.sum() > 100
    res = extract_foreground(_batch(st, world, q=0.0003), st, hangar, margin_m=0.08)
    assert res.floor_mask[on_plate].mean() > 0.9
    assert res.floor_mask[~on_plate].sum() == 0
    assert res.fg_mask.sum() == 0  # too thin for the range test


def test_roi_cube_plate_rejects_noise(hangar):
    rng = np.random.default_rng(5)
    acc = RoiAccumulator(0.35, 30, 2, 0.5)
    cube = ([4.85, 4.85, 0.0], [5.15, 5.15, 0.3])
    plate = ([-10.0, 8.0, 0.0], [-8.0, 9.0, 0.005])
    for i, (x, y) in enumerate([(0.0, 0.0), (12.0, 2.0), (3.0, 12.0)]):
        st = _station(x, y)
        pts = []
        for tgt in ((5.0, 5.0), (-9.0, 8.5)):
            yaw = np.arctan2(tgt[1] - y, tgt[0] - x)
            st = _station(x, y, yaw)
            az = np.linspace(-0.12, 0.12, 240)
            el = np.linspace(-0.3, 0.05, 160)
            w, _ = _rays(hangar, st, az, el, boxes=[cube], plates=[plate])
            w = w + rng.normal(0, 0.0004, w.shape)
            res = extract_foreground(_batch(st, w, q=0.0003), st, hangar)
            pts.append(res.points)
        noise = rng.uniform([-30, -30, 0.5], [30, 30, 3.0], (60, 3)).astype(np.float32)
        acc.add(i, np.concatenate(pts), noise)
    roi = acc.compute()
    assert roi.ok
    lo, hi = roi.aabb_min, roi.aabb_max
    assert (lo[:2] <= [4.85, 4.85]).all() and (hi[:2] >= [5.15, 5.15]).all()
    assert (lo[:2] <= [-10.0, 8.0]).all() and (hi[:2] >= [-8.0, 9.0]).all()
    # isolated noise must not enlarge the box beyond cube/plate + pad
    assert lo[0] >= -10.6 and hi[0] <= 5.7 and lo[1] >= 4.3 and hi[1] <= 9.6
    assert roi.n_clusters == 2


def test_roi_large_object_single_view():
    acc = RoiAccumulator()
    rng = np.random.default_rng(1)
    n = 400000
    fus = np.column_stack([rng.uniform(-30, 30, n), rng.choice([-3.0, 3.0], n), rng.uniform(1, 8, n)])
    acc.add("a", fus.astype(np.float32))
    roi = acc.compute()
    assert roi.ok and roi.aabb_max[0] - roi.aabb_min[0] > 59


def test_roi_ignores_a_sparse_streak_along_a_wall():
    # A dense object plus a long thin line of stray returns seen from every station.
    # The line has plenty of points in total but is nowhere dense, so it must not widen the box.
    rng = np.random.default_rng(3)
    acc = RoiAccumulator(0.35, 30, 2, 0.5)
    box = rng.uniform([-1, -1, 0], [1, 1, 1.5], (20000, 3))
    streak = np.column_stack([np.linspace(-30, 30, 400), np.full(400, 35.9), rng.uniform(0.4, 0.9, 400)])
    for s in ("a", "b", "c"):
        acc.add(s, box.astype(np.float32), streak.astype(np.float32))
    r = acc.compute()
    assert r.ok and r.n_clusters == 1
    assert r.aabb_max[1] < 3.0 and r.aabb_min[0] > -3.0
