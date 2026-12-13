"""The auditor must pass honest runs, flag fabricated rows, and detect tampered packets."""

import json
import secrets

import numpy as np

from audit.cli import main as audit_main
from audit.provenance import audit_run
from common.ply_io import write_ply
from contracts import signing


def make_run(root, n_packets=5, pts=400, seed=0):
    rng = np.random.default_rng(seed)
    (root / "sim").mkdir(parents=True)
    (root / "controller").mkdir(parents=True)
    key = secrets.token_bytes(32)
    (root / "sim" / "hmac.key").write_bytes(key.hex().encode())
    prev = signing.GENESIS
    poses, world, pid, idx = {}, [], [], []
    for p in range(n_packets):
        xyz = rng.uniform(-5, 5, (pts, 3)).astype(np.float32)
        t = float(10 * p)
        digest = signing.payload_digest(p, f"S{p % 2}", t, xyz)
        mac = signing.sign(key, prev, digest)
        np.savez(
            root / "sim" / f"packets_{p:03d}.npz",
            packet_id=p,
            sensor_id=f"S{p % 2}",
            t=t,
            xyz=xyz,
            prev_hash=prev,
            hmac=mac,
        )
        prev = signing.link_hash(prev, digest)
        a = rng.uniform(-3, 3)
        T = np.eye(4)
        T[:2, :2] = [[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]
        T[:3, 3] = rng.uniform(-30, 30, 3)
        poses[str(p)] = T.tolist()
        sel = rng.choice(pts, pts // 2, replace=False)
        world.append((xyz[sel].astype(np.float64) @ T[:3, :3].T + T[:3, 3]).astype(np.float32))
        pid.append(np.full(len(sel), p, np.int64))
        idx.append(sel.astype(np.int32))
    world = np.concatenate(world)
    pid = np.concatenate(pid)
    idx = np.concatenate(idx)
    write_ply(root / "controller" / "object.ply", world, 1)
    np.savez(root / "controller" / "provenance.npz", packet_id=pid, index=idx)
    (root / "controller" / "poses.json").write_text(json.dumps(poses))
    return world, pid, idx


def test_honest_run_passes(tmp_path):
    make_run(tmp_path)
    res = audit_run(tmp_path)
    assert res["passed"], res
    assert res["checks"]["rows"]["rows_mismatch_gt_1e-5m"] == 0
    assert res["checks"]["hmac_and_chain"]["packets"] == 5
    assert audit_main(["--run", str(tmp_path)]) == 0
    assert json.loads((tmp_path / "audit" / "audit.json").read_text())["passed"] is True


def test_1000_fabricated_rows_all_flagged(tmp_path):
    world, pid, idx = make_run(tmp_path, n_packets=6, pts=2000)
    n = len(world)
    bad = np.random.default_rng(1).choice(n, 1000, replace=False)
    world = world.copy()
    world[bad] += np.random.default_rng(2).uniform(0.01, 0.5, (1000, 3)).astype(np.float32)  # invented points
    write_ply(tmp_path / "controller" / "object.ply", world, 1)
    res = audit_run(tmp_path)
    assert not res["passed"]
    assert res["checks"]["rows"]["rows_mismatch_gt_1e-5m"] == 1000
    assert audit_main(["--run", str(tmp_path)]) == 1


def test_rows_without_provenance_flagged(tmp_path):
    world, pid, idx = make_run(tmp_path)
    pid = pid.copy()
    pid[:1000] = -1
    np.savez(tmp_path / "controller" / "provenance.npz", packet_id=pid, index=idx)
    res = audit_run(tmp_path)
    assert not res["passed"] and res["checks"]["rows"]["rows_without_provenance"] == 1000


def test_short_provenance_flagged(tmp_path):
    world, pid, idx = make_run(tmp_path)
    np.savez(tmp_path / "controller" / "provenance.npz", packet_id=pid[:-7], index=idx[:-7])
    res = audit_run(tmp_path)
    assert not res["passed"] and res["checks"]["rows"]["rows_without_provenance"] == 7


def test_tampered_xyz_fails_hmac(tmp_path):
    make_run(tmp_path)
    f = tmp_path / "sim" / "packets_002.npz"
    z = dict(np.load(f))
    z["xyz"] = z["xyz"].copy()
    z["xyz"][5, 0] += 0.001
    np.savez(f, **z)
    res = audit_run(tmp_path)
    c = res["checks"]["hmac_and_chain"]
    assert not res["passed"] and c["n_hmac_failures"] == 1 and c["hmac_failures"] == [2]


def test_broken_chain_and_wrong_key(tmp_path):
    make_run(tmp_path)
    f = tmp_path / "sim" / "packets_003.npz"
    z = dict(np.load(f))
    z["prev_hash"] = np.array("f" * 64)
    np.savez(f, **z)
    res = audit_run(tmp_path)
    assert res["checks"]["hmac_and_chain"]["n_chain_breaks"] >= 1 and not res["passed"]


def test_duplicates_counted_not_failed(tmp_path):
    world, pid, idx = make_run(tmp_path)
    world = np.concatenate([world, world[:10]])
    pid = np.concatenate([pid, pid[:10]])
    idx = np.concatenate([idx, idx[:10]])
    write_ply(tmp_path / "controller" / "object.ply", world, 1)
    np.savez(tmp_path / "controller" / "provenance.npz", packet_id=pid, index=idx)
    res = audit_run(tmp_path)
    assert res["passed"] and res["checks"]["duplicates"]["duplicate_packet_index_rows"] == 10


def test_missing_inputs_fail_cleanly(tmp_path):
    (tmp_path / "sim").mkdir()
    res = audit_run(tmp_path)
    assert res["passed"] is False and "error" in res


def _apply_range_constant(root, world, pid, b):
    """Rewrite object.ply as a controller would after removing a range constant b from every packet."""
    raw = json.loads((root / "controller" / "poses.json").read_text())
    poses = {int(k): np.asarray(v, float) for k, v in raw.items()}
    out = world.astype(np.float64).copy()
    for p, T in poses.items():
        m = pid == p
        src = (out[m] - T[:3, 3]) @ T[:3, :3]
        src *= 1.0 - b / np.linalg.norm(src, axis=1, keepdims=True)
        out[m] = src @ T[:3, :3].T + T[:3, 3]
    write_ply(root / "controller" / "object.ply", out.astype(np.float32), 1)
    return sorted(poses)


def test_logged_range_constant_is_accepted_and_unlogged_one_is_not(tmp_path):
    """The only correction a row may carry is the per-packet range constant the controller logged.
    The same shift without the log entry is a provenance failure."""
    world, pid, _ = make_run(tmp_path)
    packets = _apply_range_constant(tmp_path, world, pid, 0.002)
    res = audit_run(tmp_path)
    assert not res["passed"] and res["checks"]["rows"]["rows_mismatch_gt_1e-5m"] > 0
    (tmp_path / "controller" / "packet_calibration.json").write_text(
        json.dumps({str(p): {"range_offset_m": 0.002} for p in packets}))
    res = audit_run(tmp_path)
    assert res["passed"], res
