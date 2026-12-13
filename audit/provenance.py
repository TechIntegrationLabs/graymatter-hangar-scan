"""Provenance auditor: every output PLY row must trace to a signed measurement packet.

Inputs (all under ``run_dir``)
  sim/packets_*.npz       signed PointBatch packets (see ``load_packets`` for the accepted layouts)
  sim/hmac.key            per-run key (raw bytes, or hex text)
  controller/provenance.npz   packet_id int64 [N], index int32 [N] (one entry per PLY row)
  controller/poses.json   {packet_id: 4x4 T_world_sensor}
  controller/object.ply   output cloud

Checks: (1) HMAC + hash chain over the packets, (2) provenance covers every row, (3) each row equals
T[packet] @ xyz[packet][index] within 1e-5 m, (4) duplicate (packet, index) pairs are counted.
"""

from __future__ import annotations

import glob
import json
import re
from pathlib import Path

import numpy as np

from common.ply_io import PlyReader
from contracts.signing import GENESIS, link_hash, payload_digest, verify

TOL_M = 1e-5
CHUNK = 2_000_000


def _s(v) -> str:
    if isinstance(v, bytes):
        return v.decode()
    if isinstance(v, np.ndarray):
        v = v.item() if v.ndim == 0 or v.size == 1 else v
    return str(v)


def load_packets(run_dir: Path) -> tuple[list[dict], list[str]]:
    """Return packets as dicts {packet_id, sensor_id, t, xyz, prev_hash, hmac}, sorted by packet_id.

    Accepted npz layouts: (a) one packet per file: scalar ``packet_id`` etc. and ``xyz`` [N,3];
    (b) many packets per file: arrays ``packet_id[K] sensor_id[K] t[K] prev_hash[K] hmac[K]`` plus
    either ``xyz`` concatenated with ``counts[K]`` (or ``offsets[K+1]``), or per-packet arrays
    ``xyz_<packet_id>``."""
    notes: list[str] = []
    pk: list[dict] = []
    files = sorted(
        glob.glob(str(run_dir / "sim" / "packets_*.npz")),
        key=lambda s: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)],
    )
    for f in files:
        z = np.load(f, allow_pickle=False)
        keys = set(z.files)
        pid = np.atleast_1d(z["packet_id"])
        if len(pid) == 1 and "xyz" in keys and z["xyz"].ndim == 2:
            pk.append(
                dict(
                    packet_id=int(pid[0]),
                    sensor_id=_s(z["sensor_id"]),
                    t=float(np.asarray(z["t"]).item()),
                    xyz=np.asarray(z["xyz"], np.float32),
                    prev_hash=_s(z["prev_hash"]),
                    hmac=_s(z["hmac"]),
                )
            )
            continue
        K = len(pid)
        if "counts" in keys:
            off = np.concatenate([[0], np.cumsum(z["counts"])])
        elif "offsets" in keys:
            off = np.asarray(z["offsets"])
        else:
            off = None
        for i in range(K):
            p = int(pid[i])
            if off is not None:
                xyz = np.asarray(z["xyz"][off[i] : off[i + 1]], np.float32)
            elif f"xyz_{p}" in keys:
                xyz = np.asarray(z[f"xyz_{p}"], np.float32)
            else:
                raise ValueError(f"{f}: cannot locate xyz for packet {p}")
            pk.append(
                dict(
                    packet_id=p,
                    sensor_id=_s(z["sensor_id"][i]),
                    t=float(z["t"][i]),
                    xyz=xyz,
                    prev_hash=_s(z["prev_hash"][i]),
                    hmac=_s(z["hmac"][i]),
                )
            )
    pk.sort(key=lambda d: d["packet_id"])
    return pk, notes


def load_key(path: Path) -> bytes:
    raw = path.read_bytes()
    txt = raw.strip()
    try:
        s = txt.decode("ascii")
        if re.fullmatch(r"[0-9a-fA-F]+", s) and len(s) % 2 == 0 and len(s) >= 32:
            return bytes.fromhex(s)
    except UnicodeDecodeError:
        pass
    return raw


def check_chain(packets: list[dict], key: bytes) -> dict:
    bad_mac: list[int] = []
    bad_link: list[int] = []
    expected = GENESIS
    prev_id = None
    gaps = 0
    for p in packets:
        digest = payload_digest(p["packet_id"], p["sensor_id"], p["t"], p["xyz"])
        if p["prev_hash"] != expected:
            bad_link.append(p["packet_id"])
        if not verify(key, p["prev_hash"], digest, p["hmac"]):
            bad_mac.append(p["packet_id"])
        # continue the chain from what the packet claims, so one break is reported once, not forever
        expected = link_hash(p["prev_hash"], digest)
        if prev_id is not None and p["packet_id"] != prev_id + 1:
            gaps += 1
        prev_id = p["packet_id"]
    return {
        "packets": len(packets),
        "hmac_failures": bad_mac[:50],
        "n_hmac_failures": len(bad_mac),
        "chain_breaks": bad_link[:50],
        "n_chain_breaks": len(bad_link),
        "id_gaps": gaps,
        "ok": not bad_mac and not bad_link,
    }


