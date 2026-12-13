import numpy as np
import pytest

from common.hangar_map import HangarMap
from controller.planning import nbv
from controller.planning.path import Grid2D, path_length
from controller.planning.surfels import SurfelModel


@pytest.fixture(scope="module")
def hangar():
    return HangarMap()


def box_points(c, size, n=40000, seed=0):
    rng = np.random.default_rng(seed)
    p = rng.uniform(-0.5, 0.5, (n, 3))
    ax = rng.integers(0, 3, n)
    p[np.arange(n), ax] = np.sign(p[np.arange(n), ax]) * 0.5
    return c + p * size


def test_surfel_normals_and_coverage_estimate():
    m = SurfelModel(voxel=0.15)
    pts = box_points(np.array([0, 0, 1.0]), np.array([2.0, 2.0, 2.0]))
    m.add_points(pts, sensor_origin=np.array([10.0, 0, 1.0]))
    c, nrm, area, frac, valid = m.arrays()
    side = valid & (c[:, 0] > 0.95) & (np.abs(c[:, 1]) < 0.8) & (np.abs(c[:, 2] - 1.0) < 0.8)
    assert side.sum() > 50
    assert np.mean(nrm[side, 0] > 0.9) > 0.9  # +X face normals point to the sensor
    est = m.estimated_coverage()
    assert est["estimated_fraction"] == 0.0  # no sigma given -> nothing counted well-sampled
    m.add_points(pts, np.array([10.0, 0, 1.0]), sigma=np.full(len(pts), 1e-3))
    assert m.estimated_coverage()["estimated_fraction"] > 0.0


def test_nbv_prefers_views_of_unseen_faces(hangar):
    m = SurfelModel(voxel=0.15)
    centre = np.array([0.0, 0.0, 1.0])
    pts = box_points(centre, np.array([3.0, 3.0, 2.0]))
    rel = (pts - centre) / np.array([3.0, 3.0, 2.0])
    face = np.argmax(np.abs(rel), axis=1)
    for ax in range(3):
        for sgn in (-1, 1):
            sel = (face == ax) & (np.sign(rel[:, ax]) == sgn)
            origin = centre.copy()
            origin[ax] += sgn * 10.0
            m.add_points(pts[sel], sensor_origin=origin)
    c, nrm, area, frac, valid = m.arrays()
    # pretend the +X face is already well sampled
    need = valid.copy()
    done = c[:, 0] > 1.3
    frac2 = frac.copy()
    frac2[done] = 1.0
    occ = nbv.OcclusionScene(hangar.mesh.vertices, hangar.mesh.faces, m.occupancy_points(), m.voxel)
    cands = []
    for ang in np.linspace(0, 2 * np.pi, 8, endpoint=False):
        xyz = centre + np.array([5 * np.cos(ang), 5 * np.sin(ang), 0.6])
        cands.append(nbv.evaluate_candidate(nbv.Candidate(xyz=xyz, carrier="rover"), c, nrm, need, occ, 0.0025))
    assert all(len(cd.visible) > 0 for cd in cands)
    batch = nbv.select_batch(cands, area, 1.0 - frac2, np.array([20.0, 0]), 1.5, max_batch=3)
    assert len(batch) == 3
    # the first pick must not be the +X view (that face is done)
    assert batch[0].xyz[0] < 4.0
    # picks look at different faces
    dirs = [np.round(np.arctan2(b.xyz[1], b.xyz[0]), 2) for b in batch]
    assert len(set(dirs)) == 3
    for b in batch:
        az0, az1, el0, el1, step = b.window
        assert az1 > az0 and el1 > el0 and nbv.FINEST_STEP <= step <= 0.005 and b.capture_s > 0


def test_route_order_is_short():
    rng = np.random.default_rng(3)
    cands = [nbv.Candidate(xyz=np.array([x, y, 1.6]), carrier="rover") for x, y in rng.uniform(-20, 20, (10, 2))]
    r = nbv.order_route(cands, np.array([0.0, 0.0]))
    pts = np.array([[0, 0]] + [c.xyz[:2] for c in r])
    assert sorted(id(c) for c in r) == sorted(id(c) for c in cands)
    assert path_length(pts) < 160


def test_astar_avoids_obstacle(hangar):
    g = Grid2D(res=0.1)
    g.mark_static_from_hangar(hangar)
    # a 4 x 4 m object in the middle
    xs = np.linspace(-2, 2, 81)
    obj = np.array([[x, y, 1.0] for x in xs for y in xs])
    g.mark_points(obj)
    g.mark_observed(np.stack(np.meshgrid(np.linspace(-39, 39, 300), np.linspace(-35, 35, 300)), -1).reshape(-1, 2))
    free = g.free_mask(0.8)
    wp = g.astar([-10, 0], [10, 0], free, g.clearance())
    assert wp is not None and len(wp) >= 3
    # densify and check clearance from the object
    dense = np.vstack([a + np.linspace(0, 1, 50)[:, None] * (b - a) for a, b in zip(wp[:-1], wp[1:])])
    d = np.linalg.norm(np.maximum(np.abs(dense) - 2.0, 0.0), axis=1)  # distance to the 4x4 box
    assert np.all(d > 0.7)
    assert not free[g.ij(np.array([[0.0, 0.0]]))[0][0], g.ij(np.array([[0.0, 0.0]]))[0][1]]
    del d


def test_unobserved_space_is_not_free(hangar):
    g = Grid2D(res=0.2)
    g.mark_static_from_hangar(hangar)
    assert not g.free_mask(0.5, require_observed=True).any()


def _plane(n, x0, x1, seed):
    rng = np.random.default_rng(seed)
    return np.column_stack([rng.uniform(x0, x1, n), rng.uniform(0.0, 0.6, n), np.full(n, 1.0)])


def test_coverage_is_measured_per_cell_not_counted():
    """Scanning one half of a patch three times must not look like finishing the patch, and a
    patch that is densely sampled everywhere must come out (nearly) complete."""
    origin = np.array([0.3, 0.3, 5.0])
    half = SurfelModel(voxel=0.15)
    half.add_points(_plane(4000, 0.0, 0.6, 1), origin)  # sparse look at the whole plane
    for seed in (2, 3, 4):
        pts = _plane(200_000, 0.0, 0.3, seed)  # dense, but only the left half, three times over
        half.add_points(pts, origin, sigma=np.full(len(pts), 5e-4))
    f = half.estimated_coverage()["estimated_fraction"]
    assert 0.35 < f < 0.6

    full = SurfelModel(voxel=0.15)
    full.add_points(_plane(4000, 0.0, 0.6, 1), origin)
    pts = _plane(600_000, 0.0, 0.6, 5)
    full.add_points(pts, origin, sigma=np.full(len(pts), 5e-4))
    est = full.estimated_coverage()
    assert est["estimated_fraction"] > 0.97
    assert abs(est["estimated_area_m2"] - 0.36) < 0.03  # area comes from the patch outline


def test_surfels_given_up_after_repeated_tries():
    m = SurfelModel(voxel=0.15)
    m.add_points(_plane(4000, 0.0, 0.6, 1), np.array([0.3, 0.3, 5.0]))
    ids = np.arange(m.n)
    assert m.worth_trying(3).all()
    for _ in range(3):
        m.mark_tried(ids[:5])
    w = m.worth_trying(3)
    assert not w[:5].any() and w[5:].all()
