"""Seeded random streams. Every random draw in the simulator comes from a named child
stream, so the same seed + same command sequence reproduces identical packets, and the
order of unrelated commands (other units) does not disturb a stream."""
from __future__ import annotations

import zlib

import numpy as np


def child_rng(seed: int, *names: object) -> np.random.Generator:
    key = [int(seed) & 0xFFFFFFFF] + [zlib.crc32(str(n).encode()) for n in names]
    return np.random.default_rng(np.random.SeedSequence(key))
