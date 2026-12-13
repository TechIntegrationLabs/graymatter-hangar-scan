import numpy as np
import yaml

from common import se3
from controller.localization.resection import predicted_point_sigma, resect


def _survey():
    d = yaml.safe_load(open("config/survey_targets.yaml"))
    return {t["id"]: (np.array(t["xyz"]), d["survey_sigma_m"]) for t in d["targets"]}


def _observe(T_true, survey, rng, sigma_meas=0.0004, survey_sigma=0.0005, max_range=75.0, n=None):
    ids, P, C = [], [], []
    Ti = se3.inv(T_true)
    for tid, (q, _) in survey.items():
        q_true = q + rng.normal(0, survey_sigma, 3)  # physical sphere differs from survey
        p = se3.apply(Ti, q_true)
        r = np.linalg.norm(p)
        if r > max_range:
            continue
        s = sigma_meas * max(1.0, r / 10.0)
        ids.append(tid)
        P.append(p + rng.normal(0, s, 3))
        C.append(np.eye(3) * s**2)
    if n:
        ids, P, C = ids[:n], P[:n], C[:n]
    return ids, np.array(P), np.array(C)


def test_resection_recovers_pose_submillimetre():
    rng = np.random.default_rng(0)
    survey = _survey()
    errs_t, errs_r = [], []
    for _ in range(20):
        T_true = se3.from_xyz_rpy(*rng.uniform([-30, -25, 1.5], [30, 25, 1.7]),
                                  *rng.normal(0, 0.002, 2), rng.uniform(-np.pi, np.pi))
        ids, P, C = _observe(T_true, survey, rng)
        res = resect(ids, P, C, survey)
        assert res.ok, res.message
        errs_t.append(np.linalg.norm(res.T[:3, 3] - T_true[:3, 3]))
        errs_r.append(se3.angle_between(res.T, T_true))
    # world error of a point 7 m away must stay well inside the 3 mm budget
    assert np.percentile(errs_t, 95) < 0.0006
    assert np.percentile(np.array(errs_r) * 7.0, 95) < 0.0005


def test_resection_rejects_outlier_target():
    rng = np.random.default_rng(1)
    survey = _survey()
    T_true = se3.from_xyz_rpy(5, -3, 1.6, 0, 0, 0.7)
    ids, P, C = _observe(T_true, survey, rng)
    P[0] += np.array([0.05, 0, 0])  # 5 cm blunder (wrong sphere)
    res = resect(ids, P, C, survey)
    assert res.ok and ids[0] in res.rejected
    assert np.linalg.norm(res.T[:3, 3] - T_true[:3, 3]) < 0.001


def test_resection_refuses_collinear_targets():
    survey = {f"c{i}": (np.array([i * 2.0, 10.0, 3.0]), 0.0005) for i in range(6)}
    T_true = se3.from_planar(0, 0, 0.1, 1.6)
    ids = list(survey)
    P = np.array([se3.apply(se3.inv(T_true), survey[i][0]) for i in ids])
    res = resect(ids, P, np.array([np.eye(3) * 1e-7] * 6), survey)
    assert not res.ok


def test_covariance_is_consistent():
    rng = np.random.default_rng(2)
    survey = _survey()
    T_true = se3.from_xyz_rpy(-10, 8, 1.6, 0, 0, -1.2)
    ids, P, C = _observe(T_true, survey, rng)
    res = resect(ids, P, C, survey)
    assert 0 < res.sigma_pos_m < 0.002 and 0 < res.sigma_rot_rad < 1e-4
    assert predicted_point_sigma(res, 7.0) < 0.002


def test_range_constant_is_recovered_and_improves_the_pose():
    """A common range bias on every target is observable when the targets surround the
    instrument; estimating it must recover it and must not cost pose accuracy."""
    rng = np.random.default_rng(5)
    survey = _survey()
    b_err, t_plain, t_cal = [], [], []
    for k in range(12):
        T_true = se3.from_xyz_rpy(*rng.uniform([-25, -20, 1.5], [25, 20, 1.7]), 0, 0, rng.uniform(-np.pi, np.pi))
        ids, P, C = _observe(T_true, survey, rng)
        b_true = (-1) ** k * 0.002
        P = P * (1.0 + b_true / np.linalg.norm(P, axis=1, keepdims=True))  # every range reads b too long
        plain = resect(ids, P, C, survey)
        cal = resect(ids, P, C, survey, range_offset_prior_m=0.0012)
        assert cal.ok and np.isfinite(cal.sigma_range_offset_m)
        b_err.append(cal.range_offset_m - b_true)
        t_plain.append(np.linalg.norm(plain.T[:3, 3] - T_true[:3, 3]))
        t_cal.append(np.linalg.norm(cal.T[:3, 3] - T_true[:3, 3]))
    assert np.sqrt(np.mean(np.square(b_err))) < 0.0005  # 2 mm bias known to better than 0.5 mm
    assert np.median(t_cal) <= np.median(t_plain) + 1e-4
    assert plain.range_offset_m == 0.0  # not estimated unless asked for
