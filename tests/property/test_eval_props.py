import numpy as np
import trimesh
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from eval.metrics import ObjectModel, accuracy_stats, coverage_at, evaluate_points, nearest_to_gt
from eval.sample import sample_surface

PLATE = trimesh.Trimesh(
    vertices=[[0, 0, 0], [0.2, 0, 0], [0.2, 0.2, 0], [0, 0.2, 0]], faces=[[0, 1, 2], [0, 2, 3]], process=False
)
MODEL = ObjectModel(PLATE)
GT = sample_surface(PLATE, 3000, seed=1)
CFG = settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def plate_cloud(rng_seed, n, noise_mm):
    s = sample_surface(PLATE, n, seed=rng_seed).points
    rng = np.random.default_rng(rng_seed)
    s = s + rng.normal(0, noise_mm * 1e-3, s.shape)
    return s.astype(np.float32)


def cov(pts):
    return coverage_at(nearest_to_gt(GT.points, pts).d_gt, 3e-3)


@CFG
@given(seed=st.integers(0, 1000), n=st.integers(50, 600), noise=st.floats(0, 5))
def test_coverage_monotone_in_threshold(seed, n, noise):
    d = nearest_to_gt(GT.points, plate_cloud(seed, n, noise)).d_gt
    cs = [coverage_at(d, t * 1e-3) for t in (1, 2, 3, 5, 10, 100)]
    assert all(a <= b + 1e-12 for a, b in zip(cs, cs[1:], strict=False))


@CFG
@given(seed=st.integers(0, 1000), n=st.integers(50, 600), k=st.integers(1, 4))
def test_invariant_to_order_and_duplication(seed, n, k):
    pts = plate_cloud(seed, n, 1.0)
    base = nearest_to_gt(GT.points, pts).d_gt
    perm = np.random.default_rng(seed).permutation(len(pts))
    assert np.array_equal(base, nearest_to_gt(GT.points, pts[perm]).d_gt)
    assert np.array_equal(base, nearest_to_gt(GT.points, np.tile(pts, (k, 1))).d_gt)


def test_rigid_shift_4mm_vs_1mm():
    dense = GT.points.astype(np.float64)  # a perfect sampling: the GT samples themselves
    for shift_mm, expect in ((4.0, 0.0), (1.0, 1.0)):
        pts = (dense + np.array([0, 0, shift_mm * 1e-3])).astype(np.float32)
        c = coverage_at(nearest_to_gt(GT.points, pts).d_gt, 3e-3)
        assert abs(c - expect) < 0.01, (shift_mm, c)


@CFG
@given(seed=st.integers(0, 1000), n_far=st.integers(1, 200), dist=st.floats(0.11, 5.0))
def test_far_points_change_nothing(seed, n_far, dist):
    pts = plate_cloud(seed, 400, 2.0)
    rng = np.random.default_rng(seed)
    far = np.column_stack(
        [rng.uniform(0, 0.2, n_far), rng.uniform(0, 0.2, n_far), np.full(n_far, dist)]
    ).astype(np.float32)
    a, _ = evaluate_points(MODEL, GT, pts, seed=1, observable_subset=10, with_regions=False)
    b, _ = evaluate_points(
        MODEL, GT, np.concatenate([pts, far]), seed=1, observable_subset=10, with_regions=False
    )
    assert a["coverage"] == b["coverage"]
    for k in ("rms_3_100mm_mm", "rms_0_100mm_mm", "median_mm", "p95_mm", "p99_mm"):
        assert a["accuracy"][k] == b["accuracy"][k]
    assert b["accuracy"]["points_gt_100mm_total"] == a["accuracy"]["points_gt_100mm_total"] + n_far


def test_accuracy_stats_bands():
    d = np.array([0.001, 0.002, 0.010, 0.020, 0.2], dtype=np.float32)
    a = accuracy_stats(d, 7, 2, False)
    assert a["points_3_100mm"] == 2 and a["points_gt_100mm_in_aabb"] == 1
    assert abs(a["rms_3_100mm_mm"] - np.sqrt((10**2 + 20**2) / 2)) < 1e-3
