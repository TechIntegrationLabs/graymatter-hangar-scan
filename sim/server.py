"""Simulator process: ZeroMQ REP loop over the contracts codec.

    python -m sim.server --object <stl> --run <sim_dir> --endpoint tcp://127.0.0.1:5555 \
        --seed 0 [--rovers 1] [--crane 0] [--catwalk 0]

PRIVILEGED. Replies are only the dataclasses in contracts.messages (codec.encode enforces
the forbidden-field denylist). Truth goes to the private logs in --run and nowhere else.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

from common import se3
from contracts import signing
from contracts.messages import (
    CONTRACT_VERSION,
    Ack,
    BatteryState,
    Capture,
    CraneEncoderReading,
    Dock,
    Finish,
    FleetInfo,
    Hello,
    ImuTilt,
    MoveBase,
    MoveCrane,
    OdometryReading,
    PointBatch,
    SafetyEvent,
    ScanTargets,
    TargetObservation,
    TargetScan,
    UnitInfo,
)
from sim.clock import MissionClock
from sim.collision import CollisionWorld, Hit
from sim.config import load_all
from sim.logs import SimLogs
from sim.noise import child_rng
from sim.platforms.crane import Crane
from sim.platforms.fixed import Fixed
from sim.platforms.rover import MAST_HEIGHT_M, Rover
from sim.sensors.tls import TLS, CaptureTooLarge, TLSParams
from sim.world import World

# Charging docks along the walls (x, y, yaw). Order matters: the first N are used, and they
# alternate around the building so that any fleet size starts spread out.
DOCKS = [
    (-36.0, -30.0, 0.0), (36.0, -30.0, math.pi), (-36.0, 30.0, 0.0), (33.0, 30.0, math.pi),
    (0.0, -33.0, math.pi / 2), (0.0, 33.0, -math.pi / 2), (-37.0, 0.0, 0.0), (37.0, 0.0, math.pi),
    (-18.0, -33.0, math.pi / 2), (18.0, 33.0, -math.pi / 2), (18.0, -33.0, math.pi / 2), (-18.0, 33.0, -math.pi / 2),
]  # fmt: skip
CRANE_LIMITS = {"bx": (-38.0, 38.0), "ty": (-34.0, 34.0)}
CRANE_HEAD_SPACING_M = 0.6  # [ASM] distance between scanners in the cluster under the hook (bodies are 0.24 m wide)
CRANE_MAX_Z = 20.0  # [ASM] hook cannot rise into the runway girders


class Simulator:
    def __init__(
        self,
        run_dir: str | Path,
        object_path: str | Path | None = None,
        seed: int = 0,
        rovers: int = 1,
        crane: int = 0,
        world: World | None = None,
        crane_heads: int = 1,
        collision: CollisionWorld | None = None,
        catwalk: int = 0,
    ):
        self.t_wall0 = time.time()
        self.seed = int(seed)
        self.cfg = load_all()
        self.world = world or World.load(object_path, seed=seed)
        self.col = collision or CollisionWorld(self.world.hangar_mesh, self.world.object_mesh)
        self.clock = MissionClock()
        self.key = os.urandom(32)
        self.logs = SimLogs(run_dir, self.key)
        self.chain_hash = signing.GENESIS
        self.next_pid = 0
        self.units: dict[str, Rover | Crane | Fixed] = {}
        self.sensors: dict[str, TLS] = {}
        self.stats = {"captures": 0, "target_scans": 0, "rays": 0, "subrays": 0, "points": 0,
                      "collisions": 0, "cast_wall_s": 0.0}  # fmt: skip
        self.finished = False
        self._tilt_n = 0

        self.arrival: dict[str, float] = {}  # when each carrier last came to rest
        self.sensor_free: dict[str, float] = {}  # when each instrument finished its last job
        self.unit_sensors: dict[str, list[str]] = {}
        plat, sens = self.cfg["platforms"], self.cfg["sensors"]
        rcfg, hcfg = plat["ranger_mini"], plat["hangar_crane"]
        self.unit_info: list[UnitInfo] = []
        n_sensors = 0
        for i in range(min(int(rovers), len(DOCKS))):
            uid = f"rover_{i}"
            mounts = (rcfg.get("sensor_mast") or {}).get("mounts") or [{"height_m": MAST_HEIGHT_M}]
            mnt = mounts[i % len(mounts)]
            u = Rover(uid, rcfg, DOCKS[i], seed, self.col, mast_height=float(mnt["height_m"]))
            u.scanner_runtime_h = float(sens["RTC500"]["power"]["runtime_h"])
            mount = se3.from_xyz_rpy(0.0, 0.0, u.mast_height, 0, 0, 0)
            self._add_unit(u, "RTC500", {f"tls_{n_sensors}": mount}, rcfg["product"], DOCKS[i])
            # the part of the dome hidden by the rover's own deck returns nothing
            self.sensors[f"tls_{n_sensors}"].el_floor = math.radians(float(mnt.get("el_floor_deg", -60.0)))
            n_sensors += 1
        for j in range(int(crane)):
            uid = f"crane_{j}"
            # one inverted scanner per head, side by side on a short frame under the hook block
            heads = max(1, min(int(crane_heads), 4))
            offs = [(h - (heads - 1) / 2.0) * CRANE_HEAD_SPACING_M for h in range(heads)]
            u = Crane(uid, hcfg, float(sens["RTC700"]["sim"]["sway_residual_m"]), seed, self.col, head_offsets_y=offs)
            mounts = {f"tls_{n_sensors + h}": se3.from_xyz_rpy(0.0, o, 0.0, math.pi, 0.0, 0.0)
                      for h, o in enumerate(offs)}
            start = tuple(float(v) for v in u.est)
            self._add_unit(u, "RTC700", mounts, hcfg["product"], start)
            n_sensors += heads
        inst = (plat.get("installed") or {}).get("catwalk_scanner") or {}
        mounts_cfg = inst.get("mounts") or []
        for k in range(max(0, min(int(catwalk), len(mounts_cfg)))):
            mc = mounts_cfg[k]
            u = Fixed(f"fixed_{k}", mc["xyz"], float(mc.get("yaw_rad", 0.0)), inst.get("install_error") or {}, seed)
            self._add_unit(u, "RTC500", {f"tls_{n_sensors}": np.eye(4)}, "Catwalk post", [float(v) for v in mc["xyz"]])
            n_sensors += 1
        for uid, u in self.units.items():
            self.logs.timeline({"ev": "init", "t": 0.0, "unit": uid, "kind": u.kind, "pose": u.pose6(),
                                "mast_z": float(getattr(u, "mast_height", 0.0))})

    def _add_unit(self, unit, sensor_key, mounts: dict, carrier_product, start_est):
        scfg = self.cfg["sensors"][sensor_key]
        self.units[unit.unit_id] = unit
        self.clock.add_unit(unit.unit_id)
        self.arrival[unit.unit_id] = 0.0
        self.unit_sensors[unit.unit_id] = list(mounts)
        for sensor_id, mount in mounts.items():
            self.sensors[sensor_id] = TLS(
                sensor_id, unit, TLSParams.from_cfg(scfg), self.world, mount, self.seed
            )
            self.sensor_free[sensor_id] = 0.0
        n = len(mounts)
        self.unit_info.append(
            UnitInfo(
                unit_id=unit.unit_id,
                kind=unit.kind,
                product=f"{carrier_product} + {f'{n} x ' if n > 1 else ''}{scfg['product']}",
                sensor_ids=list(mounts),
                sensor_mounts={sid: [float(v) for v in mnt.reshape(-1)] for sid, mnt in mounts.items()},
                start_estimate=[float(v) for v in start_est],
            )
        )

    # Instruments on one carrier work side by side: each starts when it is free and the carrier
    # has arrived, and the carrier's clock is the latest end. With one instrument this is the
    # plain "advance the unit's clock" rule.
    def _instrument_start(self, tls) -> float:
        uid = tls.unit.unit_id
        if len(self.unit_sensors[uid]) <= 1:
            return self.clock.now(uid)
        return max(self.sensor_free[tls.sensor_id], self.arrival[uid])

    def _instrument_end(self, tls, t0: float, dur: float) -> float:
        t1 = float(t0) + float(dur)
        self.sensor_free[tls.sensor_id] = t1
        self.clock.reach(tls.unit.unit_id, t1)
        return t1

    # ------------------------------------------------------------------ helpers
    def _others(self, uid: str):
        return tuple(u.proxy for k, u in self.units.items() if k != uid and u.proxy is not None)

    def _battery(self, uid: str, t: float, charging: bool = False) -> BatteryState:
        return BatteryState(uid, t, float(self.units[uid].battery_soc()), charging)

    def _ack(self, ok: bool, uid: str | None = None, message: str = "", **kw) -> Ack:
        t = self.clock.now(uid) if uid in self.units else self.clock.mission_time()
        return Ack(ok=ok, t=t, mission_time=self.clock.mission_time(), message=message, **kw)

    def _tilt(self, sensor_id: str, t: float) -> ImuTilt:
        tls = self.sensors[sensor_id]
        rng = child_rng(self.seed, "tilt", sensor_id, self._tilt_n)
        self._tilt_n += 1
        roll, pitch = tls.unit.tilt_measure()
        n = rng.normal(0.0, tls.p.tilt_sigma, 2)
        return ImuTilt(sensor_id, t, float(roll + n[0]), float(pitch + n[1]), float(tls.unit.sway_rms()))

    def _log_collision(self, uid: str, t: float, hits: list[Hit]) -> SafetyEvent:
        h = max(hits, key=lambda x: x.depth)
        rec = {
            "t": t, "unit": uid, "part": h.part, "other": h.other,
            "position": list(h.pos), "penetration": h.depth,
            "all": [{"part": x.part, "other": x.other} for x in hits],
        }  # fmt: skip
        self.logs.collision(rec)
        self.logs.timeline({"ev": "collision", **rec})
        self.stats["collisions"] += 1
        return SafetyEvent(uid, t, "bump", "bumper contact, motion stopped")

    # ------------------------------------------------------------------ handlers
    def handle(self, msg):
        try:
            if isinstance(msg, Hello):
                return FleetInfo(CONTRACT_VERSION, self.unit_info, self.world.hangar_sha256)
            if isinstance(msg, MoveBase):
                return self._move_base(msg)
            if isinstance(msg, MoveCrane):
                return self._move_crane(msg)
            if isinstance(msg, ScanTargets):
                return self._scan_targets(msg)
            if isinstance(msg, Capture):
                return self._capture(msg)
            if isinstance(msg, Dock):
                return self._dock(msg)
            if isinstance(msg, Finish):
                self.finish()
                return self._ack(True, message="finished")
            return self._ack(False, message=f"unsupported request {type(msg).__name__}")
        except Exception as e:  # never kill the mission loop; never echo internals
            self.logs.timeline({"ev": "error", "t": self.clock.mission_time(), "error": repr(e)})
            return self._ack(False, message=f"command failed: {type(e).__name__}")

    def _drive_common(self, uid: str, drive) -> tuple[Ack, object, float]:
        u = self.units[uid]
        t0 = self.clock.now(uid)
        self.logs.timeline({"ev": "move_start", "t": t0, "unit": uid, "pose": u.pose6()})
        out = drive(u)
        dur = out.duration
        u.consume(active_s=dur)
        t1 = self.clock.advance(uid, dur)
        self.arrival[uid] = t1
        self.logs.span(uid, t0, t1, lambda dt: u.pose_at(out, dt))
        self.logs.timeline({"ev": "move_end", "t": t1, "unit": uid, "pose": u.pose6()})
        safety = [self._log_collision(uid, t1, out.hits)] if out.hits else []
        return self._ack(
            not out.hits, uid,
            "stopped on contact" if out.hits else "",
            safety=safety, battery=[self._battery(uid, t1)],
        ), out, t1  # fmt: skip

    def _move_base(self, cmd: MoveBase) -> Ack:
        u = self.units.get(cmd.unit_id)
        if not isinstance(u, Rover):
            return self._ack(False, message="unknown rover")
        if u.battery_soc() <= 0.0:
            return self._ack(False, cmd.unit_id, "battery depleted")
        wps = np.asarray(cmd.waypoints, float).reshape(-1, 3)
        if not np.all(np.isfinite(wps)) or len(wps) == 0 or len(wps) > 5000:
            return self._ack(False, cmd.unit_id, "invalid waypoints")
        ack, out, t1 = self._drive_common(cmd.unit_id, lambda r: r.drive(wps, self._others(cmd.unit_id)))
        ack.odometry = [OdometryReading(cmd.unit_id, t1, [float(v) for v in out.est_end])]
        return ack

    def _move_crane(self, cmd: MoveCrane) -> Ack:
        u = self.units.get(cmd.unit_id)
        if not isinstance(u, Crane):
            return self._ack(False, message="unknown crane")
        tgt = np.array([cmd.bridge_x, cmd.trolley_y, cmd.head_z], float)
        lo_z = u.head_min_z
        if not np.all(np.isfinite(tgt)) or not (
            CRANE_LIMITS["bx"][0] <= tgt[0] <= CRANE_LIMITS["bx"][1]
            and CRANE_LIMITS["ty"][0] <= tgt[1] <= CRANE_LIMITS["ty"][1]
            and lo_z <= tgt[2] <= min(CRANE_MAX_Z, u.head_max_z) + 1e-6
        ):
            return self._ack(False, cmd.unit_id, "target outside crane envelope")
        ack, out, t1 = self._drive_common(cmd.unit_id, lambda c: c.drive(tgt, self._others(cmd.unit_id)))
        e = out.est_end
        ack.crane = [CraneEncoderReading(cmd.unit_id, t1, float(e[0]), float(e[1]), float(e[2]))]
        return ack

    def _dock(self, cmd: Dock) -> Ack:
        u = self.units.get(cmd.unit_id)
        if not isinstance(u, Rover):
            return self._ack(False, message="unknown rover")
        ack, out, t1 = self._drive_common(cmd.unit_id, lambda r: r.dock_to(self._others(cmd.unit_id)))
        ack.odometry = [OdometryReading(cmd.unit_id, t1, [float(v) for v in out.est_end])]
        if out.hits:
            return ack
        uid = cmd.unit_id
        charge_s = u.charge_seconds()
        t_end = self.clock.advance(uid, charge_s)
        u.full_charge()
        self.logs.span(uid, t1, t_end, lambda dt: u.pose6())
        self.logs.timeline({"ev": "dock", "t": t_end, "unit": uid, "charge_s": charge_s, "pose": u.pose6()})
        ack.t, ack.mission_time = t_end, self.clock.mission_time()
        ack.battery = [self._battery(uid, t_end)]
        return ack

    def _scan_targets(self, cmd: ScanTargets) -> TargetScan | Ack:
        tls = self.sensors.get(cmd.sensor_id)
        if tls is None:
            return self._ack(False, message="unknown sensor")
        uid = tls.unit.unit_id
        if tls.unit.battery_soc() <= 0.0:
            return self._ack(False, uid, "battery depleted")
        t0 = self._instrument_start(tls)
        T = tls.true_pose()
        obs = tls.scan_targets()
        wanted = set(cmd.target_ids or ())
        if wanted:  # aimed scan: only the requested targets are looked at, seen or not
            obs = [o for o in obs if o[0] in wanted]
        dur = tls.targets_duration(len(wanted) if wanted else len(obs), tls.settle_due())
        tls.last_scanned_setup = tls.unit.setup_id
        tls.unit.consume(active_s=dur, scan_s=dur)
        t1 = self._instrument_end(tls, t0, dur)
        self.stats["target_scans"] += 1
        self.logs.gt_pose({"t": t0, "unit": uid, "sensor": tls.sensor_id, "kind": "targets",
                           "T_world_sensor": T.reshape(-1).tolist(), "n_obs": len(obs)})  # fmt: skip
        self.logs.span(uid, t0, t1, lambda dt: tls.unit.pose6())
        self.logs.timeline({"ev": "targets", "t0": t0, "t1": t1, "unit": uid, "sensor": tls.sensor_id,
                            "n": len(obs)})  # fmt: skip
        return TargetScan(
            tls.sensor_id, t1, [TargetObservation(i, c, v) for i, c, v in obs], self._tilt(tls.sensor_id, t1)
        )

    def _capture(self, cmd: Capture) -> PointBatch | Ack:
        tls = self.sensors.get(cmd.sensor_id)
        if tls is None:
            return self._ack(False, message="unknown sensor")
        uid = tls.unit.unit_id
        if tls.unit.battery_soc() <= 0.0:
            return self._ack(False, uid, "battery depleted")
        vals = (cmd.az_min, cmd.az_max, cmd.el_min, cmd.el_max, cmd.step)
        if not all(math.isfinite(v) for v in vals):
            return self._ack(False, uid, "non-finite capture window")
        if cmd.step < tls.p.min_step * (1 - 1e-6):  # the instrument has no finer setting than this
            return self._ack(False, uid, f"step {cmd.step:.6f} rad is finer than the scanner's finest setting")
        t0 = self._instrument_start(tls)
        T = tls.true_pose()
        w0 = time.time()
        try:
            res = tls.capture(*vals)
        except (CaptureTooLarge, ValueError) as e:
            return self._ack(False, uid, str(e))
        self.stats["cast_wall_s"] += time.time() - w0
        n = len(res.xyz)
        cols = tls.charged_columns(cmd.az_min, cmd.az_max, cmd.step, res.n_cols)
        dur = tls.duration(cols, cmd.step, n, tls.settle_due())
        tls.last_scanned_setup = tls.unit.setup_id
        tls.unit.consume(active_s=dur, scan_s=dur)
        t1 = self._instrument_end(tls, t0, dur)
        pid, prev = self.next_pid, self.chain_hash
        self.next_pid += 1
        digest = signing.payload_digest(pid, tls.sensor_id, t1, res.xyz)
        mac = signing.sign(self.key, prev, digest)
        self.chain_hash = signing.link_hash(prev, digest)
        self.logs.packet(pid, tls.sensor_id, t1, res.xyz, prev, mac)
        self.stats["captures"] += 1
        self.stats["rays"] += res.n_rays
        self.stats["subrays"] += res.n_subrays
        self.stats["points"] += n
        self.logs.gt_pose({"t": t0, "t_end": t1, "unit": uid, "sensor": tls.sensor_id, "kind": "capture",
                           "packet_id": pid, "T_world_sensor": T.reshape(-1).tolist()})  # fmt: skip
        self.logs.span(uid, t0, t1, lambda dt: tls.unit.pose6())
        self.logs.timeline({"ev": "capture", "t0": t0, "t1": t1, "unit": uid, "sensor": tls.sensor_id,
                            "packet_id": pid, "az": list(res.az), "el": list(res.el), "step": cmd.step,
                            "n_points": n, "origin": [float(v) for v in T[:3, 3]]})  # fmt: skip
        return PointBatch(
            packet_id=pid, prev_hash=prev, hmac=mac, sensor_id=tls.sensor_id, t=t1,
            xyz=res.xyz, quality=res.quality, mixed=res.mixed,
            az=res.az, el=res.el, step=float(cmd.step), tilt=self._tilt(tls.sensor_id, t1),
        )  # fmt: skip

    # ------------------------------------------------------------------ shutdown
    def finish(self) -> None:
        if self.finished:
            return
        self.finished = True
        rep = {
            "mission_time_s": self.clock.mission_time(),
            "per_unit_time_s": self.clock.per_unit(),
            "collisions": self.stats["collisions"],
            "captures": self.stats["captures"],
            "target_scans": self.stats["target_scans"],
            "rays_cast": self.stats["rays"],
            "subrays_cast": self.stats["subrays"],
            "points_returned": self.stats["points"],
            "capture_cast_wall_s": self.stats["cast_wall_s"],
            "wall_time_s": time.time() - self.t_wall0,
            "seed": self.seed,
            "units": list(self.units),
            "battery_soc": {k: float(u.battery_soc()) for k, u in self.units.items()},
        }
        self.logs.close(rep)


def serve(sim: Simulator, endpoint: str, idle_timeout_s: float = 6 * 3600.0) -> None:
    from common.transport import Server

    srv = Server(endpoint)
    last = time.time()
    try:
        while not sim.finished:
            if not srv.sock.poll(1000):
                if time.time() - last > idle_timeout_s:
                    break
                continue
            last = time.time()
            try:
                msg = srv.recv()
                reply = sim.handle(msg)
            except Exception as e:
                mt = sim.clock.mission_time()
                reply = Ack(False, mt, mt, message=type(e).__name__)
            srv.send(reply)
    finally:
        sim.finish()
        srv.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sim.server")
    ap.add_argument("--object", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--endpoint", default="tcp://127.0.0.1:5555")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--rovers", type=int, default=1)
    ap.add_argument("--crane", type=int, default=0)
    ap.add_argument("--crane-heads", type=int, default=1, help="scanners under the crane hook (1 to 4)")
    ap.add_argument("--catwalk", type=int, default=0, help="fixed scanners on the hangar catwalks (0 to 6)")
    ap.add_argument("--idle-timeout", type=float, default=6 * 3600.0)
    a = ap.parse_args(argv)
    sim = Simulator(a.run, a.object, a.seed, a.rovers, a.crane, crane_heads=a.crane_heads, catwalk=a.catwalk)
    serve(sim, a.endpoint, a.idle_timeout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
