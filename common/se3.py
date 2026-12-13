"""Minimal SE(3) helpers (numpy, float64). Rotation vectors via scipy."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation as R


def make(rot: np.ndarray, t: np.ndarray) -> np.ndarray:
    T = np.eye(4)
    T[:3, :3] = rot
    T[:3, 3] = t
    return T


def from_xyz_rpy(x, y, z, roll, pitch, yaw) -> np.ndarray:
    return make(R.from_euler("xyz", [roll, pitch, yaw]).as_matrix(), np.array([x, y, z], float))


def from_planar(x: float, y: float, yaw: float, z: float = 0.0) -> np.ndarray:
    return from_xyz_rpy(x, y, z, 0.0, 0.0, yaw)


def inv(T: np.ndarray) -> np.ndarray:
    Ri = T[:3, :3].T
    return make(Ri, -Ri @ T[:3, 3])


def apply(T: np.ndarray, p: np.ndarray) -> np.ndarray:
    p = np.asarray(p, dtype=np.float64)
    return p @ T[:3, :3].T + T[:3, 3]


def exp6(xi: np.ndarray) -> np.ndarray:
    """xi = (rx, ry, rz, tx, ty, tz) -> 4x4 (rotation vector, translation; left-perturbation)."""
    return make(R.from_rotvec(xi[:3]).as_matrix(), np.asarray(xi[3:6], float))


def log6(T: np.ndarray) -> np.ndarray:
    return np.concatenate([R.from_matrix(T[:3, :3]).as_rotvec(), T[:3, 3]])


def yaw_of(T: np.ndarray) -> float:
    return float(np.arctan2(T[1, 0], T[0, 0]))


def angle_between(Ta: np.ndarray, Tb: np.ndarray) -> float:
    """Rotation angle (rad) of Ta^-1 Tb."""
    return float(np.linalg.norm(R.from_matrix(Ta[:3, :3].T @ Tb[:3, :3]).as_rotvec()))
