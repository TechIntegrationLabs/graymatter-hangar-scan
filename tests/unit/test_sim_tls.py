import math

import numpy as np
import pytest
import trimesh

from sim.sensors.tls import CAP_RAYS, CaptureTooLarge, grid_axes
from tests.sim_support import FakeUnit, box_mesh, hangar_mesh, make_tls, make_world


def _plane_world():
    # thin slab whose front face is the plane x = 10
    return make_world(None, hangar=box_mesh((0.2, 300.0, 300.0), (10.1, 0.0, 0.0)), with_targets=False)


def _residual(res):
    r = np.linalg.norm(res.xyz.astype(np.float64), axis=1)
    ux = res.xyz[:, 0].astype(np.float64) / r
    return r - 10.0 / ux


def test_range_noise_matches_datasheet_at_10m_normal_incidence():
    tls = make_tls(_plane_world(), mount_z=0.0)
    res = tls.capture(-0.02, 0.02, -0.02, 0.02, 0.0005)
    assert len(res.xyz) > 6000
    p = tls.p
    expected = p.factor * (p.a + p.b * 10.0)
    assert np.std(_residual(res)) == pytest.approx(expected, rel=0.2)
    # quality is the predicted sigma and agrees
    assert np.median(res.quality) == pytest.approx(expected, rel=0.05)
    assert res.mixed.sum() == 0


def test_station_offset_constant_within_setup_and_changes_across_setups():
    unit = FakeUnit()
    tls = make_tls(_plane_world(), unit=unit, mount_z=0.0)
    w = (-0.01, 0.01, -0.01, 0.01, 0.0005)
    m1 = _residual(tls.capture(*w)).mean()
    m2 = _residual(tls.capture(*w)).mean()  # same setup
    assert abs(m1 - m2) < 3e-5
    unit.setup_id = 1
    m3 = _residual(tls.capture(*w)).mean()
    unit.setup_id = 2
    m4 = _residual(tls.capture(*w)).mean()
    assert abs(m3 - m1) > 1e-4 and abs(m4 - m3) > 1e-4
    # the shift is exactly the drawn range offset + ppm scale error (10 m)
    o1, p1, _ = tls.setup_params(0)
    o3, p3, _ = tls.setup_params(1)
    assert (m3 - m1) == pytest.approx((o3 - o1) + (p3 - p1) * 1e-6 * 10.0, abs=3e-5)


def test_full_dome_timing_matches_datasheet():
    tls = make_tls(make_world(None, with_targets=False))
    step = 0.0006
    az, el = grid_axes(-math.pi, math.pi, -math.pi, math.pi, step)
    assert len(az) == round(2 * math.pi / step)
    assert tls.p.column_rate == pytest.approx(2 * math.pi / 0.0006 / 100.0)
    assert tls.p.mirror_rate == pytest.approx(tls.p.column_rate / 2)  # one mirror turn = two columns
    cols = tls.charged_columns(-math.pi, math.pi, step, len(az))
    assert cols == pytest.approx(len(az) / 2, rel=0.01)  # a full circle is half a turn of the head
    base = tls.duration(cols, step, 0, settle=False)
    assert base == pytest.approx(100.0, rel=0.01)
    with_extras = tls.duration(cols, step, 30_000_000, settle=True)
    assert with_extras == pytest.approx(100.0 + 8.0 + 15.0, rel=0.01)


def test_window_duration_scales_with_columns():
    tls = make_tls(make_world(None, with_targets=False))
    d1 = tls.duration(100, 0.0006, 0, False)
    d2 = tls.duration(200, 0.0006, 0, False)
    d4 = tls.duration(400, 0.0006, 0, False)
    assert d2 / d1 == pytest.approx(2.0, rel=1e-6) and d4 / d1 == pytest.approx(4.0, rel=1e-6)


