import numpy as np

from controller.fusion.export import DEFAULTS, StructureClusters


class _Wall:
    """A hangar that is one wall at x = 0 and a floor at z = 0."""

    def distance(self, pts):
        pts = np.asarray(pts, float)
        return np.minimum(np.abs(pts[:, 0]), np.abs(pts[:, 2]))


def _run(*groups):
    sc = StructureClusters(dict(DEFAULTS))
    for g in groups:
        sc.add(g)
    return sc, sc.building_cells(_Wall())


def test_cluster_along_the_wall_is_dropped_and_the_object_is_kept():
    rng = np.random.default_rng(0)
    rail = np.column_stack([rng.uniform(0.01, 0.12, 4000), rng.uniform(0, 6, 4000), rng.uniform(2, 3, 4000)])
    obj = rng.uniform([5, 1, 0], [8, 4, 2], (40000, 3))
    sc, bad = _run(rail, obj)
    assert not sc.keep(rail, bad).any()
    assert sc.keep(obj, bad).all()


def test_object_standing_against_the_wall_is_kept():
    rng = np.random.default_rng(1)
    obj = rng.uniform([0.05, 0, 0], [2.0, 3, 2.5], (60000, 3))  # touches the wall, has real depth
    sc, bad = _run(obj)
    assert sc.keep(obj, bad).all()


def test_small_part_on_the_floor_by_the_wall_is_kept():
    rng = np.random.default_rng(2)
    part = rng.uniform([0.05, 0, 0], [0.25, 0.3, 0.3], (5000, 3))  # entirely inside the reach of the wall
    sc, bad = _run(part)
    assert sc.keep(part, bad).all()
