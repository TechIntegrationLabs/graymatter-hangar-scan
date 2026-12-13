"""Procedural test objects for the release benchmark.

    python -m benchmarks.make_objects --out <dir> [--seed 0]

Writes watertight STL files in hangar coordinates (metres, +Z up, resting on the floor) and an
index.json describing each. The shapes cover what the judges may upload: a small part, a thin
plate, a concave channel, a hollow open-ended duct, a vehicle-like body on wheels, a machine with
overhangs, plus placements near a wall and under the crane's parked hook, at odd yaw angles.

This is ground-truth side tooling. The controller never reads these files.
"""
from __future__ import annotations

import argparse
import json
import zlib
from pathlib import Path

import numpy as np
import trimesh
from trimesh.creation import box, cylinder
from trimesh.transformations import euler_matrix, translation_matrix


def _union(parts):
    out = trimesh.boolean.union(parts, engine="manifold")
    out.merge_vertices()
    return out


def _diff(a, b):
    out = trimesh.boolean.difference([a, b], engine="manifold")
    out.merge_vertices()
    return out


def _at(m, xyz=(0, 0, 0), rpy=(0, 0, 0)):
    m = m.copy()
    m.apply_transform(translation_matrix(xyz) @ euler_matrix(*rpy))
    return m


def small_part():
    """Bracket about 0.4 m: base plate, upright, gusset hole."""
    base = _at(box((0.40, 0.25, 0.03)), (0, 0, 0.015))
    up = _at(box((0.03, 0.25, 0.30)), (-0.185, 0, 0.18))
    rib = _at(box((0.25, 0.02, 0.20)), (-0.06, 0, 0.13))
    hole = _at(cylinder(0.04, 0.2, sections=48), (0.10, 0, 0.0))
    return _diff(_union([base, up, rib]), hole)


def thin_plate():
    """2 x 1.2 m sheet, 6 mm thick, leaning on two feet at 70 degrees."""
    plate = _at(box((2.0, 0.006, 1.2)), (0, 0, 0.0), (np.radians(20), 0, 0))
    plate = _at(plate, (0, 0, 0.62))
    feet = [_at(box((0.08, 0.6, 0.04)), (x, 0, 0.02)) for x in (-0.8, 0.8)]
    posts = [_at(box((0.05, 0.05, 0.5)), (x, -0.18, 0.27)) for x in (-0.8, 0.8)]
    return _union([plate, *feet, *posts])


def channel():
    """Concave U-channel 3 m long with internal ribs (surfaces that face each other)."""
    outer = _at(box((3.0, 1.0, 0.8)), (0, 0, 0.4))
    inner = _at(box((3.2, 0.8, 0.8)), (0, 0, 0.5))
    u = _diff(outer, inner)
    ribs = [_at(box((0.03, 0.8, 0.5)), (x, 0, 0.35)) for x in (-0.9, 0.0, 0.9)]
    return _union([u, *ribs])


def duct():
    """Hollow open-ended duct, 4 m long, 1.4 m across, on two saddles: inside is only seen end-on."""
    o = _at(cylinder(0.7, 4.0, sections=96), (0, 0, 0), (0, np.pi / 2, 0))
    i = _at(cylinder(0.66, 4.2, sections=96), (0, 0, 0), (0, np.pi / 2, 0))
    tube = _at(_diff(o, i), (0, 0, 1.0))
    saddles = [_at(box((0.2, 1.0, 0.36)), (x, 0, 0.18)) for x in (-1.3, 1.3)]
    return _union([tube, *saddles])


def vehicle():
    """Van-sized body on four wheels: underbody 0.35 m off the floor, wheel arches, mirrors."""
    body = _at(box((5.2, 2.0, 1.5)), (0, 0, 1.10))
    cab = _at(box((1.6, 1.9, 0.7)), (1.6, 0, 2.20))
    wheels = [_at(cylinder(0.38, 0.28, sections=48), (x, y, 0.38), (np.pi / 2, 0, 0))
              for x in (-1.7, 1.7) for y in (-0.95, 0.95)]
    mirrors = [_at(box((0.08, 0.25, 0.18)), (2.3, y, 1.9)) for y in (-1.12, 1.12)]
    return _union([body, cab, *wheels, *mirrors])


