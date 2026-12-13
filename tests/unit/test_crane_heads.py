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
    assert abs(y[0] + 1.5) < 1e-9 and abs(y[1] - 1.5) < 1e-9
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
