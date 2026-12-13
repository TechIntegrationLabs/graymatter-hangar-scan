"""Provenance auditor: every output PLY row must trace to a signed measurement packet.

Inputs (all under ``run_dir``)
  sim/packets_*.npz       signed PointBatch packets (see ``_read_file`` for the accepted layouts)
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


def _packet_files(run_dir: Path) -> list[str]:
    return sorted(
        glob.glob(str(run_dir / "sim" / "packets_*.npz")),
        key=lambda s: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)],
    )


def _read_file(f: str) -> list[dict]:
    """All packets of one npz file as dicts {packet_id, sensor_id, t, xyz, prev_hash, hmac}.

    Accepted layouts: (a) one packet per file: scalar ``packet_id`` etc. and ``xyz`` [N,3];
    (b) many packets per file: arrays ``packet_id[K] sensor_id[K] t[K] prev_hash[K] hmac[K]`` plus
    either ``xyz`` concatenated with ``counts[K]`` (or ``offsets[K+1]``), or per-packet arrays
    ``xyz_<packet_id>``."""
    pk: list[dict] = []
    with np.load(f, allow_pickle=False) as z:
        keys = set(z.files)
        pid = np.atleast_1d(z["packet_id"])
        if len(pid) == 1 and "xyz" in keys:
            xyz = np.asarray(z["xyz"], np.float32)
            if xyz.ndim == 2:
                return [dict(packet_id=int(pid[0]), sensor_id=_s(z["sensor_id"]), t=float(np.asarray(z["t"]).item()),
                             xyz=xyz, prev_hash=_s(z["prev_hash"]), hmac=_s(z["hmac"]))]
        K = len(pid)
        if "counts" in keys:
            off = np.concatenate([[0], np.cumsum(z["counts"])])
        elif "offsets" in keys:
            off = np.asarray(z["offsets"])
        else:
            off = None
        allxyz = np.asarray(z["xyz"], np.float32) if off is not None else None  # decompressed once per file
        sensor, t, prev, mac = z["sensor_id"], z["t"], z["prev_hash"], z["hmac"]
        for i in range(K):
            q = int(pid[i])
            if allxyz is not None:
                xyz = allxyz[off[i] : off[i + 1]]
            elif f"xyz_{q}" in keys:
                xyz = np.asarray(z[f"xyz_{q}"], np.float32)
            else:
                raise ValueError(f"{f}: cannot locate xyz for packet {q}")
            pk.append(dict(packet_id=q, sensor_id=_s(sensor[i]), t=float(t[i]), xyz=xyz,
                           prev_hash=_s(prev[i]), hmac=_s(mac[i])))
    return pk


def iter_packets(run_dir: Path):
    """Packets in packet_id order with one file in memory at a time. A 787 run logs tens of
    gigabytes of packets, so the audit must never hold them all."""
    files = _packet_files(run_dir)
    entries: list[tuple[int, int, int]] = []
    for fi, f in enumerate(files):
        with np.load(f, allow_pickle=False) as z:
            pid = np.atleast_1d(z["packet_id"])
        entries.extend((int(q), fi, i) for i, q in enumerate(pid))
    entries.sort()
    cur_fi, cur = -1, []
    for _q, fi, i in entries:
        if fi != cur_fi:
            cur_fi, cur = fi, _read_file(files[fi])
        yield cur[i]


def load_packets(run_dir: Path) -> tuple[list[dict], list[str]]:
    """Every packet in memory, sorted by packet_id (small runs and tests only)."""
    return list(iter_packets(run_dir)), []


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


class ChainCheck:
    """HMAC and hash-chain check fed one packet at a time, in packet_id order."""

    def __init__(self, key: bytes):
        self.key = key
        self.bad_mac: list[int] = []
        self.bad_link: list[int] = []
        self.expected = GENESIS
        self.prev_id = None
        self.gaps = 0
        self.n = 0

    def add(self, p: dict) -> None:
        digest = payload_digest(p["packet_id"], p["sensor_id"], p["t"], p["xyz"])
        if p["prev_hash"] != self.expected:
            self.bad_link.append(p["packet_id"])
        if not verify(self.key, p["prev_hash"], digest, p["hmac"]):
            self.bad_mac.append(p["packet_id"])
        # continue the chain from what the packet claims, so one break is reported once, not forever
        self.expected = link_hash(p["prev_hash"], digest)
        if self.prev_id is not None and p["packet_id"] != self.prev_id + 1:
            self.gaps += 1
        self.prev_id = p["packet_id"]
        self.n += 1

    def result(self) -> dict:
        return {
            "packets": self.n,
            "hmac_failures": self.bad_mac[:50],
            "n_hmac_failures": len(self.bad_mac),
            "chain_breaks": self.bad_link[:50],
            "n_chain_breaks": len(self.bad_link),
            "id_gaps": self.gaps,
            "ok": not self.bad_mac and not self.bad_link,
        }


def check_chain(packets, key: bytes) -> dict:
    c = ChainCheck(key)
    for p in packets:
        c.add(p)
    return c.result()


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
        key = load_key(run_dir / "sim" / "hmac.key")
        poses = _load_poses(run_dir / "controller" / "poses.json")
        offsets = _load_range_offsets(run_dir / "controller" / "packet_calibration.json")
        with np.load(run_dir / "controller" / "provenance.npz") as prov:
            pid_rows = np.asarray(prov["packet_id"], dtype=np.int64)
            idx_rows = np.asarray(prov["index"])
        reader = PlyReader(ply_path or (run_dir / "controller" / "object.ply"))
        packets = iter_packets(run_dir)
    except Exception as e:
        res.update(passed=False, error=f"{type(e).__name__}: {e}")
        res["failures"].append("could not load audit inputs")
        return res

    n = len(reader)
    res["n_ply_rows"] = n
    if len(pid_rows) != n or len(idx_rows) != n:
        res["failures"].append(f"provenance rows ({len(pid_rows)}) != PLY rows ({n})")
    m = min(n, len(pid_rows), len(idx_rows))

    # Rows grouped by the packet they claim, so the packets can be streamed once, in order.
    order = np.argsort(pid_rows[:m], kind="stable")
    sorted_pid = pid_rows[:m][order]
    rec = reader.records
    names = rec.dtype.names
    ok_prov = np.zeros(m, dtype=bool)
    bad_mask = np.zeros(m, dtype=bool)
    pose_missing = mismatches = dup = 0
    max_err = 0.0
    chain_check = ChainCheck(key)
    try:
        for pk in packets:
            chain_check.add(pk)
            p = pk["packet_id"]
            if p < 0:
                continue
            lo, hi = np.searchsorted(sorted_pid, [p, p + 1])
            if hi <= lo:
                continue
            xyz = pk["xyz"]
            T = poses.get(p)
            off = offsets.get(p, 0.0)
            for a in range(int(lo), int(hi), CHUNK):
                rows = order[a : min(a + CHUNK, int(hi))]  # ascending: argsort was stable
                gi = idx_rows[rows].astype(np.int64)
                valid = (gi >= 0) & (gi < len(xyz))
                if T is None:
                    pose_missing += int(valid.sum())
                    continue
                g = rows[valid]
                ok_prov[g] = True
                src = xyz[gi[valid]].astype(np.float64)
                if off:  # the one calibration a row may carry: a logged range constant for its packet
                    src = src * (1.0 - off / np.maximum(np.linalg.norm(src, axis=1, keepdims=True), 1e-9))
                pred = src @ T[:3, :3].T + T[:3, 3]
                r = rec[g]
                world = np.stack([r[names[0]], r[names[1]], r[names[2]]], axis=1).astype(np.float64)
                err = np.linalg.norm(pred - world, axis=1)
                bad = err > TOL_M
                mismatches += int(bad.sum())
                bad_mask[g[bad]] = True
                if len(err):
                    max_err = max(max_err, float(err.max()))
            # the same (packet, index) used for two rows
            gi_all = idx_rows[order[int(lo) : int(hi)]]
            dup += int(len(gi_all) - len(np.unique(gi_all)))
    except Exception as e:
        res.update(passed=False, error=f"{type(e).__name__}: {e}")
        res["failures"].append("could not read the packet log")
        return res

    chain = chain_check.result()
    res["checks"]["hmac_and_chain"] = chain
    if not chain["ok"]:
        res["failures"].append(
            f"{chain['n_hmac_failures']} HMAC failures, {chain['n_chain_breaks']} chain breaks"
        )
    tampered = set(chain["hmac_failures"]) if chain["n_hmac_failures"] <= 50 else set()
    no_prov = int(m - ok_prov.sum())
    bad_rows = np.flatnonzero(~ok_prov | bad_mask)[:50].tolist()
    if n > m:
        no_prov += n - m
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
