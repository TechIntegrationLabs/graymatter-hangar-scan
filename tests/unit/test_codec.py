import numpy as np
import pytest

from contracts import signing
from contracts.codec import decode, encode
from contracts.messages import Ack, Capture, PointBatch, SafetyEvent


def test_roundtrip_pointbatch():
    xyz = np.random.default_rng(0).normal(size=(100, 3)).astype(np.float32)
    pb = PointBatch(1, signing.GENESIS, "x", "tls0", 12.5, xyz, np.ones(100, np.float32),
                    np.zeros(100, np.uint8), (0.0, 1.0), (-0.5, 0.5), 3e-4)
    out = decode(encode(pb))
    assert isinstance(out, PointBatch) and np.array_equal(out.xyz, xyz) and out.step == 3e-4


def test_roundtrip_ack_and_command():
    a = Ack(True, 3.0, 4.0, safety=[SafetyEvent("r0", 3.0, "bump")])
    assert decode(encode(a)).safety[0].kind == "bump"
    c = Capture("tls0", 0, 1, -0.2, 0.3, 6e-4)
    assert decode(encode(c)) == c


def test_codec_blocks_forbidden_keys():
    with pytest.raises(ValueError):
        encode({"true_pose": [1, 2, 3]})
    with pytest.raises(ValueError):
        encode({"payload": {"object_vertices": [1]}})


def test_signing_chain():
    key = b"k" * 32
    xyz = np.zeros((3, 3), np.float32)
    d = signing.payload_digest(1, "tls0", 1.0, xyz)
    mac = signing.sign(key, signing.GENESIS, d)
    assert signing.verify(key, signing.GENESIS, d, mac)
    assert not signing.verify(key, signing.GENESIS, signing.payload_digest(1, "tls0", 1.0, xyz + 1e-3), mac)
