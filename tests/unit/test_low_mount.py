"""Rovers carry the scanner at two heights (config/platforms.yaml: sensor_mast.mounts)."""
import numpy as np

from controller.planning import nbv
from controller.planning.path import Z_LOW, Grid2D
from sim.collision import rover_parts
from sim.sensors.tls import EL_MIN, grid_axes


def _span(parts, name):
    for n, _make, T in parts:
        if n == name:
            return float(T[2, 3])
    raise KeyError(name)


def test_rover_parts_follow_the_mast_height():
    tall, low = rover_parts(1.60), rover_parts(0.65)
    assert abs(_span(tall, "scanner") - 1.60) < 1e-9 and abs(_span(low, "scanner") - 0.65) < 1e-9
    assert abs(_span(tall, "mast") - 0.955) < 1e-9  # unchanged from the single-height model
    assert 0.455 < _span(low, "mast") < 0.65


def test_low_rover_may_pass_under_what_blocks_a_tall_one():
    g = Grid2D(res=0.1)
    g.observed[:] = True
    high_part = np.array([[0.0, 0.0, 1.8]])  # e.g. a belly: above a low rover, in the way of a tall one
    low_part = np.array([[5.0, 0.0, 0.6]])  # in the way of both
    g.mark_points(np.vstack([high_part, low_part]), z_max=2.1)
    assert Z_LOW < 1.8
    k_hi, k_lo = g.ij(high_part[:, :2])[0], g.ij(low_part[:, :2])[0]
    tall_free, low_free = g.free_mask(0.3), g.free_mask(0.3, low=True)
    assert not tall_free[k_hi[0], k_hi[1]] and low_free[k_hi[0], k_hi[1]]
    assert not tall_free[k_lo[0], k_lo[1]] and not low_free[k_lo[0], k_lo[1]]
    g.block(0, 3, 0, 3)
    assert g.dynamic[:3, :3].all() and g.dynamic_low[:3, :3].all()


class _Open:
    def visible(self, origin, pts, stop_short=0.0):
        return np.ones(len(pts), bool)


def test_view_scoring_respects_the_usable_dome():
    # two surfels 3 m away, one level with the scanner, one 45 degrees below it, both facing it
    o = np.array([0.0, 0.0, 0.65])
    centres = np.array([[3.0, 0.0, 0.65], [0.46, 0.0, 0.19]])
    centres[1] = o + 3.0 * np.array([np.cos(np.radians(-45)), 0.0, np.sin(np.radians(-45))])
    normals = -(centres - o) / np.linalg.norm(centres - o, axis=1)[:, None]
    need = np.ones(2, bool)

    def score(el_floor):
        c = nbv.Candidate(xyz=o.copy(), carrier="rover", base=(0.0, 0.0, 0.0))
        nbv.evaluate_candidate(c, centres, normals, need, _Open(), 0.0025, el_floor=el_floor)
        return set(c.visible.tolist())

    assert score(None) == {0, 1}
    assert score(np.radians(-60.0)) == {0, 1}
    assert score(np.radians(-20.0)) == {0}


def test_capture_grid_starts_at_the_instrument_floor():
    _az, el = grid_axes(0.0, 0.1, np.radians(-80.0), 0.0, 0.01)
    assert abs(el[0] - EL_MIN) < 1e-9
