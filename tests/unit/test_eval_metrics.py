import json

import numpy as np
import pytest
import trimesh

from common.ply_io import write_ply
from eval import regions
from eval.cli import main as eval_main
from eval.metrics import ObjectModel, evaluate, nearest_to_gt
from eval.sample import default_sample_count, sample_surface


def box_mesh(size=(1.0, 0.6, 0.4), z0=0.0):
    m = trimesh.creation.box(size)
    m.apply_translation([0, 0, size[2] / 2 + z0])
    return m


def test_sample_count_rule():
    assert default_sample_count(2) == 1_000_000
    assert default_sample_count(2128.5) == 5_000_000
    assert default_sample_count(10) == 2_500_000
    assert default_sample_count(5) == 1_250_000
    assert default_sample_count(1e6) == 5_000_000


def test_samples_area_weighted_not_centroids():
    m = trimesh.Trimesh(
        vertices=[[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 1], [1, 0, 1], [0, 1, 1]],
        faces=[[0, 1, 2], [3, 4, 5]],
        process=False,
    )  # areas 50 and 0.5
    s = sample_surface(m, 100_000, seed=3)
    frac_big = np.mean(s.face_ids == 0)
    assert abs(frac_big - 50 / 50.5) < 0.005
    cen = m.triangles_center[0]
    big = s.points[s.face_ids == 0]
    assert len(np.unique(np.round(big, 6), axis=0)) > 1000 and not np.allclose(big, cen)
    # all samples lie in their triangle's plane and inside the triangle bbox
    assert np.all(big[:, 2] == 0) and np.all(big[:, 0] + big[:, 1] <= 10 + 1e-9)
    s2 = sample_surface(m, 1000, seed=3)
    assert np.array_equal(sample_surface(m, 1000, seed=3).points, s2.points)  # fixed seed


def test_distance_matches_trimesh_proximity():
    rng = np.random.default_rng(0)
    m = trimesh.creation.icosphere(subdivisions=3, radius=1.0)
    model = ObjectModel(m)
    q = rng.uniform(-1.6, 1.6, (500, 3))
    d_o3d = model.distance(q)
    _, d_tm, _ = trimesh.proximity.closest_point(m, q)
    assert np.max(np.abs(d_o3d - d_tm)) < 2e-5


def test_perfect_cloud_full_coverage_and_error_zero(tmp_path):
    m = box_mesh((0.1, 0.08, 0.05))
    stl = tmp_path / "b.stl"
    m.export(stl)
    s = sample_surface(m, 150_000, seed=11)
    write_ply(tmp_path / "o.ply", s.points.astype(np.float32), 2)
    r = evaluate(stl, tmp_path / "o.ply", tmp_path / "ev", n_samples=50_000)
    assert r["coverage"]["3mm"] > 0.999
    assert r["accuracy"]["rms_0_100mm_mm"] < 0.01
    assert r["accuracy"]["points_gt_100mm_total"] == 0
    assert (tmp_path / "ev" / "metrics.json").exists() and (tmp_path / "ev" / "regions.csv").exists()
    # floor-facing side is unobservable: 1 of 6 box faces (area-weighted)
    assert 0.7 < r["observable"]["observable_fraction"] < 0.95


def test_far_and_band_points_counted(tmp_path):
    m = box_mesh()
    model = ObjectModel(m)
    s = sample_surface(m, 20_000, seed=1)
    near = s.points.astype(np.float32)
    far = np.array([[5, 5, 5], [0, 0, 3.0]], dtype=np.float32)  # >100 mm from surface
    band = s.points[:100] + np.array(
        [0, 0, 0.02]
    )  # 20 mm off (top face only is exactly 20 mm; others differ)
    from eval.metrics import evaluate_points

    mt, _ = evaluate_points(model, s, np.concatenate([near, far, band.astype(np.float32)]), seed=1)
    assert mt["accuracy"]["points_gt_100mm_total"] >= 2
    assert (
        mt["accuracy"]["points_evaluated_for_error"] + mt["accuracy"]["points_outside_aabb_margin"]
        == mt["accuracy"]["points_total"]
    )


def test_tiled_matches_single():
    rng = np.random.default_rng(2)
    m = box_mesh((3.0, 2.0, 1.0))
    s = sample_surface(m, 30_000, seed=5)
    out = (sample_surface(m, 60_000, seed=6).points + rng.normal(0, 0.002, (60_000, 3))).astype(np.float32)
    a = nearest_to_gt(s.points, out, tile_threshold=10**9)
    b = nearest_to_gt(s.points, out, tile_threshold=10, cell=0.5)
    assert a.mode == "single" and b.mode == "tiled" and b.tiles > 4
    assert np.allclose(a.d_gt, b.d_gt, atol=1e-9)


def test_regions_generic_and_787_partition():
    pts = np.random.default_rng(0).uniform([-1, -1, 0], [1, 1, 12], (5000, 3))
    nrm = np.random.default_rng(1).normal(size=(5000, 3)).astype(np.float32)
    lab, names, kind = regions.classify(pts, nrm, pts.min(0), pts.max(0))
    assert lab.min() >= 0 and lab.max() < len(names) and "height band" in kind
    lo, hi = np.array([-34.15, -30.06, 0.0]), np.array([34.15, 30.06, 17.02])
    assert regions.is_787_like(lo, hi) and not regions.is_787_like(lo, hi * 0.5)
    p = np.random.default_rng(3).uniform(lo, hi, (20000, 3))
    p[:50] = [[33.0, 0.0, 16.5]] * 50  # a tail-end fin sample sets the tail direction
    lab, names, kind = regions.classify(p, nrm[:1].repeat(20000, 0), lo, hi)
    assert "approximate regions" in kind and len(set(lab.tolist())) >= 5


def test_cli_writes_summary_and_error_json(tmp_path, capsys):
    m = box_mesh()
    stl = tmp_path / "b.stl"
    m.export(stl)
    write_ply(tmp_path / "o.ply", sample_surface(m, 20_000, 1).points.astype(np.float32))
    assert (
        eval_main(
            [
                "--object",
                str(stl),
                "--ply",
                str(tmp_path / "o.ply"),
                "--out",
                str(tmp_path / "e"),
                "--samples",
                "20000",
            ]
        )
        == 0
    )
    assert len(capsys.readouterr().out.strip().splitlines()) == 5
    assert (
        eval_main(["--object", str(stl), "--ply", str(tmp_path / "nope.ply"), "--out", str(tmp_path / "e2")])
        == 2
    )
    assert "error" in json.loads((tmp_path / "e2" / "metrics.json").read_text())


@pytest.mark.slow
def test_787_performance(tmp_path):
    import time
    from pathlib import Path

    stl = Path("C:/Users/Disruptors/Repos/graymatter-hangar-scan/private/challenge-files/b787_10.stl")
    if not stl.exists():
        pytest.skip("787 not available")
    from eval.sample import load_mesh

    mesh = load_mesh(stl)
    s7 = sample_surface(mesh, 7_000_000, seed=9)
    noise = np.random.default_rng(0).normal(0, 0.001, s7.points.shape)
    write_ply(tmp_path / "o.ply", (s7.points + noise).astype(np.float32), 1)
    t = time.time()
    r = evaluate(stl, tmp_path / "o.ply", tmp_path / "ev", n_samples=2_000_000)
    dt = time.time() - t
    print(f"787: 7e6 pts vs 2e6 samples in {dt:.1f}s", r["timing_s"], r["coverage"])
    assert dt < 300
    assert 0.05 < r["coverage"]["3mm"] < 0.15  # 7e6 pts x 28 mm^2 over 2128 m^2 ~ 9%
