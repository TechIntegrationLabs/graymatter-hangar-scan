"""Ray-casting world: hangar + object + survey spheres in one Open3D RaycastingScene.

PRIVILEGED: this is the only place (with sim.collision) that holds the object mesh.
Nothing here is ever sent to the controller.

Geometry ids: HANGAR_GID, OBJECT_GID, SPHERE_GID. Sphere k of the target list owns
triangles [k*nf, (k+1)*nf) of the SPHERE_GID mesh.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import open3d as o3d
import trimesh

from common.hangar_map import HANGAR_PATH, sha256_file
from sim.noise import child_rng

HANGAR_GID = 0
OBJECT_GID = 1
SPHERE_GID = 2
SPHERE_RADIUS_M = 0.0725
INVALID_ID = 4294967295


def _tensor(a, dtype):
    return o3d.core.Tensor(np.ascontiguousarray(a, dtype=dtype))


class World:
    def __init__(
        self,
        hangar_mesh: trimesh.Trimesh,
        object_mesh: trimesh.Trimesh | None,
        target_ids: list[str],
        target_surveyed_xyz: np.ndarray,
        survey_sigma_m: float,
        seed: int = 0,
        hangar_sha256: str = "",
    ):
        self.hangar_mesh = hangar_mesh
        self.object_mesh = object_mesh
        self.hangar_sha256 = hangar_sha256
        self.target_ids = list(target_ids)
        surveyed = np.asarray(target_surveyed_xyz, float).reshape(-1, 3)
        rng = child_rng(seed, "survey")
        # truth: surveyed value + survey error (controller only ever knows the surveyed value)
        self.target_true_xyz = surveyed + rng.normal(0.0, survey_sigma_m, surveyed.shape)

        self.scene = o3d.t.geometry.RaycastingScene()
        gid = self.scene.add_triangles(
            _tensor(hangar_mesh.vertices, np.float32), _tensor(hangar_mesh.faces, np.uint32)
        )
        assert gid == HANGAR_GID
        if object_mesh is not None:
            gid = self.scene.add_triangles(
                _tensor(object_mesh.vertices, np.float32), _tensor(object_mesh.faces, np.uint32)
            )
        else:  # keep ids stable: a degenerate far-away triangle
            far = np.array([[1e5, 1e5, 1e5], [1e5 + 1, 1e5, 1e5], [1e5, 1e5 + 1, 1e5]], np.float32)
            gid = self.scene.add_triangles(_tensor(far, np.float32), _tensor([[0, 1, 2]], np.uint32))
        assert gid == OBJECT_GID

        ico = trimesh.creation.icosphere(subdivisions=2, radius=SPHERE_RADIUS_M)
        self.sphere_nf = len(ico.faces)
        nv = len(ico.vertices)
        n = max(len(self.target_true_xyz), 1)
        if len(self.target_true_xyz):
            verts = (ico.vertices[None] + self.target_true_xyz[:, None]).reshape(-1, 3)
            faces = (ico.faces[None] + (np.arange(n) * nv)[:, None, None]).reshape(-1, 3)
        else:
            verts = np.array([[1e5, 1e5, 1e5], [1e5 + 1, 1e5, 1e5], [1e5, 1e5 + 1, 1e5]])
            faces = np.array([[0, 1, 2]])
        gid = self.scene.add_triangles(_tensor(verts, np.float32), _tensor(faces, np.uint32))
        assert gid == SPHERE_GID

    # ------------------------------------------------------------------ construction
    @classmethod
    def load(cls, object_path: str | Path | None, seed: int = 0, hangar_path: Path = HANGAR_PATH):
        from sim.config import load_yaml

        tg = load_yaml("survey_targets.yaml")
        hangar = trimesh.load_mesh(str(hangar_path), process=False)
        obj = trimesh.load_mesh(str(object_path), process=False) if object_path else None
        return cls(
            hangar,
            obj,
            [t["id"] for t in tg["targets"]],
            np.array([t["xyz"] for t in tg["targets"]], float),
            float(tg["survey_sigma_m"]),
            seed=seed,
            hangar_sha256=sha256_file(Path(hangar_path)),
        )

    # ------------------------------------------------------------------ ray casting
    def cast(self, origins: np.ndarray, dirs: np.ndarray, normals: bool = True) -> dict[str, np.ndarray]:
        """origins/dirs: [N,3] (dirs unit). Open3D float32. Returns t (inf = miss), geometry,
        primitive id and the hit primitive's unit normal (for incidence)."""
        rays = np.empty((len(dirs), 6), np.float32)
        rays[:, :3] = origins
        rays[:, 3:] = dirs
        ans = self.scene.cast_rays(o3d.core.Tensor(rays))
        out = {
            "t": ans["t_hit"].numpy(),
            "gid": ans["geometry_ids"].numpy(),
            "pid": ans["primitive_ids"].numpy(),
        }
        if normals:
            out["n"] = ans["primitive_normals"].numpy()
        return out

    def cast_t(self, origins: np.ndarray, dirs: np.ndarray) -> np.ndarray:
        rays = np.empty((len(dirs), 6), np.float32)
        rays[:, :3] = origins
        rays[:, 3:] = dirs
        return self.scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy()
