"""Hangar overhead crane carrying an inverted RTC700 on the hook block (phase 2, minimal).

State (bridge_x, trolley_y, head_z) is the controller-visible encoder reading; the true head
is the commanded position plus GMR's per-pass encoder prior (xy 5 mm, z 3 mm, heading 1 deg,
roll/pitch 0.2 deg). A residual sway draw (sway_residual_m) is applied once per setup.
The three axes move simultaneously with trapezoid profiles (duration = slowest axis).
Collision: head proxy vs the object and rovers only (the crane rides its own rails inside
the hangar structure, so the hangar mesh is not checked).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from common import se3
from sim.collision import CollisionWorld, Hit, UnitProxy
from sim.noise import child_rng
from sim.platforms.base import sweep, trap_time

SAMPLE_DIST_M = 0.1


@dataclass
class CraneOutcome:
    t: np.ndarray
    X: np.ndarray  # (K,3)
    duration: float
    hits: list[Hit] | None
    est_end: np.ndarray


class Crane:
    kind = "crane"

    def __init__(self, unit_id: str, cfg: dict, sway_sigma_m: float, seed: int, col: CollisionWorld,
                 head_offsets_y=(0.0,)):
        self.unit_id = unit_id
        self.cfg = cfg
        self.seed = seed
        self.col = col
        s = cfg["initial_state"]
        # state z is the scanner optical centre, which hangs below the hook-block underside
        self.head_max_z = float(s["hook_z"]) - float(cfg.get("sensor_head_drop_m", 0.0))
        self.est = np.array([s["bridge_x"], s["trolley_y"], self.head_max_z], float)
        self.true = self.est.copy()
        self.heading = self.roll = self.pitch = 0.0
        self.sway = np.zeros(2)
        self.sway_sigma = sway_sigma_m
        self.setup_id = 0
        self.move_count = 0
        self.v = np.array([cfg["bridge_speed_mps"], cfg["trolley_speed_mps"], cfg["hoist_speed_mps"]], float)
        self.a = float(cfg["accel_mps2"])
        self.head_min_z = float(cfg["head_min_z"])
        en = cfg["encoder_noise"]
        self.sig_xy, self.sig_z = float(en["sigma_xy_m"]), float(en["sigma_z_m"])
        self.sig_rp, self.sig_head = float(en["sigma_roll_pitch_rad"]), float(en["sigma_heading_rad"])
        self.proxy: UnitProxy = col.make_crane_proxy(unit_id, head_offsets_y)
        self.proxy.set_pose(self.carrier_T())

    def state_to_T(self, x: np.ndarray) -> np.ndarray:
        return se3.from_xyz_rpy(
            x[0] + self.sway[0], x[1] + self.sway[1], x[2], self.roll, self.pitch, self.heading
        )

    def carrier_T(self) -> np.ndarray:
        return self.state_to_T(self.true)

    def pose6(self) -> list[float]:
        T = self.carrier_T()
        return [float(T[0, 3]), float(T[1, 3]), float(T[2, 3]), self.roll, self.pitch, self.heading]

    def pose_at(self, outcome: CraneOutcome, t: float) -> list[float]:
        x = [float(np.interp(t, outcome.t, outcome.X[:, i])) for i in range(3)]
        return [x[0], x[1], x[2], self.roll, self.pitch, self.heading]

    def tilt_measure(self) -> tuple[float, float]:
        return self.roll, self.pitch

    def sway_rms(self) -> float:
        return 1e-4

    def battery_soc(self) -> float:
        return 1.0

    def consume(self, active_s: float = 0.0, scan_s: float = 0.0) -> None:  # festoon power
        return None

    def drive(self, target, others: tuple[UnitProxy, ...]) -> CraneOutcome:
        rng = child_rng(self.seed, "crane", self.unit_id, self.move_count)
        self.move_count += 1
        e_xy = rng.normal(0.0, self.sig_xy, 2)
        e_z = rng.normal(0.0, self.sig_z)
        e_head = rng.normal(0.0, self.sig_head)
        e_rp = rng.normal(0.0, self.sig_rp, 2)
        sway = rng.normal(0.0, self.sway_sigma, 2)
        tgt = np.asarray(target, float)
        d = tgt - self.est
        T = max([trap_time(abs(di), vi, self.a) for di, vi in zip(d, self.v, strict=True)] + [0.0])
        dist = float(np.linalg.norm(d))
        n = max(1, math.ceil(dist / SAMPLE_DIST_M))
        u = np.arange(0, n + 1) / n
        est = self.est + u[:, None] * d
        times = u * T
        shift = self.true - self.est
        err = np.array([e_xy[0], e_xy[1], e_z])
        X = est + shift + u[:, None] * (err - shift)  # ramps from current truth to cmd + new error
        sw = sweep(self.col, self.proxy, others, self.state_to_T, X, times)
        self.setup_id += 1
        self.sway = sway
        if sw.hits is None:
            self.true = X[-1].copy()
            self.est = est[-1].copy()
            self.heading, self.roll, self.pitch = float(e_head), float(e_rp[0]), float(e_rp[1])
            out = CraneOutcome(times, X, float(T), None, self.est.copy())
        else:
            k = sw.k_prev
            self.true = sw.X[-1].copy()
            self.est = est[k] + sw.alpha * (est[min(k + 1, len(est) - 1)] - est[k])
            out = CraneOutcome(sw.t, sw.X, float(sw.t[-1]), sw.hits, self.est.copy())
        self.proxy.set_pose(self.carrier_T())
        return out