def test_one_sided_window_costs_its_full_rotation_and_the_opposite_one_is_shared():
    """The mirror measures ahead of and behind the head in the same turn: a window on one side
    pays for every column, the window opposite it at the same step then costs no rotation."""
    tls = make_tls(make_world(None, with_targets=False))
    step, w = 0.0006, math.radians(60)
    n = round(w / step)
    tls.unit.setup_id = 5
    assert tls.charged_columns(0.2, 0.2 + w, step, n) == pytest.approx(n)
    assert tls.charged_columns(0.2 - math.pi, 0.2 - math.pi + w, step, n) == pytest.approx(0.0)
    # the shared rotation is used once: scanning that side again is paid for
    assert tls.charged_columns(0.2 - math.pi, 0.2 - math.pi + w, step, n) == pytest.approx(n)
    # another step is another pass of the head
    assert tls.charged_columns(1.5, 1.5 + w, step, n) == pytest.approx(n)
    assert tls.charged_columns(1.5 - math.pi, 1.5 - math.pi + w, step * 2, n // 2) == pytest.approx(n // 2)
    # a new setup starts from nothing
    tls.unit.setup_id = 6
    assert tls.charged_columns(0.2 - math.pi, 0.2 - math.pi + w, step, n) == pytest.approx(n)
    # per column, one side alone takes twice as long as the full circle
    one_side = tls.duration(n, step, 0, False) / n
    full = tls.duration(round(math.pi / step), step, 0, False) / round(2 * math.pi / step)
    assert one_side == pytest.approx(2 * full, rel=1e-6)


def test_pulse_rate_limits_the_mirror_at_the_finest_step():
    tls = make_tls(make_world(None, with_targets=False))
    assert tls.p.turn_rate(0.0006) == pytest.approx(tls.p.mirror_rate)
    fine = 0.0001
    assert tls.p.turn_rate(fine) == pytest.approx(tls.p.pts_per_s * fine / (2 * math.pi))
    assert tls.p.turn_rate(fine) < tls.p.mirror_rate


def test_elevation_is_limited_and_cap_enforced():
    az, el = grid_axes(0.0, 0.1, -math.pi / 2, math.pi / 2 + 0.5, 0.01)
    assert el[0] >= math.radians(-60) - 1e-12 and el[-1] <= math.radians(90) + 1e-12
    tls = make_tls(make_world(None, with_targets=False))
    with pytest.raises(CaptureTooLarge):
        tls.capture(-math.pi, math.pi, -1.0, 1.5, 0.0002)  # ~ 31 M rays
    assert CAP_RAYS == 25_000_000


def test_range_limits_and_incidence_dropout():
    # sensor looking at a floor-like plane at grazing angles: returns thin out beyond 70 deg
    world = make_world(None, hangar=box_mesh((400.0, 400.0, 1.0), (0.0, 0.0, -0.5)), with_targets=False)
    tls = make_tls(world, mount_z=1.6)
    res = tls.capture(0.0, 0.2, math.radians(-60), math.radians(-0.3), 0.002)
    r = np.linalg.norm(res.xyz, axis=1)
    assert r.max() <= 85.0 and r.min() >= 0.5
    # el -0.3 deg from 1.6 m is ~305 m away: dropped by max range; near rows kept
    assert len(res.xyz) > 0


def test_edge_pixels_flagged_mixed_and_midway():
    # a box in front of a far wall: pixels straddling the silhouette are flagged mixed
    box = box_mesh((1.0, 2.0, 6.0), (6.0, 0.0, 0.0))
    world = make_world(box, hangar=box_mesh((0.2, 300.0, 300.0), (20.1, 0.0, 0.0)), with_targets=False)
    tls = make_tls(world, mount_z=0.0)
    res = tls.capture(-0.4, 0.4, -0.05, 0.05, 0.001)
    assert res.mixed.sum() > 10
    r = np.linalg.norm(res.xyz, axis=1)
    assert res.mixed.sum() < 0.1 * len(r)
    near, far = (r < 6), (r > 15)
    assert near.sum() > 100 and far.sum() > 100


def test_targets_visible_from_hangar_centre_and_occlusion():
    world = make_world(None)
    unit = FakeUnit(0.0, 0.0, 0.0)
    tls = make_tls(world, unit=unit)
    obs = {i: (c, cov) for i, c, cov in tls.scan_targets()}
    assert len(obs) >= 20
    # measured centres are close to the surveyed value in the sensor frame (+- a few mm)
    tid = "T027"
    assert tid in obs
    i = world.target_ids.index(tid)
    centre = world.target_true_xyz[i] - np.array([0.0, 0.0, 1.6])
    assert np.linalg.norm(np.array(obs[tid][0]) - centre) < 0.02
    cov = np.array(obs[tid][1]).reshape(3, 3)
    assert np.all(np.linalg.eigvalsh(cov) > 0)
    # a column between the sensor and the target hides exactly that target
    p = np.array([0.0, 0.0, 1.6]) + 0.3 * (world.target_true_xyz[i] - np.array([0.0, 0.0, 1.6]))
    blocker = box_mesh((0.6, 0.6, 5.0), (p[0], p[1], 2.5))
    world2 = make_world(blocker)
    obs2 = {i2 for i2, _, _ in make_tls(world2, unit=FakeUnit()).scan_targets()}
    assert tid not in obs2 and len(obs2) >= 15


def test_targets_beyond_detection_range_not_reported():
    world = make_world(None)
    tls = make_tls(world, unit=FakeUnit(-37.0, -33.0, 0.0))
    ids = {i for i, _, _ in tls.scan_targets()}
    far = [t for t, p in zip(world.target_ids, world.target_true_xyz, strict=True)
           if np.linalg.norm(p - np.array([-37.0, -33.0, 1.6])) > 75.0]  # fmt: skip
    assert far and not (ids & set(far))


def test_hangar_mesh_sanity():
    assert isinstance(hangar_mesh(), trimesh.Trimesh)
