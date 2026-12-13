"""Single-sweep capture planning: every azimuth visited once, at the step its patches need."""
import numpy as np

from controller.planning import nbv


def _patches(az_deg, el_deg, r):
    az, el, r = np.radians(az_deg), np.radians(el_deg), np.asarray(r, float)
    need = 0.0025 / r
    pad = np.arctan(0.11 / r)
    return az, el, r, need, pad


def test_runs_do_not_overlap_and_cover_patches():
    az, el, r, need, pad = _patches([-40, -38, 10, 12, 100], [0, 5, 20, 22, -10], [3, 3, 6, 6, 2])
    runs = nbv.sweep_plan(az, el, r, need, pad, 0.0003)
    assert runs
    edges = sorted((a0, a1) for a0, a1, *_ in runs)
    for (_, e1), (s2, _) in zip(edges[:-1], edges[1:]):
        assert s2 >= e1 - 1e-9
    for a, e in zip(az, el):
        assert any(a0 <= a <= a1 and e0 <= e <= e1 for a0, a1, e0, e1, _ in runs)


def test_step_follows_range_and_never_below_finest():
    az, el, r, need, pad = _patches([0, 90], [0, 0], [2.0, 20.0])
    runs = nbv.sweep_plan(az, el, r, need, pad, 0.0003)
    near = next(s for a0, a1, _, _, s in runs if a0 <= 0 <= a1)
    far = next(s for a0, a1, _, _, s in runs if a0 <= np.pi / 2 <= a1)
    assert far == 0.0003  # 2.5 mm at 20 m needs more than the instrument has: clamp to finest
    assert 0.0003 < near <= 0.0025 / 2.0  # coarser where the surface is close, never under-sampled


def test_empty_plan_and_time():
    assert nbv.sweep_plan(np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0), 0.0003) == []
    runs = [(-np.pi, np.pi, 0.0, 1.0, 0.0006)]
    assert abs(nbv.sweep_time(runs) - 100.0) < 0.5  # full turn at 0.6 mrad = 100 s (datasheet)
    half = [(0.0, np.pi / 2, 0.0, 1.0, 0.0006)]
    assert abs(nbv.sweep_time(half) - 50.0) < 0.5  # one side only: every column is its own mirror turn
    both = half + [(-np.pi, -np.pi / 2, 0.0, 1.0, 0.0006)]
    assert abs(nbv.sweep_time(both) - 50.0) < 0.5  # the opposite quarter rides on the same turns
    mixed = half + [(-np.pi, -np.pi / 2, 0.0, 1.0, 0.0012)]
    assert abs(nbv.sweep_time(mixed) - 75.0) < 0.5  # a different step is a separate pass


def test_opposite_directions_get_the_same_step():
    az, el, r, need, pad = _patches([20, 200], [0, 0], [3.0, 6.0])
    alone = nbv.sweep_plan(az[:1], el[:1], r[:1], need[:1], pad[:1], 0.0003)
    assert min(s for *_w, s in alone) > 0.0005  # the near patch on its own takes a coarse step
    runs = nbv.sweep_plan(az, el, r, need, pad, 0.0003)
    steps = {round(s, 9) for *_w, s in runs}
    assert steps == {0.0003}  # with a far patch opposite, both ride on the finer pass
