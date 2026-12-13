import json
import math
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from common.transport import Client
from contracts import signing
from contracts.codec import decode, encode
from contracts.messages import (
    Ack,
    Capture,
    Finish,
    FleetInfo,
    Hello,
    MoveBase,
    MoveCrane,
    PointBatch,
    ScanTargets,
    TargetScan,
)
from tests.sim_support import B787, box_mesh, make_sim, write_binary_stl

ROOT = Path(__file__).resolve().parents[2]
WIN = (-0.3, 0.3, -0.2, 0.3, 0.001)


def _session(sim):
    out = [sim.handle(Hello())]
    out.append(sim.handle(MoveBase("rover_0", np.array([[-30.0, -25.0, 0.4]]))))
    out.append(sim.handle(ScanTargets("tls_0")))
    out.append(sim.handle(Capture("tls_0", *WIN)))
    out.append(sim.handle(Capture("tls_0", 0.5, 1.0, -0.1, 0.2, 0.002)))
    return out


def test_determinism_same_seed_same_packets(tmp_path):
    obj = box_mesh((3.0, 3.0, 2.0), (-20.0, -15.0, 1.0))
    a = _session(make_sim(tmp_path / "a", obj, seed=7))
    b = _session(make_sim(tmp_path / "b", obj, seed=7))
    c = _session(make_sim(tmp_path / "c", obj, seed=8))
    pa = [m for m in a if isinstance(m, PointBatch)]
    pb = [m for m in b if isinstance(m, PointBatch)]
    pc = [m for m in c if isinstance(m, PointBatch)]
    assert len(pa) == 2 and all(len(p.xyz) > 100 for p in pa)
    for x, y in zip(pa, pb, strict=True):
        assert x.prev_hash == y.prev_hash and np.array_equal(x.xyz, y.xyz) and x.t == y.t
    assert pa[1].prev_hash != signing.GENESIS  # chained
    assert not np.array_equal(pa[0].xyz, pc[0].xyz)
    ta = [m for m in a if isinstance(m, TargetScan)][0]
    tb = [m for m in b if isinstance(m, TargetScan)][0]
    assert [o.centre for o in ta.observations] == [o.centre for o in tb.observations]


def test_packet_chain_and_hmac_verify_from_logs(tmp_path):
    sim = make_sim(tmp_path, box_mesh((3.0, 3.0, 2.0), (-20.0, -15.0, 1.0)), seed=3)
    batches = [m for m in _session(sim) if isinstance(m, PointBatch)]
    sim.handle(Finish())
    key = (tmp_path / "hmac.key").read_bytes()
    assert len(key) == 32
    z = np.load(tmp_path / "packets_0000.npz")
    prev = signing.GENESIS
    off = z["offsets"]
    assert len(z["packet_id"]) == len(batches)
    for i in range(len(batches)):
        xyz = z["xyz"][off[i]:off[i + 1]]
        assert np.array_equal(xyz, batches[i].xyz)
        digest = signing.payload_digest(int(z["packet_id"][i]), str(z["sensor_id"][i]), float(z["t"][i]), xyz)
        assert str(z["prev_hash"][i]) == prev
        assert signing.verify(key, prev, digest, str(z["hmac"][i]))
        prev = signing.link_hash(prev, digest)
    rep = json.loads((tmp_path / "sim_report.json").read_text())
    assert rep["captures"] == 2 and rep["collisions"] == 0 and rep["mission_time_s"] > 0
    tl = [json.loads(line) for line in open(tmp_path / "timeline.jsonl", encoding="utf-8")]
    assert {"init", "move_start", "move_end", "pose", "capture", "targets"} <= {e["ev"] for e in tl}
    gt = [json.loads(line) for line in open(tmp_path / "gt_poses.jsonl", encoding="utf-8")]
    assert len(gt) == 3 and len(gt[0]["T_world_sensor"]) == 16
    ticks = sorted(e["t"] for e in tl if e["ev"] == "pose" and e["unit"] == "rover_0")
    assert all(abs(t / 0.5 - round(t / 0.5)) < 1e-9 for t in ticks)


def test_hello_fleet_info(tmp_path):
    sim = make_sim(tmp_path, None, rovers=2, crane=1)
    fi = sim.handle(Hello())
    assert isinstance(fi, FleetInfo) and len(fi.hangar_sha256) == 64
    assert [u.unit_id for u in fi.units] == ["rover_0", "rover_1", "crane_0"]
    m = np.array(fi.units[0].sensor_mounts["tls_0"]).reshape(4, 4)
    assert m[2, 3] == pytest.approx(1.6)
    assert fi.units[0].start_estimate == pytest.approx([-36.0, -30.0, 0.0])
    assert fi.units[1].start_estimate == pytest.approx([36.0, -30.0, math.pi])


def test_units_have_independent_clocks(tmp_path):
    sim = make_sim(tmp_path, None, rovers=2)
    a = sim.handle(MoveBase("rover_0", np.array([[-20.0, -30.0, 0.0]])))
    b = sim.handle(MoveBase("rover_1", np.array([[20.0, -30.0, math.pi]])))
    assert b.t == pytest.approx(a.t, rel=0.01)  # both start at 0 and move 16 m: not summed
    assert b.mission_time == pytest.approx(max(a.t, b.t))


