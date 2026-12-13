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

    NEAR_CELL_M = 0.2
    NEAR_MAX_THRESH_M = 0.03

    @cached_property
    def _near_grid(self):
        """Coarse grid of cells that can contain a point within NEAR_MAX_THRESH_M of the hangar."""
        lo = np.asarray(self.mesh.bounds[0], float) - 0.5
        hi = np.asarray(self.mesh.bounds[1], float) + 0.5
        h = self.NEAR_CELL_M
        n = np.ceil((hi - lo) / h).astype(int)
        flag = np.zeros(tuple(n), bool)
        xs, ys = (np.arange(n[0]) + 0.5) * h + lo[0], (np.arange(n[1]) + 0.5) * h + lo[1]
        gx, gy = np.meshgrid(xs, ys, indexing="ij")
        reach = h * np.sqrt(3) / 2 + self.NEAR_MAX_THRESH_M
        for k in range(n[2]):  # one horizontal slab at a time keeps the query small
            c = np.column_stack([gx.ravel(), gy.ravel(), np.full(gx.size, (k + 0.5) * h + lo[2])])
            flag[:, :, k] = (self.distance(c) < reach).reshape(n[0], n[1])
        return lo, n, flag

    def near(self, pts: np.ndarray, thresh) -> np.ndarray:
        """True where a point lies closer than `thresh` (scalar or per point) to the hangar surface.

        Same answer as `distance(pts) < thresh`, but points in open space are settled by a coarse
        grid, so only points close to the building pay for the exact query."""
        pts = np.asarray(pts)
        thresh = np.broadcast_to(np.asarray(thresh, float), (len(pts),))
        if len(pts) == 0:
            return np.zeros(0, bool)
        if float(thresh.max()) > self.NEAR_MAX_THRESH_M:
            return self.distance(pts) < thresh
        lo, n, flag = self._near_grid
        ijk = np.floor((pts - lo) / self.NEAR_CELL_M).astype(np.int64)
        inside = np.all((ijk >= 0) & (ijk < n), axis=1)
        maybe = ~inside
        ii = ijk[inside]
        maybe[inside] = flag[ii[:, 0], ii[:, 1], ii[:, 2]]
        out = np.zeros(len(pts), bool)
        sub = np.nonzero(maybe)[0]
        step = 2_000_000
        for s in range(0, len(sub), step):
            j = sub[s:s + step]
            out[j] = self.distance(pts[j]) < thresh[j]
        return out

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
