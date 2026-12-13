"""Several scanners under the crane hook work side by side (sim clock, fleet description)."""
import numpy as np

from contracts.messages import Capture, Hello, MoveCrane, ScanTargets
from sim.collision import crane_parts
from tests.sim_support import make_sim


def _crane(sim):
    return next(u for u in sim.unit_info if u.kind == "crane")


def test_one_head_is_the_default_and_keeps_its_shape(tmp_path):
    sim = make_sim(tmp_path, rovers=0, crane=1)
    assert len(_crane(sim).sensor_ids) == 1
    assert [n for n, _m, _t in crane_parts((0.0,))] == ["scanner", "head"]


def test_two_heads_are_two_sensors_on_one_unit(tmp_path):
    sim = make_sim(tmp_path, rovers=1, crane=1, crane_heads=2)
    c = _crane(sim)
    assert len(c.sensor_ids) == 2 and len(set(c.sensor_ids)) == 2
    y = sorted(float(np.asarray(c.sensor_mounts[s]).reshape(4, 4)[1, 3]) for s in c.sensor_ids)
    assert abs(y[0] + 0.3) < 1e-9 and abs(y[1] - 0.3) < 1e-9  # 0.6 m apart, centred on the hook
    assert len({s for u in sim.unit_info for s in u.sensor_ids}) == 3  # ids stay unique across the fleet
    names = [n for n, _m, _t in crane_parts(y)]
    assert names.count("beam") == 1 and sum(n.startswith("scanner") for n in names) == 2


def test_heads_scan_at_the_same_time(tmp_path):
    sim = make_sim(tmp_path, rovers=0, crane=1, crane_heads=2)
    sim.handle(Hello())
    c = _crane(sim)
    a, b = c.sensor_ids
    sim.handle(MoveCrane(unit_id=c.unit_id, bridge_x=0.0, trolley_y=0.0, head_z=15.0))
    t_arrive = sim.clock.now(c.unit_id)
    win = dict(az_min=0.0, az_max=0.5, el_min=0.3, el_max=0.6, step=0.002)
    pa = sim.handle(Capture(sensor_id=a, **win))
    t_a = sim.clock.now(c.unit_id)
    pb = sim.handle(Capture(sensor_id=b, **win))
    t_b = sim.clock.now(c.unit_id)
    dur = float(pa.t) - t_arrive
    assert dur > 1.0
    # the second head did not wait for the first: both finish about one capture after arrival
    assert abs(float(pb.t) - float(pa.t)) < 0.25 * dur
    assert t_b < t_arrive + 1.5 * dur and t_b >= t_a
    # the same head again does queue behind itself
    pa2 = sim.handle(Capture(sensor_id=a, **win))
    assert float(pa2.t) > float(pa.t) + 0.5 * (dur - 15.0)
    ts = sim.handle(ScanTargets(sensor_id=b))
    assert float(ts.t) >= float(pb.t)


def test_scanner_refuses_a_step_finer_than_its_datasheet(tmp_path):
    sim = make_sim(tmp_path, rovers=1, crane=0)
    sim.handle(Hello())
    sid = sim.unit_info[0].sensor_ids[0]
    finest = sim.sensors[sid].p.min_step
    assert finest > 0
    bad = sim.handle(Capture(sensor_id=sid, az_min=0.0, az_max=0.05, el_min=0.0, el_max=0.05, step=finest / 2))
    assert getattr(bad, "ok", True) is False
    ok = sim.handle(Capture(sensor_id=sid, az_min=0.0, az_max=0.05, el_min=0.0, el_max=0.05, step=finest))
    assert hasattr(ok, "packet_id")


def test_heads_split_the_azimuth_into_equal_work():
    from controller.planning.nbv import split_heads

    az = np.linspace(-np.pi, np.pi, 3600, endpoint=False)
    # two heads, one on each side: each takes the half circle on its own side
    h = split_heads(az, np.ones_like(az), [np.pi / 2, -np.pi / 2])
    assert abs((h == 0).mean() - 0.5) < 0.02
    assert (h[(az > 0.2) & (az < np.pi - 0.2)] == 0).all() and (h[(az < -0.2) & (az > -np.pi + 0.2)] == 1).all()
    # three heads in a line, work only in a quarter of the circle: a third of it each, in one piece
    q = az[(az > 0) & (az < np.pi / 2)]
    h3 = split_heads(q, np.ones_like(q), [np.pi / 2, np.nan, -np.pi / 2])
    counts = np.bincount(h3, minlength=3) / len(q)
    assert counts.min() > 0.25 and counts.max() < 0.42
    for k in range(3):
        assert np.ptp(q[h3 == k]) < 0.42 * np.pi / 2 + 0.1
    # where one direction needs a much finer step, its arc is narrower
    w = np.where(np.abs(az) < np.pi / 4, 8.0, 1.0)
    hw = split_heads(az, w, [0.0, np.pi])
    assert (hw == 0).mean() < 0.3 and (np.abs(az[hw == 0]) < np.pi / 4 + 0.05).all()
    assert abs(w[hw == 0].sum() / w.sum() - 0.5) < 0.05
    assert (split_heads(az, np.ones_like(az), [0.0]) == 0).all()


def test_close_heads_each_take_two_opposite_arcs():
    from controller.planning.nbv import split_heads_paired

    az = np.linspace(-np.pi, np.pi, 3600, endpoint=False)
    h = split_heads_paired(az, np.ones_like(az), 3)
    for k in range(3):
        mine = az[h == k]
        assert abs(len(mine) / len(az) - 1 / 3) < 0.03
        folded = np.mod(mine, np.pi)  # opposite directions land on the same value
        gaps = np.diff(np.sort(folded))
        span = np.pi - max(gaps.max(), np.sort(folded)[0] + np.pi - np.sort(folded)[-1])
        assert span < np.pi / 3 + 0.1  # one arc of a third of the half turn, used on both sides
        opp = np.mod(mine + 2 * np.pi, 2 * np.pi) - np.pi  # every direction has its opposite in the same share
        assert (np.interp(opp, az, h, period=2 * np.pi).round() == k).mean() > 0.97
    assert (split_heads_paired(az, np.ones_like(az), 1) == 0).all()