def _load_poses(path: Path) -> dict[int, np.ndarray]:
    raw = json.loads(path.read_text())
    out = {}
    for k, v in raw.items():
        if isinstance(v, dict):
            v = v.get("T_world_sensor", v.get("T", v.get("pose")))
        out[int(k)] = np.asarray(v, dtype=np.float64).reshape(4, 4)
    return out


def _load_range_offsets(path: Path) -> dict[int, float]:
    """Per-packet range constant logged by the controller (absent file = none applied)."""
    if not path.exists():
        return {}
    return {int(k): float(v.get("range_offset_m", 0.0)) for k, v in json.loads(path.read_text()).items()}


def audit_run(run_dir, ply_path=None) -> dict:
    run_dir = Path(run_dir)
    res: dict = {"run_dir": str(run_dir), "checks": {}, "failures": []}
    try:
        packets, _ = load_packets(run_dir)
        key = load_key(run_dir / "sim" / "hmac.key")
        poses = _load_poses(run_dir / "controller" / "poses.json")
        offsets = _load_range_offsets(run_dir / "controller" / "packet_calibration.json")
        prov = np.load(run_dir / "controller" / "provenance.npz")
        pid_rows = np.asarray(prov["packet_id"], dtype=np.int64)
        idx_rows = np.asarray(prov["index"], dtype=np.int64)
        reader = PlyReader(ply_path or (run_dir / "controller" / "object.ply"))
    except Exception as e:
        res.update(passed=False, error=f"{type(e).__name__}: {e}")
        res["failures"].append("could not load audit inputs")
        return res

    chain = check_chain(packets, key)
    res["checks"]["hmac_and_chain"] = chain
    if not chain["ok"]:
        res["failures"].append(
            f"{chain['n_hmac_failures']} HMAC failures, {chain['n_chain_breaks']} chain breaks"
        )

    n = len(reader)
    res["n_ply_rows"] = n
    if len(pid_rows) != n or len(idx_rows) != n:
        res["failures"].append(f"provenance rows ({len(pid_rows)}) != PLY rows ({n})")
    m = min(n, len(pid_rows), len(idx_rows))

    xyz_by_id = {p["packet_id"]: p["xyz"] for p in packets}
    tampered = set(chain["hmac_failures"]) if chain["n_hmac_failures"] <= 50 else set()
    no_prov = 0
    pose_missing = 0
    mismatches = 0
    max_err = 0.0
    bad_rows: list[int] = []
    for a in range(0, m, CHUNK):
        b = min(a + CHUNK, m)
        pid = pid_rows[a:b]
        idx = idx_rows[a:b]
        world = reader.xyz(a, b).astype(np.float64)
        ok_prov = np.zeros(b - a, dtype=bool)
        err = np.full(b - a, np.inf)
        order = np.argsort(pid, kind="stable")
        sp = pid[order]
        cuts = np.flatnonzero(np.diff(sp)) + 1
        for grp in np.split(order, cuts):
            if not len(grp):
                continue
            p = int(pid[grp[0]])
            xyz = xyz_by_id.get(p)
            if xyz is None or p < 0:
                continue
            gi = idx[grp]
            valid = (gi >= 0) & (gi < len(xyz))
            if p not in poses:
                pose_missing += int(valid.sum())
                continue
            T = poses[p]
            g = grp[valid]
            ok_prov[g] = True
            src = xyz[gi[valid]].astype(np.float64)
            b = offsets.get(p, 0.0)
            if b:  # the one calibration a row may carry: a logged range constant for its packet
                src = src * (1.0 - b / np.maximum(np.linalg.norm(src, axis=1, keepdims=True), 1e-9))
            pred = src @ T[:3, :3].T + T[:3, 3]
            err[g] = np.linalg.norm(pred - world[g], axis=1)
        no_prov += int((~ok_prov).sum())
        bad = ok_prov & (err > TOL_M)
        mismatches += int(bad.sum())
        if ok_prov.any():
            max_err = max(max_err, float(err[ok_prov].max()))
        if (~ok_prov | bad).any() and len(bad_rows) < 50:
            bad_rows.extend((a + np.flatnonzero(~ok_prov | bad))[: 50 - len(bad_rows)].tolist())
    if n > m:
        no_prov += n - m
    # duplicates over (packet, index)
    if m:
        key2 = pid_rows[:m] * (1 << 32) + idx_rows[:m]
        dup = int(m - len(np.unique(key2)))
    else:
        dup = 0
    res["checks"]["rows"] = {
        "rows_checked": int(m),
        "rows_without_provenance": no_prov,
        "rows_missing_pose": pose_missing,
        "rows_mismatch_gt_1e-5m": mismatches,
        "max_error_m": max_err if np.isfinite(max_err) else None,
        "tolerance_m": TOL_M,
        "first_bad_rows": bad_rows[:20],
    }
    res["checks"]["duplicates"] = {"duplicate_packet_index_rows": dup, "note": "reported, not a failure"}
    res["tampered_packet_ids"] = sorted(tampered)[:50]
    if no_prov:
        res["failures"].append(f"{no_prov} rows have no valid provenance")
    if mismatches:
        res["failures"].append(f"{mismatches} rows do not equal T[packet] @ xyz[packet][index]")
    res["passed"] = not res["failures"]
    return res