def test_bad_requests_get_error_acks(tmp_path):
    sim = make_sim(tmp_path, None)
    assert not sim.handle(MoveBase("nope", np.zeros((1, 3)))).ok
    assert not sim.handle(MoveBase("rover_0", np.array([[np.nan, 0.0, 0.0]]))).ok
    assert not sim.handle(Capture("tls_9", *WIN)).ok
    big = sim.handle(Capture("tls_0", -math.pi, math.pi, -1.0, 1.5, 0.0003))  # finest datasheet step
    assert isinstance(big, Ack) and not big.ok and "cap" in big.message
    assert not sim.handle(MoveCrane("rover_0", 0.0, 0.0, 10.0)).ok


def test_settle_charged_once_per_setup(tmp_path):
    sim = make_sim(tmp_path, None)
    p1 = sim.handle(Capture("tls_0", 0.0, 0.06, -0.02, 0.02, 0.0006))
    p2 = sim.handle(Capture("tls_0", 0.0, 0.06, -0.02, 0.02, 0.0006))
    p3 = sim.handle(Capture("tls_0", 0.0, 0.12, -0.02, 0.02, 0.0006))
    d2, d3 = p2.t - p1.t, p3.t - p2.t
    assert p1.t - d2 == pytest.approx(8.0, abs=0.2)  # first scan of the setup pays the settle time
    assert d3 / d2 == pytest.approx(2.0, rel=0.1)


def test_crane_moves_and_scans(tmp_path):
    sim = make_sim(tmp_path, box_mesh((6.0, 6.0, 4.0), (0.0, 0.0, 2.0)), rovers=0, crane=1)
    ack = sim.handle(MoveCrane("crane_0", -5.0, 8.0, 15.0))
    assert ack.ok and ack.t > 10 and len(ack.crane) == 1
    assert (ack.crane[0].bridge_x, ack.crane[0].trolley_y, ack.crane[0].head_z) == (-5.0, 8.0, 15.0)
    assert not sim.handle(MoveCrane("crane_0", 0.0, 0.0, 2.0)).ok  # below head_min_z
    pb = sim.handle(Capture("tls_0", -math.pi, math.pi, 0.0, math.pi / 2, 0.01))
    assert isinstance(pb, PointBatch) and len(pb.xyz) > 1000
    # inverted scanner: +z of its frame points down to the floor, so nadir returns are at +z
    assert np.median(pb.xyz[:, 2]) > 0 and np.max(pb.xyz[:, 2]) > 14.0


def test_crane_collision_with_object(tmp_path):
    sim = make_sim(tmp_path, box_mesh((6.0, 6.0, 4.0), (0.0, 0.0, 12.0)), rovers=0, crane=1)
    sim.handle(MoveCrane("crane_0", -12.0, 0.0, 12.0))
    ack = sim.handle(MoveCrane("crane_0", 12.0, 0.0, 12.0))
    assert not ack.ok and ack.safety[0].kind == "bump"
    assert -4.0 < sim.units["crane_0"].true[0] < -3.0


# ---------------------------------------------------------------- real server process
def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_server_subprocess_smoke_and_canary(tmp_path):
    canary = b"CANARY_OBJ_7f3a"
    box = box_mesh((2.0, 2.0, 2.0), (0.0, 0.0, 1.0))
    stl = write_binary_stl(box, tmp_path / "secret_object_name.stl", canary)
    run = tmp_path / "sim"
    ep = f"tcp://127.0.0.1:{_free_port()}"
    p = subprocess.Popen(
        [sys.executable, "-m", "sim.server", "--object", str(stl), "--run", str(run), "--endpoint", ep,
         "--seed", "0", "--idle-timeout", "120"],
        cwd=ROOT,
    )  # fmt: skip
    c = Client(ep, timeout_ms=120_000)
    raws = []

    def call(msg):
        c.sock.send(encode(msg))
        raw = c.sock.recv()
        raws.append(raw)
        return decode(raw)

    try:
        assert isinstance(call(Hello()), FleetInfo)
        ts = call(ScanTargets("tls_0"))
        assert isinstance(ts, TargetScan) and len(ts.observations) > 20
        pb = call(Capture("tls_0", -0.5, 0.5, -0.3, 0.3, 0.002))
        assert isinstance(pb, PointBatch) and len(pb.xyz) > 1000
        ack = call(MoveBase("rover_0", np.array([[-30.0, -30.0, 0.0]])))
        assert isinstance(ack, Ack) and ack.ok and ack.odometry
        assert isinstance(call(Finish()), Ack)
        assert p.wait(timeout=60) == 0
    finally:
        c.close()
        if p.poll() is None:
            p.kill()
    blob = b"".join(raws)
    assert canary not in blob and b"secret_object_name" not in blob and b"CANARY" not in blob
    assert (run / "sim_report.json").exists() and (run / "packets_0000.npz").exists()


@pytest.mark.slow
@pytest.mark.skipif(not B787.exists(), reason="official object STL not on this machine")
def test_perf_ten_million_rays_on_787(tmp_path):
    from sim.server import Simulator

    sim = Simulator(tmp_path, B787, seed=0)
    sim.handle(MoveBase("rover_0", np.array([[-30.0, -20.0, 0.5]])))
    t = time.time()
    pb = sim.handle(Capture("tls_0", -math.pi, math.pi, math.radians(-60), math.radians(90), 0.0013))
    wall = time.time() - t
    assert isinstance(pb, PointBatch) and sim.stats["rays"] > 9_000_000
    print(f"rays={sim.stats['rays']} sub={sim.stats['subrays']} wall={wall:.1f}s "
          f"-> {(sim.stats['rays'] + sim.stats['subrays']) / wall / 1e6:.2f} Mrays/s")  # fmt: skip
    assert wall < 15.0
