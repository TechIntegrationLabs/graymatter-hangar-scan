"""AgileX Ranger Mini 3.0 rover carrying a TLS on a 1.60 m mast.

Motion semantics (INTERFACES.md): MoveBase waypoints are in the controller's ESTIMATED
frame. The robot executes the motion relative to its own odometry estimate, so the true
pose is  true_cur * inv(est_cur) * waypoint, plus a per-station error drawn from GMR's
prior (sigma xy 15 mm, yaw 0.2 deg, z 2 mm, roll/pitch 0.02 deg) applied as a ramp along
the path. The estimate after the move is exactly the commanded end pose (dead reckoning);
the truth drifts from it and the drift accumulates station by station.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from common import se3
from sim.collision import CollisionWorld, Hit, UnitProxy
from sim.noise import child_rng
from sim.platforms.base import sweep, trap_table, trap_time, wrap

SAMPLE_DIST_M = 0.1
SAMPLE_YAW_RAD = math.radians(2.0)
MAST_HEIGHT_M = 1.60


@dataclass
class MoveOutcome:
    t: np.ndarray  # (K,) seconds since command start
    X: np.ndarray  # (K,3) true planar x, y, yaw (yaw unwrapped)
    duration: float
    hits: list[Hit] | None
    est_end: np.ndarray


class Rover:
    kind = "rover"

    def __init__(self, unit_id: str, cfg: dict, dock_pose, seed: int, col: CollisionWorld,
                 mast_height: float = MAST_HEIGHT_M):
        self.unit_id = unit_id
        self.mast_height = float(mast_height)
        self.cfg = cfg
        self.seed = seed
        self.col = col
        self.dock = np.asarray(dock_pose, float)
        self.est = self.dock.copy()
        self.true = self.dock.copy()
        self.z = self.roll = self.pitch = 0.0
        self.setup_id = 0
        self.move_count = 0
        self.soc = 1.0  # rover pack
        self.scan_soc = 1.0  # scanner batteries (hot-swapped on the dock)
        self.vmax = float(cfg["max_speed_mps"])
        self.amax = float(cfg["max_accel_mps2"])
        self.yaw_rate = float(cfg["max_yaw_rate_rps"])
        self.runtime_h = float(cfg["runtime_h"])
        self.charge_h = float(cfg["charge_h"])
        od = cfg["odometry_noise"]
        self.sig_xy = float(od["sigma_xy_m"])
        self.sig_z = float(od["sigma_z_m"])
        self.sig_yaw = float(od["sigma_yaw_rad"])
        self.sig_rp = float(od["sigma_roll_pitch_rad"])
        self.proxy: UnitProxy = col.make_rover_proxy(unit_id, self.mast_height)
        self.proxy.set_pose(self.carrier_T())

    # ------------------------------------------------------------------ state
    def state_to_T(self, x: np.ndarray) -> np.ndarray:
        return se3.from_xyz_rpy(x[0], x[1], self.z, self.roll, self.pitch, x[2])

    def carrier_T(self) -> np.ndarray:
        return self.state_to_T(self.true)

    def pose6(self) -> list[float]:
        return [float(self.true[0]), float(self.true[1]), self.z, self.roll, self.pitch, float(self.true[2])]

    def pose_at(self, outcome: MoveOutcome, t: float) -> list[float]:
        x = [float(np.interp(t, outcome.t, outcome.X[:, i])) for i in range(3)]
        return [x[0], x[1], self.z, self.roll, self.pitch, x[2]]

    def tilt_measure(self) -> tuple[float, float]:
        return self.roll, self.pitch

    def sway_rms(self) -> float:
        return 2e-6

    def battery_soc(self) -> float:
        return min(self.soc, self.scan_soc)

    def consume(self, active_s: float = 0.0, scan_s: float = 0.0) -> None:
        self.soc = max(0.0, self.soc - active_s / (self.runtime_h * 3600.0))
        self.scan_soc = max(0.0, self.scan_soc - scan_s / (self.scanner_runtime_h * 3600.0))

    scanner_runtime_h = 4.0  # overwritten by the simulator from sensors.yaml

    # ------------------------------------------------------------------ planning
    def _plan(self, wps: np.ndarray):
        cur = self.est.copy()
        cur[2] = wrap(cur[2])
        est = [cur.copy()]
        times = [0.0]
        tc = 0.0
        for w in wps:
            tgt = np.array([w[0], w[1], cur[2] + wrap(float(w[2]) - cur[2])])
            d = float(math.hypot(tgt[0] - cur[0], tgt[1] - cur[1]))
            dyaw = float(tgt[2] - cur[2])
            t_tr = trap_time(d, self.vmax, self.amax)
            T = max(t_tr, abs(dyaw) / self.yaw_rate)
            if T < 1e-9:
                continue
            n = max(1, math.ceil(d / SAMPLE_DIST_M), math.ceil(abs(dyaw) / SAMPLE_YAW_RAD))
            u = np.arange(1, n + 1) / n
            if d > 1e-9:
                tau, ut = trap_table(d, self.vmax, self.amax)
                ts = tc + T * np.interp(u, ut, tau)
            else:
                ts = tc + T * u
            for ui, ti in zip(u, ts, strict=True):
                est.append(cur + ui * (tgt - cur))
                times.append(float(ti))
            cur = tgt
            tc += T
        return np.array(est), np.array(times)

    # ------------------------------------------------------------------ motion
    def drive(
        self, wps: np.ndarray, others: tuple[UnitProxy, ...], odom_error: bool = True
    ) -> MoveOutcome:
        rng = child_rng(self.seed, "move", self.unit_id, self.move_count)
        self.move_count += 1
        e_xy = rng.normal(0.0, self.sig_xy, 2)
        e_yaw = rng.normal(0.0, self.sig_yaw)
        e_z = rng.normal(0.0, self.sig_z)
        e_rp = rng.normal(0.0, self.sig_rp, 2)
        if not odom_error:
            e_xy[:] = 0.0
            e_yaw = 0.0
            e_z = 0.0
            e_rp[:] = 0.0

        est, times = self._plan(np.asarray(wps, float).reshape(-1, 3))
        est0 = est[0]
        delta = self.true[2] - est0[2]
        c, s = math.cos(delta), math.sin(delta)
        Rm = np.array([[c, -s], [s, c]])
        X = np.empty_like(est)
        X[:, :2] = self.true[:2] + (est[:, :2] - est0[:2]) @ Rm.T
        X[:, 2] = est[:, 2] + delta
        T_total = times[-1]
        f = times / T_total if T_total > 0 else np.ones_like(times)
        cy, sy = np.cos(X[:, 2]), np.sin(X[:, 2])
        X[:, 0] += f * (cy * e_xy[0] - sy * e_xy[1])
        X[:, 1] += f * (sy * e_xy[0] + cy * e_xy[1])
        X[:, 2] += f * e_yaw

        sw = sweep(self.col, self.proxy, others, self.state_to_T, X, times)
        self.setup_id += 1
        if sw.hits is None:
            self.true = X[-1].copy()
            self.est = est[-1].copy()
            self.est[2] = wrap(self.est[2])
            self.z, self.roll, self.pitch = float(e_z), float(e_rp[0]), float(e_rp[1])
            out = MoveOutcome(times, X, float(T_total), None, self.est.copy())
        else:
            k, a = sw.k_prev, sw.alpha
            e_stop = est[k] + a * (est[min(k + 1, len(est) - 1)] - est[k]) if k < len(est) - 1 else est[k]
            self.true = sw.X[-1].copy()
            self.est = e_stop.copy()
            self.est[2] = wrap(self.est[2])
            out = MoveOutcome(sw.t, sw.X, float(sw.t[-1]), sw.hits, self.est.copy())
        self.proxy.set_pose(self.carrier_T())
        return out

    def dock_to(self, others: tuple[UnitProxy, ...]) -> MoveOutcome:
        out = self.drive(self.dock[None, :], others, odom_error=False)
        if out.hits is None:  # docking sensors snap the pose to the dock exactly
            self.true = self.dock.copy()
            self.est = self.dock.copy()
            self.z = self.roll = self.pitch = 0.0
            self.proxy.set_pose(self.carrier_T())
        return out

    def charge_seconds(self) -> float:
        return (1.0 - self.soc) * self.charge_h * 3600.0

    def full_charge(self) -> None:
        self.soc = 1.0
        self.scan_soc = 1.0
