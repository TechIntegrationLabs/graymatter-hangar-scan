import numpy as np

from common import se3
from contracts.messages import TargetObservation, TargetScan
from controller.localization.station import load_survey, localize_station, sensor_to_world


def _scan(T_true, survey, rng, sigma=0.0004, max_range=75.0):
    obs = []
    Ti = se3.inv(T_true)
    for tid, (q, _) in survey.items():
        p = se3.apply(Ti, q + rng.normal(0, 0.0005, 3))
        r = np.linalg.norm(p)
        if r > max_range:
            continue
        s = sigma * max(1.0, r / 10.0)
        c = (p + rng.normal(0, s, 3)).tolist()
        obs.append(TargetObservation(tid, c, (np.eye(3) * s**2).ravel().tolist()))
    return TargetScan("tls0", 1.0, obs)


def test_station_pose_accuracy():
    rng = np.random.default_rng(3)
    survey, _ = load_survey()
    et, er = [], []
    for _ in range(10):
        T = se3.from_xyz_rpy(*rng.uniform([-25, -20, 1.5], [25, 20, 1.7]), *rng.normal(0, 0.001, 2),
                             rng.uniform(-np.pi, np.pi))
        st = localize_station(_scan(T, survey, rng), survey)
        assert st.ok and len(st.used) >= 10 and st.rms < 0.01
        et.append(np.linalg.norm(st.T_world_sensor[:3, 3] - T[:3, 3]))
        er.append(se3.angle_between(st.T_world_sensor, T))
    assert np.percentile(et, 90) < 0.0005
    assert np.percentile(er, 90) < 20e-6


def test_failed_resection_is_unusable():
    survey, _ = load_survey()
    st = localize_station(TargetScan("tls0", 0.0, []), survey)
    assert not st.ok
    rng = np.random.default_rng(0)
    T = se3.from_planar(0, 0, 0, 1.6)
    scan = _scan(T, survey, rng)
    scan.observations = scan.observations[:2]
    assert not localize_station(scan, survey).ok


def test_sensor_to_world_float32():
    T = se3.from_planar(1.0, 2.0, 0.3, 1.6)
    p = np.array([[1.0, 0.0, 0.0], [0.0, 2.0, 1.0]], np.float32)
    w = sensor_to_world(T, p)
    assert w.dtype == np.float32
    assert np.allclose(w, se3.apply(T, p), atol=1e-6)
