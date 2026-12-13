"""A low rover is sent under raised surface it can drive beneath; a tall one is not."""
from types import SimpleNamespace

import numpy as np

from controller import mission as M
from controller.planning.path import Grid2D


def _stub(low: bool, stations=()):
    g = Grid2D(res=0.1)
    g.observed[:] = True
    # a belly 2.1 m up, 20 m long and 4 m wide, centred on the origin
    xs, ys = np.meshgrid(np.arange(-10, 10.01, 0.15), np.arange(-2, 2.01, 0.15))
    belly = np.c_[xs.ravel(), ys.ravel(), np.full(xs.size, 2.1)]
    free = np.ones((g.nx, g.ny), bool)
    s = SimpleNamespace(
        cfg={"sweep": {}}, low={"r": low}, sensor_of={"r": "tls"},
        mount={"tls": np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0.65 if low else 1.6], [0, 0, 0, 1.0]])},
        surfels=SimpleNamespace(occupancy_points=lambda: belly, voxel=0.15),
        grid=g, stations=list(stations), queue={}, explore_skip=[], est={"r": np.array([-20.0, 0.0, 0.0])},
        kind={"r": "rover"},
    )
    s._reachable_free = lambda unit: free
    return s


def _station(x, y):
    T = np.eye(4)
    T[:3, 3] = [x, y, 0.65]
    return SimpleNamespace(unit="r", T_world_sensor=T)


def test_low_rover_goes_under_and_tall_rover_does_not():
    cls = M.Mission
    c = cls.under_candidate(_stub(low=True), "r")
    assert c is not None and c.explore
    assert -10.3 <= c.xyz[0] <= -9.0 and abs(c.xyz[1]) <= 2.3  # nearest covered floor to the rover
    assert cls.under_candidate(_stub(low=False), "r") is None


def test_walk_ends_when_every_covered_cell_is_near_a_station():
    cls = M.Mission
    some = [_station(x, 0.0) for x in (-8, -4)]
    c = cls.under_candidate(_stub(True, some), "r")
    assert c is not None and c.xyz[0] > -1.0  # the part beyond 3.5 m of those stations
    full = [_station(x, 0.0) for x in np.arange(-9, 9.1, 3.0)]
    assert cls.under_candidate(_stub(True, full), "r") is None
