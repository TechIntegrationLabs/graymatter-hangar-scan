"""Shared helpers for the simulator tests (synthetic worlds; the real hangar mesh is cached)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import trimesh

from common import se3
from common.hangar_map import HANGAR_PATH, sha256_file
from sim.config import load_all
from sim.sensors.tls import TLS, TLSParams
from sim.world import World

B787 = Path("C:/Users/Disruptors/Repos/graymatter-hangar-scan/private/challenge-files/b787_10.stl")


@lru_cache(maxsize=1)
def hangar_mesh() -> trimesh.Trimesh:
    return trimesh.load_mesh(str(HANGAR_PATH), process=False)


def box_mesh(size, centre) -> trimesh.Trimesh:
    m = trimesh.creation.box(extents=size)
    m.apply_translation(centre)
    return m


def make_world(object_mesh=None, hangar=None, with_targets=True, seed=0) -> World:
    tg = load_all()["targets"]
    ids = [t["id"] for t in tg["targets"]] if with_targets else []
    xyz = np.array([t["xyz"] for t in tg["targets"]], float) if with_targets else np.zeros((0, 3))
    return World(hangar if hangar is not None else hangar_mesh(), object_mesh, ids, xyz,
                 float(tg["survey_sigma_m"]), seed=seed,
                 hangar_sha256=sha256_file(HANGAR_PATH))  # fmt: skip


class FakeUnit:
    """Minimal carrier for TLS tests: fixed pose, settable setup id."""

    unit_id = "fake_0"

    def __init__(self, x=0.0, y=0.0, z=0.0, yaw=0.0):
        self.T = se3.from_xyz_rpy(x, y, z, 0, 0, yaw)
        self.setup_id = 0

    def carrier_T(self):
        return self.T


def make_tls(world, unit=None, mount_z=1.6, seed=0, key="RTC500") -> TLS:
    cfg = load_all()["sensors"][key]
    unit = unit or FakeUnit()
    return TLS("tls_t", unit, TLSParams.from_cfg(cfg), world, se3.from_xyz_rpy(0, 0, mount_z, 0, 0, 0), seed)


def write_binary_stl(mesh: trimesh.Trimesh, path: Path, header: bytes = b"") -> Path:
    raw = bytearray(trimesh.exchange.stl.export_stl(mesh))
    if header:
        h = header[:80].ljust(80, b" ")
        raw[:80] = h
    Path(path).write_bytes(bytes(raw))
    return Path(path)


def make_sim(run_dir, object_mesh=None, rovers=1, crane=0, seed=0, hangar=None, crane_heads=1, catwalk=0):
    from sim.server import Simulator

    world = make_world(object_mesh, hangar=hangar, seed=seed)
    return Simulator(run_dir, None, seed=seed, rovers=rovers, crane=crane, world=world, crane_heads=crane_heads,
                     catwalk=catwalk)
