"""Fixed scanner post on a hangar catwalk (config/platforms.yaml, `installed`). PRIVILEGED.

A rigid post bolted to the catwalk deck carries one Leica RTC500. It is mains powered (no battery),
never moves and has no collision proxy, so it cannot touch anything. The surveyed installation
point is only nominal: the true post is off by a small installation error drawn once per unit from
the seed (about 2 mm in position, 0.3 mrad in orientation), so the controller cannot simply trust
the nominal pose and has to resect from the survey spheres like every other station.

The carrier pose is the true mount pose; the scanner is attached to it with the identity mount.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation as Rot

from common import se3
from sim.noise import child_rng


class Fixed:
    kind = "fixed"
    proxy = None  # no collision body: cannot collide with, or be hit by, anything
    setup_id = 0  # the instrument is set up once and never moved

    def __init__(self, unit_id: str, xyz, yaw: float, install: dict, seed: int):
        self.unit_id = unit_id
        self.nominal_xyz = np.asarray(xyz, float)
        self.nominal_yaw = float(yaw)
        rng = child_rng(seed, "fixed", unit_id)
        self.err_xyz = rng.normal(0.0, float(install.get("sigma_xyz_m", 0.002)), 3)
        self.err_rot = rng.normal(0.0, float(install.get("sigma_rot_rad", 0.0003)), 3)
        R = Rot.from_rotvec(self.err_rot).as_matrix() @ Rot.from_euler("z", self.nominal_yaw).as_matrix()
        self._T = se3.make(R, self.nominal_xyz + self.err_xyz)

    # ------------------------------------------------------------------ carrier interface
    def carrier_T(self) -> np.ndarray:
        return self._T

    def pose6(self) -> list[float]:
        roll, pitch, yaw = Rot.from_matrix(self._T[:3, :3]).as_euler("xyz")
        t = self._T[:3, 3]
        return [float(t[0]), float(t[1]), float(t[2]), float(roll), float(pitch), float(yaw)]

    def pose_at(self, outcome, t: float) -> list[float]:
        return self.pose6()

    def tilt_measure(self) -> tuple[float, float]:
        roll, pitch, _ = Rot.from_matrix(self._T[:3, :3]).as_euler("xyz")
        return float(roll), float(pitch)

    def sway_rms(self) -> float:
        return 1e-6  # bolted to the building

    def battery_soc(self) -> float:
        return 1.0  # mains powered

    def consume(self, active_s: float = 0.0, scan_s: float = 0.0) -> None:
        return None

    # ------------------------------------------------------------------ nominal pose (what the survey says)
    def nominal_T(self) -> np.ndarray:
        return se3.from_xyz_rpy(*self.nominal_xyz, 0.0, 0.0, self.nominal_yaw)