def machine():
    """Machine tool-like: base, column, overhanging head, table, cylindrical spindle, cable tray."""
    base = _at(box((2.4, 1.6, 0.5)), (0, 0, 0.25))
    col = _at(box((0.7, 0.9, 2.4)), (-0.8, 0, 1.7))
    head = _at(box((1.5, 0.7, 0.6)), (0.1, 0, 2.6))
    spindle = _at(cylinder(0.15, 0.7, sections=48), (0.6, 0, 2.0))
    table = _at(box((1.0, 1.2, 0.12)), (0.6, 0, 0.9))
    post = _at(box((0.3, 0.3, 0.4)), (0.6, 0, 0.66))
    tray = _at(box((0.1, 1.8, 0.06)), (-1.1, 0, 3.0))
    return _union([base, col, head, spindle, table, post, tray])


def large_frame():
    """Open truss 12 x 3 x 4 m made of 0.2 m members: mostly air, many thin surfaces."""
    m = []
    for x in np.linspace(-6, 6, 5):
        for y in (-1.5, 1.5):
            m.append(_at(box((0.2, 0.2, 4.0)), (x, y, 2.0)))
        m.append(_at(box((0.2, 3.2, 0.2)), (x, 0, 3.9)))
    for y in (-1.5, 1.5):
        for z in (0.1, 3.9):
            m.append(_at(box((12.2, 0.2, 0.2)), (0, y, z)))
    return _union(m)


# name, builder, (x, y), yaw degrees, note
SUITE = [
    ("small_part_centre", small_part, (3.0, -2.0), 25, "0.4 m bracket in open floor"),
    ("small_part_near_wall", small_part, (-37.5, 20.0), 200, "0.4 m bracket 2.5 m from the west wall"),
    ("thin_plate", thin_plate, (-8.0, 10.0), 63, "6 mm sheet on feet"),
    ("channel", channel, (12.0, 8.0), 110, "concave U-channel with ribs"),
    ("duct", duct, (0.0, -14.0), 37, "hollow open duct on saddles"),
    ("vehicle", vehicle, (-15.0, -6.0), 12, "van-sized body on wheels"),
    ("machine_under_hook", machine, (-12.0, 6.0), 80, "machine tool directly under the parked crane hook"),
    ("large_frame", large_frame, (8.0, -4.0), 17, "12 m open truss"),
]


def build(name: str, seed: int = 0):
    row = next(r for r in SUITE if r[0] == name)
    _, fn, (x, y), yaw, note = row
    rng = np.random.default_rng([seed, zlib.crc32(name.encode())])
    dx, dy, dyaw = (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-20, 20)) if seed else (0, 0, 0)
    m = _at(fn(), (x + dx, y + dy, 0), (0, 0, np.radians(yaw + dyaw)))
    m.apply_translation((0, 0, -m.bounds[0][2]))  # rest on the floor
    return m, note


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0, help="0 = nominal poses; other values jitter pose")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    index = []
    for name, *_ in SUITE:
        m, note = build(name, a.seed)
        p = out / f"{name}.stl"
        m.export(p)
        index.append({"name": name, "file": p.name, "note": note, "watertight": bool(m.is_watertight),
                      "area_m2": round(float(m.area), 3), "faces": int(len(m.faces)),
                      "extent_m": [round(float(v), 3) for v in m.extents],
                      "centre_m": [round(float(v), 3) for v in m.bounds.mean(0)]})
        print(f"{name:24s} {m.extents.round(2)} area {m.area:8.2f} m2 watertight={m.is_watertight}")
    (out / "index.json").write_text(json.dumps(index, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
