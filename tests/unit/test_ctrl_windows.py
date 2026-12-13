import numpy as np

from controller.stations import Station, candidate_stations, estimate_scan_windows


def _covered(wins, az, el):
    ok = np.zeros(len(az), bool)
    for a0, a1, e0, e1, _ in wins:
        ok |= (az >= a0) & (az <= a1) & (el >= e0) & (el <= e1)
    return ok


def _sensor_angles(st, pts):
    T = st.T_world_sensor
    p = (pts - T[:3, 3]) @ T[:3, :3]
    r = np.linalg.norm(p, axis=1)
    return np.arctan2(p[:, 1], p[:, 0]), np.arcsin(p[:, 2] / r), r


def test_windows_cover_and_spacing():
    rng = np.random.default_rng(0)
    pts = rng.uniform([4, -1, 0.0], [6, 1, 1.0], (3000, 3))
    st = Station(0.0, 0.0, 0.0, 4.0, 0.0)
    wins = estimate_scan_windows(st, pts, target_spacing_m=0.0025)
    az, el, r = _sensor_angles(st, pts)
    assert _covered(wins, az, el).all()
    for a0, a1, e0, e1, step in wins:
        m = (az >= a0) & (az <= a1) & (el >= e0) & (el <= e1)
        assert step >= 0.0003 - 1e-12
        assert step * r[m].max() <= 0.0025 + 1e-9 or abs(step - 0.0003) < 1e-12


def test_windows_far_point_hits_min_step():
    pts = np.array([[60.0, 0.0, 1.0], [60.0, 0.5, 1.5]])
    st = Station(0.0, 0.0, 0.0, 4.0, 0.0)
    wins = estimate_scan_windows(st, pts, target_spacing_m=0.0025)
    assert wins and all(abs(w[4] - 0.0004166) < 1e-6 or w[4] >= 0.0003 for w in wins)


def test_windows_wrap_split():
    rng = np.random.default_rng(1)
    # object behind the scanner (az near +-pi), straddling the wrap
    pts = np.column_stack([rng.uniform(-6, -4, 2000), rng.uniform(-1, 1, 2000), rng.uniform(0, 1, 2000)])
    st = Station(0.0, 0.0, 0.0, 4.0, 0.0)
    wins = estimate_scan_windows(st, pts)
    az, el, _ = _sensor_angles(st, pts)
    assert _covered(wins, az, el).all()
    assert len(wins) == 2
    assert any(abs(w[1] - np.pi) < 1e-9 for w in wins) and any(abs(w[0] + np.pi) < 1e-9 for w in wins)
    assert all(-np.pi <= w[0] <= w[1] <= np.pi for w in wins)


def test_candidate_stations_clearance():
    from common.hangar_map import HangarMap

    h = HangarMap()
    obj = np.column_stack([np.random.default_rng(2).uniform(4.5, 5.5, 500),
                           np.random.default_rng(3).uniform(4.5, 5.5, 500), np.full(500, 0.2)])
    sts = candidate_stations(np.array([4.0, 4.0, 0.0]), np.array([6.0, 6.0, 0.5]), obj, h,
                             standoffs=(2.0, 7.0))
    assert 8 <= len(sts) <= 32
    for s in sts:
        assert np.linalg.norm(obj[:, :2] - [s.x, s.y], axis=1).min() >= 0.79
        c = obj.mean(0)[:2]
        want = np.arctan2(c[1] - s.y, c[0] - s.x)
        assert abs(np.angle(np.exp(1j * (s.yaw - want)))) < 1e-9
    # a station near a wall is rejected
    sts2 = candidate_stations(np.array([37.0, 0.0, 0.0]), np.array([38.5, 2.0, 0.5]), None, h,
                              standoffs=(2.0,))
    assert sts2 and all(s.x < 40.0 - 0.79 + 1e-6 for s in sts2)
    assert len(sts2) < 8  # the ring crosses the wall so some candidates are rejected
