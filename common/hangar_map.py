"""The public map: the hangar STL. Controller-safe.

This module opens ONLY `public/hangar.stl` and refuses anything whose SHA-256 is not
the official hangar (allowlist). That makes it impossible to point the controller's map
loader at an object file by mistake.
"""
from __future__ import annotations

import hashlib
from functools import cached_property
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
HANGAR_PATH = REPO / "public" / "hangar.stl"
HANGAR_SHA256 = {"cb89b50e0e96f290c0e971c1e5ae00c18b4b4fd3ed5c4d58014fffac062ab006"}

# Published facts (portal Environment page), metres.
FLOOR_X = (-40.0, 40.0)
FLOOR_Y = (-36.0, 36.0)
EAVES_Z = 24.0
RIDGE_Z = 31.0
CRANE_KEEP_CLEAR_Z = 18.0  # GMR sample planner band
CRANE_RUNWAY_UNDERSIDE_Z = 20.0


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class HangarMap:
    def __init__(self, path: Path = HANGAR_PATH):
        path = Path(path)
        digest = sha256_file(path)
        if digest not in HANGAR_SHA256:
            raise PermissionError(f"refusing to load non-hangar mesh {path.name} ({digest[:12]})")
        import trimesh

        self.path = path
        self.sha256 = digest
        self.mesh = trimesh.load_mesh(path, process=False)

    @cached_property
    def scene(self):
        import open3d as o3d

        sc = o3d.t.geometry.RaycastingScene()
        sc.add_triangles(
            o3d.core.Tensor(np.asarray(self.mesh.vertices, np.float32)),
            o3d.core.Tensor(np.asarray(self.mesh.faces, np.uint32)),
        )
        return sc

    def cast(self, origins: np.ndarray, dirs: np.ndarray) -> np.ndarray:
        """Expected range to the hangar along each ray (inf if none)."""
        import open3d as o3d

        rays = np.hstack([origins, dirs]).astype(np.float32)
        ans = self.scene.cast_rays(o3d.core.Tensor(rays))
        return ans["t_hit"].numpy().astype(np.float64)

    def distance(self, pts: np.ndarray) -> np.ndarray:
        """Unsigned distance from points to the hangar surface."""
        import open3d as o3d

        q = o3d.core.Tensor(np.asarray(pts, np.float32))
        return self.scene.compute_distance(q).numpy().astype(np.float64)
