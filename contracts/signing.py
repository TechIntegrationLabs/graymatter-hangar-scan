"""Hash chain + HMAC over PointBatch payloads (provenance, rule 7/9 evidence).

The key is per-run and known to the simulator and the auditor only (written to the
sim's private run folder). The controller can check the chain links (prev_hash) but
cannot forge a packet.
"""
from __future__ import annotations

import hashlib
import hmac as _hmac

import numpy as np

GENESIS = "0" * 64


def payload_digest(packet_id: int, sensor_id: str, t: float, xyz: np.ndarray) -> str:
    h = hashlib.sha256()
    h.update(f"{packet_id}|{sensor_id}|{t:.9f}|".encode())
    h.update(np.ascontiguousarray(xyz, dtype=np.float32).tobytes())
    return h.hexdigest()


def link_hash(prev_hash: str, digest: str) -> str:
    return hashlib.sha256((prev_hash + digest).encode()).hexdigest()


def sign(key: bytes, prev_hash: str, digest: str) -> str:
    return _hmac.new(key, (prev_hash + digest).encode(), hashlib.sha256).hexdigest()


def verify(key: bytes, prev_hash: str, digest: str, mac: str) -> bool:
    return _hmac.compare_digest(sign(key, prev_hash, digest), mac)
