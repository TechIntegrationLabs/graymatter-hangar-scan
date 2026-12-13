"""Derive the catwalk scanner mount points from the public hangar model (offline, run once).

    python tools/derive_catwalk_mounts.py            # prints the YAML block and the checks
    python tools/derive_catwalk_mounts.py --check    # exit 1 if config/platforms.yaml differs

Reads ONLY public/hangar.stl. The hangar has two catwalk rings along the walls, with deck tops at
z = 6 m and z = 12 m. Each deck is 1.5 m wide. For each wall the deck's inner edge (the edge facing
the hall) is found by casting rays straight down onto the deck, then every mount is placed
INSET_M onto the deck from that edge, with the scanner optical centre MOUNT_H_M above the deck on a rigid post.
Order of the six mounts: opposite corners at different heights first (so one or two units already
look across the whole hall), then the other two corners, then the middle of two opposite walls.
Every mount is checked with a ray cast: a clear line to the floor centre and to a ring on the floor.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np
import trimesh
import yaml

REPO = Path(__file__).resolve().parents[1]
HANGAR = REPO / "public" / "hangar.stl"
DECK_Z = (6.0, 12.0)  # catwalk deck tops (m), read from the model by a ray cast below
INSET_M = 0.3  # scanner post stands this far onto the deck from its inner edge (hall side)
MOUNT_H_M = 1.5  # scanner optical centre above the deck (post + instrument centre height)
CORNER, MID_W, MID_E = "corner", "mid_west", "mid_east"
# (name, wall selector, deck level index). Corners SW and NE first: opposite and at different heights.
PLAN = [
    ("SW corner, upper deck", (-1, -1), 1),
    ("NE corner, lower deck", (+1, +1), 0),
    ("NW corner, lower deck", (-1, +1), 0),
    ("SE corner, upper deck", (+1, -1), 1),
    ("west wall middle, lower deck", (-1, 0), 0),
    ("east wall middle, upper deck", (+1, 0), 1),
]


def _down(mesh: trimesh.Trimesh, x: float, y: float, z0: float) -> float | None:
    loc, _, _ = mesh.ray.intersects_location([[x, y, z0]], [[0.0, 0.0, -1.0]], multiple_hits=False)
    return float(loc[0][2]) if len(loc) else None


def _is_deck(mesh, x, y, z) -> bool:
    h = _down(mesh, x, y, z + 1.0)
    return h is not None and abs(h - z) < 0.05


def deck_inner_edges(mesh: trimesh.Trimesh, z: float) -> dict[str, float]:
    """Inner edge of the deck on each wall (signed coordinate of the first hall-side point with no deck)."""
    bx, by = float(mesh.bounds[1][0]) - 0.6, float(mesh.bounds[1][1]) - 0.6  # a point on the deck near each wall
    out = {}
    walls = (("west", -1, 0, -bx), ("east", +1, 0, bx), ("south", -1, 1, -by), ("north", +1, 1, by))
    for name, sgn, axis, start in walls:
        s = float(sgn) * abs(start)
        step = -sgn * 0.01  # walk toward the hall
        for _ in range(400):
            p = [s, 0.0] if axis == 0 else [0.0, s]
            if not _is_deck(mesh, p[0], p[1], z):
                break
            s += step
        out[name] = s - step  # last coordinate that still had deck
    return out


def derive(mesh: trimesh.Trimesh) -> list[dict]:
    edges = {z: deck_inner_edges(mesh, z) for z in DECK_Z}
    mounts = []
    for name, (sx, sy), lvl in PLAN:
        z = DECK_Z[lvl]
        e = edges[z]
        x = e["east"] + INSET_M if sx > 0 else e["west"] - INSET_M if sx < 0 else 0.0
        y = e["north"] + INSET_M if sy > 0 else e["south"] - INSET_M if sy < 0 else 0.0
        # the sensor looks toward the hall centre (yaw only fixes the scan zero, the dome is 360 deg)
        yaw = math.atan2(-y, -x) if (x or y) else 0.0
        mounts.append({"name": name, "xyz": [round(x, 2), round(y, 2), round(z + MOUNT_H_M, 2)],
                       "deck_z": z, "yaw_rad": round(yaw, 4) + 0.0})
    return mounts


def clear_to_floor(mesh: trimesh.Trimesh, mounts: list[dict]) -> list[dict]:
    """Fraction of rays from each mount to the floor centre and to a 12 m ring that reach the floor point."""
    angles = np.linspace(0, 2 * math.pi, 16, endpoint=False)
    ring = [(0.0, 0.0, 0.0)] + [(12.0 * math.cos(a), 12.0 * math.sin(a), 0.0) for a in angles]
    res = []
    for m in mounts:
        o = np.array(m["xyz"], float)
        tgt = np.array(ring, float) + np.array([0.0, 0.0, 0.05])
        d = tgt - o
        dist = np.linalg.norm(d, axis=1)
        loc, ray_idx, _ = mesh.ray.intersects_location(
            np.tile(o, (len(d), 1)), d / dist[:, None], multiple_hits=False)
        blocked = np.zeros(len(d), bool)
        for p, i in zip(loc, ray_idx, strict=True):
            if np.linalg.norm(p - o) < dist[i] - 0.02:
                blocked[i] = True
        centre_clear = not blocked[0]
        res.append({"name": m["name"], "centre_clear": centre_clear, "ring_clear": int((~blocked[1:]).sum()),
                    "ring_n": len(d) - 1})
    return res


def yaml_block(mounts: list[dict]) -> str:
    lines = [
        "  installed:",
        "    # Surveyed installation points of the fixed scanners (derived offline by tools/derive_catwalk_mounts.py",
        "    # from the catwalk decks of public/hangar.stl). Optical centre of the instrument, hangar frame, metres.",
        "    catwalk_scanner:",
        "      product: Leica RTC500 on a rigid steel post bolted to the catwalk deck, mains powered",
        f"      post_height_m: {MOUNT_H_M:.2f}   # [ASM] optical centre above the deck",
        "      install_error: {sigma_xyz_m: 0.002, sigma_rot_rad: 0.0003}"
        "   # [ASM] true mount vs surveyed point, drawn once per unit",
        "      mounts:",
    ]
    for m in mounts:
        x, y, z = m["xyz"]
        lines.append(f"        - {{name: \"{m['name']}\", xyz: [{x}, {y}, {z}], yaw_rad: {m['yaw_rad']}}}")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="compare with config/platforms.yaml")
    a = ap.parse_args(argv)
    mesh = trimesh.load_mesh(str(HANGAR), process=False)
    mounts = derive(mesh)
    checks = clear_to_floor(mesh, mounts)
    print(yaml_block(mounts))
    for m, c in zip(mounts, checks, strict=True):
        print(f"# {m['name']:34s} xyz={m['xyz']}  floor centre clear: {c['centre_clear']}  "
              f"ring clear: {c['ring_clear']}/{c['ring_n']}")
    ok = all(c["centre_clear"] for c in checks)
    if a.check:
        cfg = yaml.safe_load((REPO / "config" / "platforms.yaml").read_text(encoding="utf-8"))
        have = cfg["platforms"]["installed"]["catwalk_scanner"]["mounts"]
        same = [[round(v, 2) for v in h["xyz"]] for h in have] == [m["xyz"] for m in mounts]
        print("config matches derivation" if same else "config DIFFERS from derivation")
        ok = ok and same
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
