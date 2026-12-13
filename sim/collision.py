"""Rule 17 collision checking with python-fcl. PRIVILEGED (holds the object BVH).

Proxies (carrier frame; rover x forward, z up):
  rover base box 0.72 x 0.50 x 0.35 (z 0.105..0.455), mast cylinder r=0.06 (z 0.455..1.45),
  scanner cylinder r=0.12 h=0.36 centred at z=1.60. Wheel-floor contact is ignored (the
  box starts 0.105 m above the floor).
"""
from __future__ import annotations

from dataclasses import dataclass

import fcl
import numpy as np

from common import se3


def _bvh(mesh) -> fcl.BVHModel:
    v = np.ascontiguousarray(mesh.vertices, dtype=np.float64)
    f = np.ascontiguousarray(mesh.faces, dtype=np.int32)
    m = fcl.BVHModel()
    m.beginModel(len(f), len(v))
    m.addSubModel(v, f)
    m.endModel()
    return m


def _off(x=0.0, y=0.0, z=0.0) -> np.ndarray:
    return se3.make(np.eye(3), np.array([x, y, z], float))


def rover_parts(mast_height: float = 1.60):
    """Base box, mast from the deck (z 0.455) to the scanner mount, scanner body around the optical centre."""
    mast_len = max(mast_height - 0.145 - 0.455, 0.02)
    return (
        ("base", lambda: fcl.Box(0.72, 0.50, 0.35), _off(0, 0, 0.105 + 0.175)),
        ("mast", lambda: fcl.Cylinder(0.06, mast_len), _off(0, 0, 0.455 + mast_len / 2)),
        ("scanner", lambda: fcl.Cylinder(0.12, 0.36), _off(0, 0, mast_height)),
    )


ROVER_PARTS = rover_parts(1.60)
# Crane head: rigid frame on the hook block, scanner hanging below the origin.
CRANE_PARTS = (
    ("scanner", lambda: fcl.Cylinder(0.12, 0.36), _off(0, 0, 0.0)),
    ("head", lambda: fcl.Cylinder(0.30, 0.60), _off(0, 0, 0.45)),
)


def crane_parts(head_offsets_y=(0.0,)):
    """Hook frame with one scanner per offset along the spreader beam (carrier y axis)."""
    offs = [float(o) for o in head_offsets_y]
    if len(offs) <= 1:
        return CRANE_PARTS
    span = max(offs) - min(offs) + 0.3
    parts = [(f"scanner_{i}", lambda: fcl.Cylinder(0.12, 0.36), _off(0, o, 0.0)) for i, o in enumerate(offs)]
    parts.append(("beam", lambda: fcl.Box(0.20, span, 0.20), _off(0, 0.5 * (max(offs) + min(offs)), 0.28)))
    parts.append(("head", lambda: fcl.Cylinder(0.30, 0.60), _off(0, 0, 0.45)))
    return tuple(parts)


@dataclass
class Hit:
    part: str  # e.g. "rover_0/scanner"
    other: str  # "object" | "hangar" | "rover_1"
    depth: float
    pos: tuple[float, float, float]


class UnitProxy:
    def __init__(self, unit_id: str, parts, check_hangar: bool = True):
        self.unit_id = unit_id
        self.check_hangar = check_hangar
        self.names = [p[0] for p in parts]
        self.offsets = [p[2] for p in parts]
        self.objs = [fcl.CollisionObject(p[1](), fcl.Transform()) for p in parts]

    def set_pose(self, T: np.ndarray) -> None:
        for off, obj in zip(self.offsets, self.objs, strict=True):
            M = T @ off
            obj.setTransform(fcl.Transform(M[:3, :3], M[:3, 3]))


class CollisionWorld:
    def __init__(self, hangar_mesh, object_mesh):
        self.static: dict[str, fcl.CollisionObject] = {
            "hangar": fcl.CollisionObject(_bvh(hangar_mesh), fcl.Transform())
        }
        if object_mesh is not None:
            self.static["object"] = fcl.CollisionObject(_bvh(object_mesh), fcl.Transform())
        self._req = fcl.CollisionRequest(num_max_contacts=1, enable_contact=True)

    def make_rover_proxy(self, unit_id: str, mast_height: float = 1.60) -> UnitProxy:
        return UnitProxy(unit_id, rover_parts(mast_height))

    def make_crane_proxy(self, unit_id: str, head_offsets_y=(0.0,)) -> UnitProxy:
        # crane runs on its own rails inside the hangar structure: hangar mesh is not checked
        return UnitProxy(unit_id, crane_parts(head_offsets_y), check_hangar=False)

    def _pair(self, a, b) -> tuple[float, tuple] | None:
        res = fcl.CollisionResult()
        if fcl.collide(a, b, self._req, res) > 0 and res.contacts:
            c = res.contacts[0]
            return abs(float(c.penetration_depth)), tuple(float(v) for v in c.pos)
        return None

    def hits(self, proxy: UnitProxy, others: tuple[UnitProxy, ...] = ()) -> list[Hit]:
        out: list[Hit] = []
        for name, obj in zip(proxy.names, proxy.objs, strict=True):
            label = f"{proxy.unit_id}/{name}"
            for oname, ob in self.static.items():
                if oname == "hangar" and not proxy.check_hangar:
                    continue
                r = self._pair(obj, ob)
                if r:
                    out.append(Hit(label, oname, r[0], r[1]))
            for o in others:
                for oo in o.objs:
                    r = self._pair(obj, oo)
                    if r:
                        out.append(Hit(label, o.unit_id, r[0], r[1]))
                        break
        return out
