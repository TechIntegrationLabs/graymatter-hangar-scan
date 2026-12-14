"""Autonomous mission: discover the unknown object, plan views, scan, export.

Everything here works from measurements only:
  * station poses come from resecting surveyed targets (never from odometry or ground truth);
  * the object is found by differencing our scans against the public hangar map;
  * planning uses a surfel model and an occupancy grid built from our own points;
  * output points are raw measurements transformed by the resected station pose.

Mission stages
  1. Hello, resect at the start pose, coarse dome scan.
  2. Discovery tour: a few coarse domes from stations around the hangar until the
     foreground clusters are persistent (seen from >= 2 stations).
  3. NBV rounds: candidate stations on standoff rings around under-sampled surfels,
     lazy-greedy batch selection on gain per mission-second, 2-opt route, A* paths on
     sensed free space; at each station resect, then capture range-binned windows.
  4. Stop when the best gain per minute falls below the threshold for N rounds or the
     time budget runs out; export, reports, Finish.

Several units (rovers, the overhead crane) work at the same time. Each has its own mission
clock in the simulator, so the scheduler always advances the unit whose clock is lowest:
a unit never plans with information another unit will only acquire later.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml
from scipy.ndimage import binary_dilation, distance_transform_edt, label
from scipy.spatial import cKDTree

from common import se3
from common.hangar_map import FLOOR_X, FLOOR_Y, HangarMap
from contracts import messages as m
from controller.discovery.foreground import extract_foreground
from controller.discovery.roi import RoiAccumulator
from controller.fusion.export import DEFAULTS as EXPORT_DEFAULTS
from controller.fusion.export import best_per_voxel, near_hangar
from controller.fusion.store import RawPointStore
from controller.localization.station import StationPose, localize_station
from controller.planning import nbv
from controller.planning.path import Z_LOW, Grid2D, path_length
from controller.planning.surfels import SurfelModel, _pack, _vox_keys, grid_for

REPO = Path(__file__).resolve().parents[1]
EL_FLOOR = float(np.radians(-60.0))  # lowest elevation of the RTC dome when nothing is in the way
ANGULAR_SIGMA = 4.85e-5 * 1.5  # RTC 10" x realism factor (config/sensors.yaml)
MAX_RAYS_PER_CAPTURE = 2.0e7  # instrument accepts up to 25 M rays per request
CRANE_CLEARANCE_M = 1.5  # head above anything we have measured below it


def _load_yaml(name: str) -> dict:
    return yaml.safe_load((REPO / "config" / name).read_text())


def _crane_max_z() -> float:
    """Highest scanner position: hook fully raised, scanner hanging below it (config/platforms.yaml)."""
    hc = _load_yaml("platforms.yaml")["platforms"]["hangar_crane"]
    return float(hc["initial_state"]["hook_z"]) - float(hc.get("sensor_head_drop_m", 0.0))


CRANE_MAX_Z = _crane_max_z()
CRANE_ENVELOPE = ((-38.0, 38.0), (-34.0, 34.0), (6.0, CRANE_MAX_Z))


def load_survey() -> dict:
    cfg = _load_yaml("survey_targets.yaml")
    sig = float(cfg.get("survey_sigma_m", 0.0005))
    return {str(t["id"]): (np.asarray(t["xyz"], float), sig) for t in cfg["targets"]}


# --------------------------------------------------------------------------- SE(2) helpers
def planar_of(T: np.ndarray) -> np.ndarray:
    return np.array([T[0, 3], T[1, 3], se3.yaw_of(T)])


def se2_compose(a, b):
    c, s = np.cos(a[2]), np.sin(a[2])
    return np.array([a[0] + c * b[0] - s * b[1], a[1] + s * b[0] + c * b[1], a[2] + b[2]])


def se2_inv(a):
    c, s = np.cos(a[2]), np.sin(a[2])
    return np.array([-c * a[0] - s * a[1], s * a[0] - c * a[1], -a[2]])


@dataclass
class StationRecord:
    unit: str
    sensor: str
    t: float
    T_world_sensor: list
    sigma_pos_m: float
    sigma_rot_rad: float
    targets_used: int
    rms_m: float
    captures: list = field(default_factory=list)
    purpose: str = "nbv"
    pose: StationPose | None = None


class Mission:
    def __init__(self, client, out_dir: Path, cfg: dict | None = None, log=print):
        self.c = client
        self.out = Path(out_dir)
        self.out.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg or _load_yaml("mission.yaml")
        self.profile = os.environ.get("HANGAR_PROFILE") or "full"
        for section, values in (self.cfg.get("profiles", {}).get(self.profile) or {}).items():
            self.cfg.setdefault(section, {}).update(values)
        over = os.environ.get("HANGAR_CFG_OVERRIDES")  # JSON, merged per section (used for A/B runs)
        if over:
            for section, values in json.loads(over).items():
                if isinstance(values, dict):
                    self.cfg.setdefault(section, {}).update(values)
                else:
                    self.cfg[section] = values
        self.log = log
        self.map = HangarMap()
        self.survey = load_survey()
        self.sensor_cfg = _load_yaml("sensors.yaml")["sensors"]
        self.platform_cfg = _load_yaml("platforms.yaml")
        self.plan_f = open(self.out / "plan.jsonl", "w")
        self.stations: list[StationRecord] = []
        self.safety: list[dict] = []
        self.mission_time = 0.0
        self.clock: dict[str, float] = {}
        self.wall0 = time.time()
        sw = self.cfg.get("sweep", {})
        self.s_target = float(os.environ.get("HANGAR_TARGET_SPACING_M") or sw.get("target_spacing_m", 0.0025))
        cell = float(os.environ.get("HANGAR_COVERAGE_CELL_M") or sw.get("coverage_cell_m", 0.0025))
        self.surfels = SurfelModel(voxel=0.15, s_target=self.s_target, grid=grid_for(0.15, cell))
        self.grid = Grid2D(res=0.1)
        self.explore_skip: list[np.ndarray] = []  # exploration places that could not be reached
        self.grid.mark_static_from_hangar(self.map)
        self.roi_acc = RoiAccumulator.from_config(self.cfg)
        self.roi_result = None
        self.roi = {"lo": [0, 0, 0], "hi": [0, 0, 0], "n_clusters": 0, "persistent": False}
        self.target_xyz = np.array([v[0] for v in self.survey.values()])
        self._store = None
        self.queue: dict[str, list[nbv.Candidate]] = {}
        self.last_path: dict[str, tuple[float, np.ndarray]] = {}  # rover -> (arrival time, waypoints)
        self.tour = [(-30, -26), (0, -30), (30, -26), (34, 0), (30, 26), (0, 30), (-30, 26), (-34, 0)]
        self.discovery_stations = 0
        self.export_cfg = {**EXPORT_DEFAULTS, **self.cfg.get("export", {})}
        self.sigma_keep = float(self.export_cfg["max_predicted_sigma_m"])
        self.roi_keep_margin = float(self.cfg.get("discovery", {}).get("roi_keep_margin_m", 1.0))
        self.points_received = 0
        self.points_stored = 0
        self.budget_s = float(os.environ.get("HANGAR_MISSION_BUDGET_S") or self.cfg.get("mission_budget_s", 4 * 3600))

    # ------------------------------------------------------------------ plumbing
    def emit(self, kind: str, **kw):
        kw["kind"] = kind
        kw.setdefault("t", self.clock.get(kw.get("unit"), self.mission_time))
        self.plan_f.write(json.dumps(kw, default=_jsonable) + "\n")
        self.plan_f.flush()

    def call(self, msg):
        unit = getattr(msg, "unit_id", None) or self.unit_of_sensor.get(getattr(msg, "sensor_id", None))
        r = self.c.call(msg)
        if isinstance(r, m.Ack):
            self.mission_time = max(self.mission_time, r.mission_time)
            if unit is not None:
                self.clock[unit] = max(self.clock[unit], float(r.t))
            for o in r.odometry:
                self.odo[o.unit_id] = np.asarray(o.pose_estimate, float)
            for cr in r.crane:
                self.est[cr.unit_id] = np.array([cr.bridge_x, cr.trolley_y, cr.head_z], float)
            for b in r.battery:
                self.soc[b.unit_id] = b.soc
            for s in r.safety:
                ev = {"unit": s.unit_id, "t": s.t, "event": s.kind, "message": s.message}
                self.safety.append(ev)
                self.emit("safety", **ev)
                self.log(f"[safety] {ev}")
        elif hasattr(r, "t"):
            self.mission_time = max(self.mission_time, float(r.t))
            if unit is not None:
                self.clock[unit] = max(self.clock[unit], float(r.t))
        return r

    @property
    def store(self):
        if self._store is None:
            self._store = RawPointStore(self.out)
        return self._store

    # ------------------------------------------------------------------ fleet
    def hello(self):
        fi = self.c.call(m.Hello())
        self.fleet = fi
        self.kind = {u.unit_id: u.kind for u in fi.units}
        self.mount = {s: np.asarray(v, float).reshape(4, 4) for u in fi.units for s, v in u.sensor_mounts.items()}
        self.sensor_of = {u.unit_id: u.sensor_ids[0] for u in fi.units if u.sensor_ids}
        self.sensors_of = {u.unit_id: list(u.sensor_ids) for u in fi.units}  # a crane may carry several heads
        # the crane head must clear what is below every scanner on its beam
        spread = max((abs(float(self.mount[s][1, 3])) for u in fi.units if u.kind == "crane" for s in u.sensor_ids),
                     default=0.0)
        self.hm_dilate = 5 + 2 * int(np.ceil(spread))
        self.unit_of_sensor = {s: u.unit_id for u in fi.units for s in u.sensor_ids}
        self.sensor_index = {s: i for i, s in enumerate(sorted(self.mount))}
        self.odo = {u.unit_id: np.asarray(u.start_estimate, float) for u in fi.units}
        self.est = {u.unit_id: np.asarray(u.start_estimate, float) for u in fi.units}
        self.soc = {u.unit_id: 1.0 for u in fi.units}
        self.clock = {u.unit_id: 0.0 for u in fi.units}
        self.finest = {}
        for u in fi.units:
            step = 0.0003
            for key, sc in self.sensor_cfg.items():
                if key in u.product:
                    step = float(sc["resolution"]["finest_step_rad"])
            self.finest[u.unit_id] = step
        # Rover scanner mountings (config/platforms.yaml): the usable dome of each mounting and
        # whether the rover is low enough to plan with the low obstacle layer.
        plat = self.platform_cfg.get("platforms", self.platform_cfg)
        mounts = ((plat.get("ranger_mini") or {}).get("sensor_mast") or {}).get("mounts") or []
        self.el_floor, self.low = {}, {}
        for u in fi.units:
            if u.kind != "rover" or not u.sensor_ids:
                continue
            h = float(self.mount[u.sensor_ids[0]][2, 3])
            near = min(mounts, key=lambda mm: abs(float(mm["height_m"]) - h), default=None)
            self.el_floor[u.unit_id] = np.radians(float(near.get("el_floor_deg", -60.0))) if near else EL_FLOOR
            self.low[u.unit_id] = h + 0.18 + 0.35 < Z_LOW
        self.emit("fleet", units=[{"unit": u.unit_id, "kind": u.kind, "product": u.product,
                                   "sensors": u.sensor_ids} for u in fi.units])
        self.log(f"fleet: {[(u.unit_id, self.finest[u.unit_id]) for u in fi.units]} contract {fi.contract_version}")

    # ------------------------------------------------------------------ station
    def localize(self, unit: str, sensor: str | None = None) -> tuple[bool, StationRecord | None]:
        sensor = sensor or self.sensor_of[unit]
        loc = self.cfg.get("localization", {})
        if str(loc.get("pose_source", "resection")) == "odometry":
            return self.localize_odometry(unit, sensor)
        ids = self.pick_targets(unit)
        prior = loc.get("range_offset_prior_m", 0.0012) if bool(loc.get("estimate_range_offset", True)) else None
        ts = self.call(m.ScanTargets(sensor_id=sensor, target_ids=ids))
        res = localize_station(ts, self.survey, range_offset_prior_m=prior)
        if ids and (not res.ok or len(res.used) < int(loc.get("aimed_min_used", 12))
                    or res.sigma_pos > float(loc.get("aimed_max_sigma_pos_m", 0.0006))):
            self.emit("resection_retry", unit=unit, aimed=len(ids), seen=len(ts.observations),
                      used=len(res.used), ok=bool(res.ok), sigma_pos_m=float(res.sigma_pos) if res.ok else None)
            ts = self.call(m.ScanTargets(sensor_id=sensor))  # fall back to the full search
            res = localize_station(ts, self.survey, range_offset_prior_m=prior)
        if not res.ok:
            n = len(ts.observations)
            self.log(f"[resect] {unit} failed: {res.message} ({n} targets)")
            self.emit("resection_failed", unit=unit, targets=n, message=res.message)
            return False, None
        res.sensor_id = sensor
        rec = StationRecord(unit=unit, sensor=sensor, t=self.clock[unit], T_world_sensor=res.T_world_sensor.tolist(),
                            sigma_pos_m=res.sigma_pos, sigma_rot_rad=res.sigma_rot,
                            targets_used=len(res.used), rms_m=res.rms, pose=res)
        self.stations.append(rec)
        if self.kind[unit] == "rover":
            T_wc = res.T_world_sensor @ se3.inv(self.mount[sensor])
            self.est[unit] = planar_of(T_wc)
        self.emit("station", unit=unit, sensor=sensor, T=rec.T_world_sensor, sigma_pos_m=rec.sigma_pos_m,
                  sigma_rot_rad=rec.sigma_rot_rad, targets=rec.targets_used, rms_m=rec.rms_m,
                  range_offset_m=res.range_offset, sigma_range_offset_m=res.sigma_range_offset)
        return True, rec

    def localize_odometry(self, unit: str, sensor: str) -> tuple[bool, StationRecord | None]:
        """Comparison mode (localization.pose_source: odometry): what a naive system would do.

        The station pose is the unit's own dead-reckoning (rover odometry, crane encoders) composed
        with the nominal mount. No survey sphere is scanned and nothing is resected, so the drift
        of the carrier goes straight into the points. The claimed sigmas are the fixed
        `odometry_sigma_*` values (a naive system believes its pose), not a measured quality."""
        loc = self.cfg.get("localization", {})
        if self.kind[unit] == "rover":
            o = np.asarray(self.odo[unit], float)
            T_carrier = se3.from_xyz_rpy(o[0], o[1], 0.0, 0.0, 0.0, o[2])
        else:
            e = np.asarray(self.est[unit], float)
            T_carrier = se3.from_xyz_rpy(e[0], e[1], e[2], 0.0, 0.0, 0.0)
        T = T_carrier @ self.mount[sensor]
        s_pos = float(loc.get("odometry_sigma_pos_m", 0.001))
        s_rot = float(loc.get("odometry_sigma_rot_rad", 1e-4))
        cov = np.diag([s_rot**2] * 3 + [s_pos**2] * 3)
        res = StationPose(T, cov, True, [], 0.0, "odometry", sensor)
        rec = StationRecord(unit=unit, sensor=sensor, t=self.clock[unit], T_world_sensor=T.tolist(),
                            sigma_pos_m=res.sigma_pos, sigma_rot_rad=res.sigma_rot, targets_used=0, rms_m=0.0,
                            pose=res)
        self.stations.append(rec)
        self.emit("station", unit=unit, sensor=sensor, T=rec.T_world_sensor, sigma_pos_m=rec.sigma_pos_m,
                  sigma_rot_rad=rec.sigma_rot_rad, targets=0, rms_m=0.0, range_offset_m=0.0,
                  sigma_range_offset_m=0.0, pose_source="odometry")
        return True, rec

    def pick_targets(self, unit: str) -> list[str]:
        """Survey targets to aim at from where this unit believes it is: per azimuth sector the
        nearest one at each mounting height, so the set surrounds the instrument and spans height."""
        loc = self.cfg.get("localization", {})
        if not bool(loc.get("aimed_targets", True)):
            return []
        e = np.asarray(self.est[unit], float)
        if self.kind[unit] == "rover":
            o = np.array([e[0], e[1], float(self.mount[self.sensor_of[unit]][2, 3])])
        else:
            o = e[:3]
        ids = list(self.survey)
        d = self.target_xyz - o
        r = np.linalg.norm(d, axis=1)
        sector = np.floor((np.arctan2(d[:, 1], d[:, 0]) + np.pi) / (2 * np.pi) * int(loc.get("aimed_sectors", 8)))
        level = np.round(self.target_xyz[:, 2])
        per_bin = int(loc.get("aimed_per_bin", 2))
        # Spheres hidden behind what has been measured so far are not worth aiming at. This matters
        # for more than time: next to a large object the visible spheres are all on one side, and
        # then the range constant and the position along that axis cannot be told apart. Spheres
        # seen over or under the object on the far side are what separates them.
        seen = np.ones(len(ids), bool)
        if len(self.surfels.occupancy_points()):
            seen = self._occlusion().visible(o, self.target_xyz, stop_short=0.35)
            if seen.sum() < 2 * int(loc.get("aimed_min_used", 12)):
                seen[:] = True
        taken: dict[tuple, int] = {}
        out = []
        for i in np.argsort(r):  # nearest first: a sphere's centre noise grows with range
            if seen[i] and 1.0 < r[i] < float(loc.get("aimed_max_range_m", 60.0)):
                key = (int(sector[i]), float(level[i]))
                if taken.get(key, 0) < per_bin:
                    taken[key] = taken.get(key, 0) + 1
                    out.append(ids[int(i)])
        return out

    def capture_all(self, rec: StationRecord, window, purpose: str):
        """Capture a window, split in azimuth so that no request exceeds the instrument's ray cap."""
        az0, az1, el0, el1, step = window
        el0, el1 = max(el0, self.el_floor.get(rec.unit, EL_FLOOR)), min(el1, np.radians(90.0))
        if el1 <= el0 or az1 <= az0:
            return
        rows = max((el1 - el0) / step, 1.0)
        n = int(np.ceil((az1 - az0) / step * rows / MAX_RAYS_PER_CAPTURE))
        edges = np.linspace(az0, az1, max(n, 1) + 1)
        for a, b in zip(edges[:-1], edges[1:]):
            out = self.capture(rec, (float(a), float(b), el0, el1, step), purpose)
            if out is not None and len(out[1]):
                yield out

    def capture(self, rec: StationRecord, window, purpose: str):
        az0, az1, el0, el1, step = window
        pb = self.call(m.Capture(sensor_id=rec.sensor, az_min=float(az0), az_max=float(az1), el_min=float(el0),
                                 el_max=float(el1), step=float(step)))
        if not isinstance(pb, m.PointBatch):
            self.log(f"[capture] refused: {getattr(pb, 'message', pb)}")
            return None
        T = np.asarray(rec.T_world_sensor)
        n = len(pb.xyz)
        rec.captures.append({"packet_id": pb.packet_id, "n": n, "window": list(window), "purpose": purpose})
        self.emit("capture", unit=rec.unit, sensor=rec.sensor, packet_id=pb.packet_id, n=n, window=list(window),
                  purpose=purpose)
        if n == 0:
            return pb, np.zeros((0, 3)), np.zeros(0)
        xyz = pb.xyz.astype(np.float64)
        rng = np.linalg.norm(xyz, axis=1)
        b = rec.pose.range_offset  # this setup's range constant, estimated from the spheres
        world = se3.apply(T, xyz * (1.0 - b / np.maximum(rng, 1e-9))[:, None] if b else xyz)
        sigma = np.sqrt(pb.quality.astype(float) ** 2 + rec.sigma_pos_m**2 + (rec.sigma_rot_rad * rng) ** 2
                        + (ANGULAR_SIGMA * rng) ** 2 + rec.pose.sigma_range_offset**2)
        sigma[pb.mixed.astype(bool)] = np.inf
        # keep for export only what can ever be exported (the packet itself stays whole in the
        # simulator's signed log; rows keep their original index for provenance)
        keep = sigma <= self.sigma_keep
        if purpose == "detail" and self.roi.get("n_clusters", 0):
            lo = np.asarray(self.roi["lo"]) - self.roi_keep_margin
            hi = np.asarray(self.roi["hi"]) + self.roi_keep_margin
            keep &= np.all((world >= lo) & (world <= hi), axis=1)
        # ... and nothing the export would drop for being indistinguishable from the building,
        # and only the best measurement per export cell of this packet
        idx = np.nonzero(keep)[0]
        if len(idx):
            idx = idx[~near_hangar(self.map, world[idx], sigma[idx], self.export_cfg)]
            cv = float(self.export_cfg.get("capture_voxel_m", self.export_cfg["voxel_m"]))
            idx = idx[best_per_voxel(world[idx], sigma[idx], cv)]
            keep = np.zeros(n, bool)
            keep[idx] = True
        self.points_received += n
        self.points_stored += int(keep.sum())
        self.store.add(pb, rec.pose, self.sensor_index[rec.sensor], keep=keep)
        return pb, world, sigma

    def update_maps(self, rec: StationRecord, world: np.ndarray, sigma: np.ndarray):
        """Free-space evidence for ground paths from one capture."""
        ok = np.isfinite(sigma)
        if self.kind[rec.unit] == "rover":
            self.grid.mark_observed_rays(np.asarray(rec.T_world_sensor)[:2, 3], world[ok])
        else:  # looking down: a floor return means the floor cell itself was seen
            floor = ok & (np.abs(world[:, 2]) < 0.03)
            self.grid.mark_observed(world[floor, :2])

    # ------------------------------------------------------------------ discovery
    def discovery_scan(self, rec: StationRecord, step: float, win: tuple | None = None):
        """Coarse scan that finds what is not hangar. Whole dome by default; `win` limits it."""
        look_around = win is not None
        win = win or (-np.pi, np.pi, np.radians(-60.0), np.radians(90.0), step)
        sid = len(self.stations) - 1
        for pb, world, sigma in self.capture_all(rec, win, "discovery"):
            self.update_maps(rec, world, sigma)
            fg = extract_foreground(pb, rec.pose, self.map, target_xyz=self.target_xyz,
                                    margin_m=float(self.cfg["discovery"].get("foreground_margin_m", 0.08)))
            mask = fg.fg_mask | fg.floor_mask
            pts = fg.world[mask].astype(np.float64)
            self.roi_acc.add(sid, pts)
            self.log(f"[discovery] {rec.unit} station {sid + 1}: {len(world)} returns, {len(pts)} foreground")
            if len(pts):
                self.grid.mark_points(pts, z_max=2.1)
            solid = fg.fg_mask  # the planning model starts from range-test foreground only
            if solid.any():
                self.surfels.add_points(fg.world[solid].astype(np.float64),
                                        sensor_origin=np.asarray(rec.T_world_sensor)[:3, 3], sigma=sigma[solid])
        if not look_around:
            self.discovery_stations += 1
        self.update_roi()

    # ------------------------------------------------------------------ exploration
    def _reachable_free(self, unit: str, radius: float = 1.6) -> np.ndarray:
        """Cells where this rover may stand and that it can drive to from where it is now."""
        inflate = 0.44 + float(self.cfg["sweep"].get("clearance_m", 0.35))
        free = self.grid.free_mask(inflate, low=self.low.get(unit, False)) & ~self.other_rovers_mask(unit, radius)
        k0 = self.grid.ij(np.asarray(self.est[unit][:2])[None])[0]
        reach = free.copy()
        reach[max(k0[0] - 2, 0):k0[0] + 3, max(k0[1] - 2, 0):k0[1] + 3] = True  # as in drive()
        lab, _ = label(reach)
        return free & (lab == lab[k0[0], k0[1]])

    def explore_candidate(self, unit: str) -> nbv.Candidate | None:
        """A standing place beside a part of the object no rover has stood next to yet.

        The planning model only holds surface that was measured, so a side nobody has looked at
        asks for nothing. The ring at a fixed distance around the object's footprint is therefore
        walked first: every ring point must end up within `rho` of a rover station. `rho` grows
        with the footprint, so a small part gets four close views and an aircraft a station every
        few metres of outline at most."""
        sw = self.cfg["sweep"]
        occ = self.surfels.occupancy_points()
        if len(occ) == 0:
            return None
        g = self.grid
        foot = np.zeros((g.nx, g.ny), bool)
        k = g.ij(occ[:, :2])
        foot[k[:, 0], k[:, 1]] = True
        foot = binary_dilation(foot, iterations=max(1, int(round(0.5 * self.surfels.voxel / g.res))))
        standoff = float(sw.get("explore_standoff_m", 2.5))
        ring = np.abs(distance_transform_edt(~foot) * g.res - standoff) <= g.res
        ij = np.argwhere(ring)
        if len(ij) == 0:
            return None
        xy = g.xy(ij)
        r_eq = float(np.sqrt(foot.sum() * g.res**2 / np.pi))
        rho = float(np.clip(0.6 * (r_eq + standoff), standoff, float(sw.get("explore_max_gap_m", 9.0))))
        seen = [np.asarray(r.T_world_sensor)[:2, 3] for r in self.stations if self.kind[r.unit] == "rover"]
        seen += [np.asarray(c.xyz[:2]) for u, q in self.queue.items() if u != unit for c in q if c.explore]
        seen += self.explore_skip
        todo = np.ones(len(xy), bool)
        if seen:
            todo = cKDTree(np.array(seen)).query(xy)[0] > rho
        free = self._reachable_free(unit)
        ok = todo & free[ij[:, 0], ij[:, 1]]
        if not ok.any():
            return None
        cand_xy = xy[ok]
        p = cand_xy[int(np.argmin(np.linalg.norm(cand_xy - self.est[unit][:2], axis=1)))]
        mast = float(self.mount[self.sensor_of[unit]][2, 3])
        return nbv.Candidate(xyz=np.array([p[0], p[1], mast]), carrier="rover", base=(p[0], p[1], 0.0), explore=True)

    def under_candidate(self, unit: str) -> nbv.Candidate | None:
        """A standing place underneath a raised part of the object that no low rover has looked up
        from yet.

        A belly a rover can drive under is seen only at a grazing angle from beside it, so the
        planning model holds little of it and asks for nothing there. A rover with the low mount
        therefore walks the covered floor: every reachable cell with measured surface overhead
        must end up within `explore_under_gap_m` of a low rover's station under that cover."""
        sw = self.cfg["sweep"]
        if not self.low.get(unit, False) or not sw.get("explore_under", True):
            return None
        mast = float(self.mount[self.sensor_of[unit]][2, 3])
        occ = self.surfels.occupancy_points()
        if len(occ) == 0:
            return None
        over = occ[(occ[:, 2] > Z_LOW) & (occ[:, 2] < mast + float(sw.get("explore_under_max_m", 4.0)))]
        if len(over) == 0:
            return None
        g = self.grid
        cover = np.zeros((g.nx, g.ny), bool)
        k = g.ij(over[:, :2])
        cover[k[:, 0], k[:, 1]] = True
        # surfel centres are a voxel apart, the grid is finer: close the gaps in both directions
        cover = binary_dilation(cover, iterations=max(2, int(round(self.surfels.voxel / g.res))))
        ij = np.argwhere(cover & self._reachable_free(unit))
        if len(ij) == 0:
            return None
        xy = g.xy(ij)
        seen = []
        for r in self.stations:
            if self.low.get(r.unit, False):
                p = np.asarray(r.T_world_sensor)[:2, 3]
                kk = g.ij(p[None])[0]
                if cover[kk[0], kk[1]]:
                    seen.append(p)
        seen += [np.asarray(c.xyz[:2]) for u, q in self.queue.items() if u != unit for c in q if c.explore]
        seen += self.explore_skip
        todo = np.ones(len(xy), bool)
        if seen:
            todo = cKDTree(np.array(seen)).query(xy)[0] > float(sw.get("explore_under_gap_m", 3.5))
        if not todo.any():
            return None
        cand_xy = xy[todo]
        p = cand_xy[int(np.argmin(np.linalg.norm(cand_xy - self.est[unit][:2], axis=1)))]
        return nbv.Candidate(xyz=np.array([p[0], p[1], mast]), carrier="rover", base=(p[0], p[1], 0.0), explore=True)

    def look_around(self, rec: StationRecord):
        """Coarse scan of the object's neighbourhood from an exploration station, so that the
        sides seen from here enter the planning model."""
        sw = self.cfg["sweep"]
        T = np.asarray(rec.T_world_sensor)
        o = T[:3, 3]
        occ = self.surfels.occupancy_points()
        if len(occ) == 0:
            return
        d = np.linalg.norm(occ - o, axis=1)
        near = occ[d < max(12.0, float(d.min()) + 3.0)]
        m = 0.6  # the unseen part is next to the seen part: pad the known shape
        pts = np.vstack([near + np.array(s) * m for s in
                         ((0, 0, 0), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))])
        ps = se3.apply(se3.inv(T), pts)
        rs = np.maximum(np.linalg.norm(ps, axis=1), 1e-6)
        az = np.arctan2(ps[:, 1], ps[:, 0])
        el = np.arcsin(np.clip(ps[:, 2] / rs, -1, 1))
        a = np.sort(az)
        gaps = np.diff(np.concatenate([a, [a[0] + 2 * np.pi]]))
        j = int(np.argmax(gaps))
        if gaps[j] < np.radians(20.0):
            az0, az1 = -np.pi, np.pi
        else:
            az0 = a[(j + 1) % len(a)]
            az1 = az0 + (2 * np.pi - gaps[j])
        step = float(sw.get("explore_step_rad", 0.002))
        self.discovery_scan(rec, step, win=(float(az0), float(az1), float(el.min()), float(el.max()), step))

    def roi_window(self, rec: StationRecord, pad_m: float = 0.3) -> tuple[float, float, float, float] | None:
        """(az0, az1, el0, el1) in the sensor frame that covers the region of interest from this station."""
        lo, hi = np.asarray(self.roi["lo"], float) - pad_m, np.asarray(self.roi["hi"], float) + pad_m
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        ps = se3.apply(se3.inv(np.asarray(rec.T_world_sensor)), corners)
        rs = np.linalg.norm(ps, axis=1)
        if rs.min() < 1.0:
            return None
        az = np.arctan2(ps[:, 1], ps[:, 0])
        el = np.arcsin(np.clip(ps[:, 2] / rs, -1, 1))
        a = np.sort(az)
        gaps = np.diff(np.concatenate([a, [a[0] + 2 * np.pi]]))
        j = int(np.argmax(gaps))
        az0 = a[(j + 1) % len(a)]
        az1 = az0 + (2 * np.pi - gaps[j])
        pad = 0.002
        el0, el1 = max(float(el.min()) - pad, EL_FLOOR), min(float(el.max()) + pad, np.radians(90.0))
        return float(az0 - pad), float(az1 + pad), el0, el1

    def update_roi(self):
        r = self.roi_acc.compute()
        self.roi_result = r if r.ok else None
        roi = {"lo": r.aabb_min.tolist(), "hi": r.aabb_max.tolist(), "n_clusters": int(r.n_clusters),
               "persistent": bool(r.ok and self.roi_acc.n_stations >= 2), "message": r.message}
        if roi != self.roi:
            self.emit("roi", lo=roi["lo"], hi=roi["hi"], clusters=roi["n_clusters"])
        self.roi = roi
        return roi

    # ------------------------------------------------------------------ motion: rover
    def drive(self, unit: str, goal_xy: np.ndarray, yaw: float | None = None) -> bool:
        inflate = 0.44 + float(self.cfg["sweep"].get("clearance_m", 0.35))
        low = self.low.get(unit, False)
        free = self.grid.free_mask(inflate, low=low) & ~self.other_rovers_mask(unit)
        start = self.est[unit][:2]
        k0 = self.grid.ij(np.asarray(start)[None])[0]
        free[max(k0[0] - 2, 0):k0[0] + 3, max(k0[1] - 2, 0):k0[1] + 3] = True  # never trapped at the start cell
        wp = self.grid.astar(start, goal_xy, free, self.grid.clearance(low))
        if wp is None:
            self.emit("path_failed", unit=unit, goal=list(map(float, goal_xy)))
            return False
        yaw = float(self.est[unit][2] if yaw is None else yaw)
        world_wp = np.column_stack([wp, np.full(len(wp), yaw)])
        world_wp[0] = self.est[unit]
        # command in the robot's odometry frame: odo = (odo o est^-1) o world
        corr = se2_compose(self.odo[unit], se2_inv(self.est[unit]))
        cmd = np.array([se2_compose(corr, w) for w in world_wp[1:]])
        self.emit("path", unit=unit, waypoints=world_wp.tolist(), length_m=path_length(wp))
        ack = self.call(m.MoveBase(unit_id=unit, waypoints=cmd))
        self.est[unit] = se2_compose(se2_inv(corr), self.odo[unit])
        self.last_path[unit] = (self.clock[unit], np.asarray(world_wp)[:, :2])
        if not ack.ok or any(s.kind in ("bump", "blocked") for s in ack.safety):
            k = self.grid.ij(np.asarray(goal_xy)[None])[0]
            self.grid.block(max(k[0] - 3, 0), k[0] + 4, max(k[1] - 3, 0), k[1] + 4)
            return False
        if self.soc.get(unit, 1.0) < float(self.cfg.get("battery_dock_soc", 0.15)):
            self.call(m.Dock(unit_id=unit))
            self.est[unit] = self.odo[unit].copy()
        return True

    def other_rovers_mask(self, unit: str, radius: float = 1.3) -> np.ndarray:
        """Grid cells this rover must stay out of because of the other rovers: where each one
        stands, the corridor of its last drive if it may still be on it at this rover's clock,
        and where it is heading next."""
        g = self.grid
        pts = []
        for other, kind in self.kind.items():
            if other == unit or kind != "rover":
                continue
            pts.append(np.asarray(self.est[other][:2], float)[None])
            lp = self.last_path.get(other)
            if lp is not None and lp[0] > self.clock[unit]:
                w = lp[1]
                seg = [w[i] + np.linspace(0, 1, max(2, int(np.linalg.norm(w[i + 1] - w[i]) / 0.3) + 1))[:, None]
                       * (w[i + 1] - w[i]) for i in range(len(w) - 1)]
                if seg:
                    pts.append(np.vstack(seg))
            for cand in self.queue.get(other, [])[:1]:
                pts.append(np.asarray(cand.xyz[:2], float)[None])
        mask = np.zeros(g.static.shape, bool)
        if not pts:
            return mask

        k = g.ij(np.vstack(pts))
        mask[k[:, 0], k[:, 1]] = True
        n = int(np.ceil(radius / g.res))
        yy, xx = np.ogrid[-n:n + 1, -n:n + 1]
        return binary_dilation(mask, structure=(xx * xx + yy * yy) <= n * n)

    # ------------------------------------------------------------------ motion: crane
    def height_map(self):
        """Max measured height per 1 m floor cell, dilated by 2 m (what the crane head must clear)."""
        from scipy.ndimage import maximum_filter

        nx, ny = int(FLOOR_X[1] - FLOOR_X[0]), int(FLOOR_Y[1] - FLOOR_Y[0])
        hm = np.zeros((nx, ny))
        pts = self.surfels.occupancy_points()
        if len(pts):
            i = np.clip((pts[:, 0] - FLOOR_X[0]).astype(int), 0, nx - 1)
            j = np.clip((pts[:, 1] - FLOOR_Y[0]).astype(int), 0, ny - 1)
            np.maximum.at(hm, (i, j), pts[:, 2] + self.surfels.voxel)
        return maximum_filter(hm, size=self.hm_dilate)

    @staticmethod
    def _hm_at(hm: np.ndarray, xy: np.ndarray) -> np.ndarray:
        xy = np.atleast_2d(xy)
        i = np.clip((xy[:, 0] - FLOOR_X[0]).astype(int), 0, hm.shape[0] - 1)
        j = np.clip((xy[:, 1] - FLOOR_Y[0]).astype(int), 0, hm.shape[1] - 1)
        return hm[i, j]

    def crane_go(self, unit: str, target) -> bool:
        cur = np.asarray(self.est[unit], float)
        tgt = np.asarray(target, float)
        hm = self.height_map()
        n = max(2, int(np.hypot(*(tgt[:2] - cur[:2])) / 0.5) + 1)
        seg = cur[None, :2] + np.linspace(0, 1, n)[:, None] * (tgt[:2] - cur[:2])[None]
        top = float(self._hm_at(hm, seg).max())
        z_travel = min(max(cur[2], tgt[2], top + CRANE_CLEARANCE_M + 0.5), CRANE_MAX_Z)
        legs = []
        if z_travel > cur[2] + 0.02:
            legs.append((cur[0], cur[1], z_travel))
        if np.hypot(*(tgt[:2] - cur[:2])) > 0.02:
            legs.append((tgt[0], tgt[1], z_travel))
        if abs(tgt[2] - z_travel) > 0.02:
            legs.append((tgt[0], tgt[1], tgt[2]))
        self.emit("crane_path", unit=unit, legs=[list(map(float, cur))] + [list(map(float, g)) for g in legs])
        for g in legs:
            ack = self.call(m.MoveCrane(unit_id=unit, bridge_x=float(g[0]), trolley_y=float(g[1]), head_z=float(g[2])))
            if not ack.ok or any(s.kind in ("bump", "blocked") for s in ack.safety):
                self.log(f"[crane] move refused or stopped: {ack.message}")
                return False
        return True

    def crane_travel_time(self, pos, cand) -> float:
        hc = self.platform_cfg.get("platforms", self.platform_cfg).get("hangar_crane", {})
        vx, vy, vz = hc.get("bridge_speed_mps", 0.5), hc.get("trolley_speed_mps", 0.33), hc.get("hoist_speed_mps", 0.08)
        d = np.abs(np.asarray(cand.xyz, float) - np.asarray(pos, float))
        return float(max(d[0] / vx, d[1] / vy) + d[2] / vz)

    # ------------------------------------------------------------------ NBV candidates
    def _need(self, unit: str | None = None):
        kind = 1 if unit is not None and self.kind[unit] == "crane" else 0
        c, nrm, area, frac, valid = self.surfels.arrays()
        done = float(self.cfg["sweep"].get("surfel_done_fraction", 0.85))
        tries = int(self.cfg["sweep"].get("surfel_max_tries", 3))
        return c, nrm, area, frac, valid, valid & (frac < done) & self.surfels.worth_trying(tries, kind)

    def _occlusion(self):
        return nbv.OcclusionScene(self.map.mesh.vertices, self.map.mesh.faces, self.surfels.occupancy_points(),
                                  self.surfels.voxel)

    def rover_candidates(self, unit: str) -> list[nbv.Candidate]:
        c, nrm, area, frac, valid, need = self._need(unit)
        if not need.any():
            return []
        mast = float(self.mount[self.sensor_of[unit]][2, 3])
        sw = self.cfg["sweep"]
        lo, hi = sw.get("standoff_m", [2.0, 7.0])
        pts = c[need]
        nh = nrm[need][:, :2]
        nlen = np.linalg.norm(nh, axis=1)
        key = np.floor(pts[:, :2] / 2.0).astype(int)
        _, first = np.unique(key, axis=0, return_index=True)
        seeds = []
        for i in first:
            p = pts[i]
            seeds.append(p[:2].copy())  # directly underneath / beside (works under wings and bellies)
            dirs = [nh[i] / nlen[i]] if nlen[i] > 0.3 else []
            dirs += [np.array([np.cos(a), np.sin(a)]) for a in np.linspace(0, 2 * np.pi, 6, endpoint=False)]
            for d in dirs:
                for s in (lo, 0.5 * (lo + hi), hi):
                    seeds.append(p[:2] + d * (s + max(0.0, 0.3 * (p[2] - mast))))
        seeds = np.array(seeds)
        inside = (seeds[:, 0] > FLOOR_X[0] + 1) & (seeds[:, 0] < FLOOR_X[1] - 1) & \
                 (seeds[:, 1] > FLOOR_Y[0] + 1) & (seeds[:, 1] < FLOOR_Y[1] - 1)
        seeds = seeds[inside]
        free = self.grid.free_mask(0.44 + float(sw.get("clearance_m", 0.35)), low=self.low.get(unit, False)) \
            & ~self.other_rovers_mask(unit, 1.6)
        # only standing places this rover can actually drive to: the free region it is in now
        k0 = self.grid.ij(np.asarray(self.est[unit][:2])[None])[0]
        reach = free.copy()
        reach[max(k0[0] - 2, 0):k0[0] + 3, max(k0[1] - 2, 0):k0[1] + 3] = True  # as in drive()
        lab, _ = label(reach)
        free &= lab == lab[k0[0], k0[1]]
        k = self.grid.ij(seeds)
        seeds = seeds[free[k[:, 0], k[:, 1]]]
        if len(seeds) == 0:
            return []
        key = np.floor(seeds / 0.75).astype(int)
        _, first = np.unique(key, axis=0, return_index=True)
        seeds = seeds[first]
        rng = np.random.default_rng(len(self.stations))
        if len(seeds) > 400:
            seeds = seeds[rng.choice(len(seeds), 400, replace=False)]
        occ = self._occlusion()
        out = []
        for s in seeds:
            cand = nbv.Candidate(xyz=np.array([s[0], s[1], mast]), carrier="rover", base=(s[0], s[1], 0.0))
            nbv.evaluate_candidate(cand, c, nrm, need, occ, self.s_target, voxel=self.surfels.voxel,
                                   max_inc_deg=float(sw.get("max_incidence_deg", 70)), finest_step=self.finest[unit],
                                   el_floor=self.el_floor.get(unit, EL_FLOOR))
            if len(cand.visible):
                out.append(cand)
        return out

    def crane_candidates(self, unit: str) -> list[nbv.Candidate]:
        c, nrm, area, frac, valid, need = self._need(unit)
        sel = need & ((nrm[:, 2] > 0.15) | (c[:, 2] > 3.0))
        if not sel.any():
            return []
        sw = self.cfg["sweep"]
        hm = self.height_map()
        pts = c[sel]
        cell = np.unique(np.floor(pts[:, :2] / 3.0).astype(int), axis=0)
        base = (cell + 0.5) * 3.0
        seeds = np.vstack([base + np.array(o) for o in ((0, 0), (2.5, 0), (-2.5, 0), (0, 2.5), (0, -2.5))])
        ex, ey, ez = CRANE_ENVELOPE
        seeds = seeds[(seeds[:, 0] > ex[0]) & (seeds[:, 0] < ex[1]) & (seeds[:, 1] > ey[0]) & (seeds[:, 1] < ey[1])]
        rng = np.random.default_rng(1000 + len(self.stations))
        if len(seeds) > 250:
            seeds = seeds[rng.choice(len(seeds), 250, replace=False)]
        tops = self._hm_at(hm, seeds)
        occ = self._occlusion()
        out = []
        for s, top in zip(seeds, tops):
            zs = {round(float(np.clip(top + dz, ez[0], ez[1])) * 2) / 2 for dz in (2.5, 5.0, 9.0)}
            for z in sorted(zs):
                if z < top + CRANE_CLEARANCE_M:
                    continue
                cand = nbv.Candidate(xyz=np.array([s[0], s[1], z]), carrier="crane", base=(s[0], s[1], z))
                nbv.evaluate_candidate(cand, c, nrm, need, occ, self.s_target, voxel=self.surfels.voxel,
                                       max_inc_deg=float(sw.get("max_incidence_deg", 70)),
                                       finest_step=self.finest[unit])
                if len(cand.visible):
                    cand.capture_s /= max(1, len(self.sensors_of[unit]))  # heads sweep side by side
                    out.append(cand)
        return out

    def plan_batch(self, unit: str) -> list[nbv.Candidate]:
        sw = self.cfg["sweep"]
        kind = self.kind[unit]
        if kind == "rover" and sw.get("explore", True):
            ex = self.explore_candidate(unit)
            if ex is not None:
                self.emit("plan", unit=unit, explore=[float(ex.xyz[0]), float(ex.xyz[1])])
                return [ex]
            ex = self.under_candidate(unit)
            if ex is not None:
                self.emit("plan", unit=unit, explore_under=[float(ex.xyz[0]), float(ex.xyz[1])])
                return [ex]
        cands = self.rover_candidates(unit) if kind == "rover" else self.crane_candidates(unit)
        self.emit("plan", unit=unit, need=int(self._need(unit)[5].sum()), candidates=len(cands))
        if not cands:
            return []
        c, nrm, area, frac, valid = self.surfels.arrays()
        remaining = 1.0 - frac
        # Surfels another unit is about to scan count for less. Only its next view is discounted:
        # the rest of its queue is a plan that gets rewritten, and discounting all of it left
        # units (the crane above all) with nothing to do on small objects.
        for other, q in self.queue.items():
            if other != unit and self.kind[other] == kind:
                for oc in q[:1]:
                    remaining[oc.visible] *= (1.0 - np.clip(oc.weights, 0, 1))
        overhead = float(sw.get("station_overhead_s", 45.0))
        if kind == "rover":
            batch = nbv.select_batch(cands, area, remaining, self.est[unit][:2], travel_speed=1.0,
                                     max_batch=int(sw.get("batch", 6)), station_overhead_s=overhead,
                                     min_gain_per_s=self.stop_gain() / 60.0)
        else:
            batch = nbv.select_batch(cands, area, remaining, self.est[unit], travel_speed=0.4,
                                     max_batch=int(sw.get("batch", 6)), station_overhead_s=overhead,
                                     travel_time=self.crane_travel_time, min_gain_per_s=self.stop_gain() / 60.0)
        if not batch:  # say why: the best view on offer and the rate it would have to beat
            g = [float(np.sum(area[k.visible] * remaining[k.visible] * k.weights)) for k in cands]
            i = int(np.argmax(g))
            self.emit("plan_empty", unit=unit, best_gain_m2=g[i], best_capture_s=float(cands[i].capture_s),
                      min_gain_m2_per_min=self.stop_gain(), best_xyz=[float(v) for v in cands[i].xyz])
        return nbv.order_route(batch, self.est[unit][:2])

    def station_windows(self, rec: StationRecord, max_inc_deg: float, share: np.ndarray | None = None):
        """Capture windows (SENSOR frame) for the under-sampled surfels seen from this station:
        a single azimuth sweep split into runs of constant step (see nbv.sweep_plan).
        `share` limits the work to some surfels (one head's part when a carrier has several)."""
        c, nrm, area, frac, valid, need = self._need(rec.unit)
        if share is not None:
            need = need & share
        finest = self.finest[rec.unit]
        T = np.asarray(rec.T_world_sensor)
        Ti = se3.inv(T)
        o = T[:3, 3]
        d = c - o
        r = np.linalg.norm(d, axis=1)
        cosi = -np.einsum("ij,ij->i", d / np.maximum(r, 1e-9)[:, None], nrm)
        reach = np.minimum(30.0, self.s_target * np.clip(cosi, 1e-3, 1) / finest)
        ok = need & (cosi > np.cos(np.radians(max_inc_deg))) & (r > 0.8) & (r < reach)
        if rec.unit in self.el_floor:  # upright rover scanner: its usable dome starts at the floor angle
            ok &= d[:, 2] >= r * np.sin(self.el_floor[rec.unit])
        idx = np.nonzero(ok)[0]
        if len(idx) == 0:
            return []
        vis = self._occlusion().visible(o, c[idx] + nrm[idx] * self.surfels.voxel * 0.95, stop_short=0.02)
        idx = idx[vis]
        if len(idx) == 0:
            return []
        ps = se3.apply(Ti, c[idx])
        rs = np.linalg.norm(ps, axis=1)
        az = np.arctan2(ps[:, 1], ps[:, 0])
        el = np.arcsin(np.clip(ps[:, 2] / rs, -1, 1))
        # a patch that several stations of one kind fail to finish is given up on by that kind
        self.surfels.mark_tried(idx, 1 if self.kind[rec.unit] == "crane" else 0)
        # The step a patch needs shrinks with the cosine of its incidence: rows land further apart
        # on a surface seen at a slant. step_min_cos is how far that is followed, step_quantile
        # how many of the most demanding patches in one direction may be left for another view.
        sw = self.cfg["sweep"]
        need_step = self.s_target * np.clip(cosi[idx], float(sw.get("step_min_cos", 0.5)), 1) / rs
        pad = np.arctan(0.75 * self.surfels.voxel / rs)
        return nbv.sweep_plan(az, el, rs, need_step, pad, finest,
                              step_quantile=float(sw.get("step_quantile", 0.1)))

    def _near_object(self, world: np.ndarray, sigma: np.ndarray) -> np.ndarray:
        """Measured points that belong to the object model used for planning (never used for export)."""
        lo, hi = np.asarray(self.roi["lo"]), np.asarray(self.roi["hi"])
        inb = np.all((world >= lo) & (world <= hi), axis=1) & np.isfinite(sigma)
        sub = np.nonzero(inb)[0]
        if len(sub) == 0:
            return inb
        w = world[sub]
        _, first, inv = np.unique(_pack(_vox_keys(w, 0.005)), return_index=True, return_inverse=True)
        margin = float(self.cfg["sweep"].get("plan_hangar_margin_m", 0.012))
        far = (self.map.distance(w[first]) > margin)[inv.ravel()]
        inb[sub[~far]] = False
        return inb

    # ------------------------------------------------------------------ station work
    def capture_detail(self, unit: str, rec: StationRecord, window, sig_max: float) -> int:
        """Capture one detail window and feed the planning model and maps. Returns the number of returns."""
        n_pts = 0
        for _pb, world, sigma in self.capture_all(rec, window, "detail"):
            n_pts += len(world)
            keep = self._near_object(world, sigma)
            # A point the export will reject as too close to the building must not count as
            # sampling here, or the model reports surface as finished that the output lacks
            # (thin parts lying on the floor, seen at a grazing angle). It still marks space.
            sig_k = sigma[keep].copy()
            sig_k[near_hangar(self.map, world[keep], sig_k, self.export_cfg)] = np.inf
            self.surfels.add_points(world[keep], sensor_origin=np.asarray(rec.T_world_sensor)[:3, 3],
                                    sigma=sig_k, sigma_max=sig_max)
            if self.kind[unit] == "rover":
                self.grid.mark_points(world[keep], z_max=2.1)
            self.update_maps(rec, world, sigma)
        return n_pts

    def detail_station(self, unit: str, cand: nbv.Candidate) -> bool:
        sw = self.cfg["sweep"]
        if self.kind[unit] == "rover":
            if not self.drive(unit, np.asarray(cand.xyz[:2])):
                if cand.explore:  # do not propose this place again
                    self.explore_skip.append(np.asarray(cand.xyz[:2], float))
                return False
        elif not self.crane_go(unit, cand.base):
            return False
        # every head on the carrier takes its own position from the survey targets
        recs = []
        for sensor in self.sensors_of[unit]:
            ok, r = self.localize(unit, sensor)
            if ok:
                recs.append(r)
        if not recs:
            return False
        rec = recs[0]
        if cand.explore:
            self.look_around(rec)
        sig_max = float(self.cfg["export"].get("max_predicted_sigma_m", 0.0025)) * 0.6
        n_pts = 0
        # Heads mounted side by side share the surface by direction about the hook: each takes a
        # pair of opposite arcs (one mirror turn measures both), sized for equal sweep time, so a
        # station with N heads takes about 1/N of the scanning time.
        shares = [None]
        if len(recs) > 1:
            c, _nrm, _area, _frac, _valid, need = self._need(unit)
            org = np.array([np.asarray(r.T_world_sensor)[:3, 3] for r in recs])
            ctr = org.mean(0)
            d = c - ctr
            rs = np.maximum(np.linalg.norm(d, axis=1), 0.5)
            step = np.clip(self.s_target * 0.8 / rs, self.finest[unit], 16 * self.finest[unit])
            todo = need & (rs < 30.0)
            az = np.arctan2(d[:, 1], d[:, 0])
            head = np.zeros(len(c), int)
            head[todo] = nbv.split_heads_paired(az[todo], 1.0 / step[todo], len(recs))
            shares = [head == i for i in range(len(recs))]
        plans = [(r, self.station_windows(r, float(sw.get("max_incidence_deg", 70)), sh))
                 for r, sh in zip(recs, shares)]
        for rec_i, windows in plans:
            for w in windows:
                n_pts += self.capture_detail(unit, rec_i, w, sig_max)
        self.log(f"[station] {unit} #{len(self.stations)} t={self.clock[unit] / 60:.1f} min, {n_pts / 1e6:.1f} M pts, "
                 f"sigma_pos {rec.sigma_pos_m * 1e3:.2f} mm")
        return True

    # ------------------------------------------------------------------ per-unit behaviour
    def proc(self, unit: str):
        """Generator: one unit's behaviour. Yields after every station so the scheduler can interleave units."""
        kind = self.kind[unit]
        d = self.cfg["discovery"]
        step = float(d.get("coarse_step_rad", 0.0012))
        ok, rec = self.localize(unit)
        if ok:
            self.discovery_scan(rec, step)
        yield
        if kind == "fixed":
            # A post on the catwalk never moves: one discovery dome, then idle. Only a fleet with
            # nothing mobile in it takes a fine capture of the object's window from here, so that a
            # fixed-only fleet still produces its best output.
            if ok and not any(k != "fixed" for k in self.kind.values()) and self.roi.get("n_clusters", 0):
                win = self.roi_window(rec)
                if win is not None:
                    sig_max = float(self.cfg["export"].get("max_predicted_sigma_m", 0.0025)) * 0.6
                    n_pts = self.capture_detail(unit, rec, (*win, self.finest[unit]), sig_max)
                    self.log(f"[fixed] {unit} fine capture of the ROI: {n_pts / 1e6:.1f} M pts, "
                             f"t={self.clock[unit] / 60:.1f} min")
                    self.emit("coverage_estimate", unit=unit, round=1, gain_m2_per_min=0.0,
                              **self.surfels.estimated_coverage())
                yield
            return
        if kind == "rover":
            # the fleet shares one tour of wall-side viewpoints; with several rovers the scans
            # from their docks usually establish the region of interest on their own
            want = int(d.get("max_stations", 5))
            while self.tour and self.discovery_stations < want and not (
                    self.discovery_stations >= 3 and self.roi.get("persistent", False)):
                here = self.est[unit][:2]
                self.tour.sort(key=lambda p: np.hypot(p[0] - here[0], p[1] - here[1]))
                goal = np.array(self.tour.pop(0), float)
                if not self.drive(unit, goal):
                    continue
                ok, rec = self.localize(unit)
                if ok:
                    self.discovery_scan(rec, step)
                yield
        else:
            lo, hi = np.asarray(self.roi["lo"], float), np.asarray(self.roi["hi"], float)
            if self.roi.get("n_clusters", 0) == 0:
                lo, hi = np.array([-20.0, -18.0, 0.0]), np.array([20.0, 18.0, 0.0])
            ctr, ext = 0.5 * (lo + hi), hi - lo
            ax = np.array([1.0, 0.0]) if ext[0] >= ext[1] else np.array([0.0, 1.0])
            for f in (0.3, -0.3) if max(ext[0], ext[1]) > 8.0 else (0.0,):
                p = ctr[:2] + ax * f * max(ext[0], ext[1])
                (x0, x1), (y0, y1) = CRANE_ENVELOPE[0], CRANE_ENVELOPE[1]
                p = np.clip(p, [x0, y0], [x1, y1])
                if self.crane_go(unit, (p[0], p[1], CRANE_MAX_Z)):
                    ok, rec = self.localize(unit)
                    if ok:
                        self.discovery_scan(rec, step)
                yield
        # ---- next-best-view rounds
        sw = self.cfg["sweep"]
        patience = int(sw.get("stop_rounds", 3))
        flat = rnd = 0
        while self.clock[unit] < self.budget_s and flat < patience:
            if self.roi.get("n_clusters", 0) == 0:
                self.log(f"[nbv] {unit}: nothing found in the hangar")
                break
            rnd += 1
            self.queue[unit] = self.plan_batch(unit)
            if not self.queue[unit]:
                # Nothing worth doing with what is known now. While teammates are still measuring,
                # the model keeps growing, so wait for them and plan again instead of retiring.
                self.idle.add(unit)
                busy = [u for u in self.active if u != unit and u not in self.idle]
                if not busy:
                    self.log(f"[nbv] {unit}: no view left that is worth its time")
                    break
                self.clock[unit] = max(self.clock[unit], min(self.clock[u] for u in busy) + 20.0)
                rnd -= 1
                yield
                continue
            self.idle.discard(unit)
            self.emit("nbv_round", unit=unit, round=rnd, batch=[list(map(float, b.xyz)) for b in self.queue[unit]])
            reached = 0
            while self.queue[unit] and self.clock[unit] < self.budget_s and flat < patience:
                cand = self.queue[unit].pop(0)
                est0 = self.surfels.estimated_coverage()["estimated_well_sampled_m2"]
                t0 = self.clock[unit]
                if not self.detail_station(unit, cand) and self.clock[unit] - t0 < 1.0:
                    continue  # no path or no move: nothing was measured, so it says nothing about gain
                reached += 1
                if cand.explore:  # looked at a new side: its worth is the surface it revealed, not finished area
                    self.emit("coverage_estimate", unit=unit, round=rnd, gain_m2_per_min=0.0, explore=True,
                              **self.surfels.estimated_coverage())
                    yield
                    continue
                est1 = self.surfels.estimated_coverage()
                gain_rate = (est1["estimated_well_sampled_m2"] - est0) / max((self.clock[unit] - t0) / 60.0, 1e-6)
                flat = flat + 1 if gain_rate < self.stop_gain() else 0
                self.emit("coverage_estimate", unit=unit, round=rnd, gain_m2_per_min=gain_rate, **est1)
                yield
            if not reached:  # a whole batch that could not be reached counts once, then plan again
                flat += 1
                self.clock[unit] += 5.0
                yield
            est1 = self.surfels.estimated_coverage()
            self.log(f"[nbv] {unit} round {rnd}: est. well-sampled {est1['estimated_well_sampled_m2']:.1f} m2 "
                     f"({100 * est1['estimated_fraction']:.1f}% estimated), t={self.clock[unit] / 60:.1f} min")
        self.queue[unit] = []

    def stop_gain(self) -> float:
        """Smallest estimated gain (m2 of newly well-sampled surface per mission-minute) worth a station."""
        sw = self.cfg["sweep"]
        total = float(self.surfels.estimated_coverage().get("estimated_area_m2", 0.0))
        # the absolute floor must not exceed a few percent of a small object per minute
        floor = min(float(sw.get("stop_gain_per_min_m2", 0.02)), 0.02 * total)
        return max(floor, float(sw.get("stop_gain_frac_per_min", 0.001)) * total, 1e-5)

    # ------------------------------------------------------------------ run
    def run(self):
        self.hello()
        procs = {u.unit_id: self.proc(u.unit_id) for u in self.fleet.units if u.sensor_ids}
        self.active, self.idle = set(procs), set()
        while procs:
            unit = min(procs, key=lambda k: self.clock[k])
            try:
                next(procs[unit])
            except StopIteration:
                del procs[unit]
                self.active.discard(unit)
                self.idle.discard(unit)
        self.finish()

    def finish(self):
        from controller.fusion.export import export

        sim_mission_time = max([self.mission_time, *self.clock.values()])
        # The robots are done: tell the simulator now, so it closes its packet log and exits.
        # Fusing a 787 takes over an hour of computing, longer than the simulator waits for a
        # silent controller, and a Finish sent after that was never answered.
        self.c.call(m.Finish(reason="done"))
        t_exp = time.time()
        stats = export(self.store, self.out, self.cfg, hangar=self.map, roi=self.roi_result)
        self.store.cleanup_spool()  # working copies only: the signed packets stay in the simulator's log
        try:
            (self.out / "_spool").rmdir()
        except OSError:
            pass
        est = self.surfels.estimated_coverage()
        report = {
            "mission_time_s": sim_mission_time,
            "unit_time_s": dict(self.clock),
            "quality_profile": self.profile,
            "target_spacing_m": self.s_target,
            "controller_wall_clock_s": time.time() - self.wall0,
            "export_wall_clock_s": time.time() - t_exp,
            "stations": len(self.stations),
            "points_received": self.points_received,
            "points_stored": self.points_stored,
            "sensors_used": [f"{sid}: {u.product} ({u.unit_id})" for u in self.fleet.units for sid in u.sensor_ids],
            "captures": sum(len(s.captures) for s in self.stations),
            "resection": {
                "median_sigma_pos_mm": 1e3 * float(np.median([s.sigma_pos_m for s in self.stations]))
                if self.stations else None,
                "median_rms_mm": 1e3 * float(np.median([s.rms_m for s in self.stations])) if self.stations else None,
            },
            "estimated_coverage": est,
            "safety_events": self.safety,
            "export": stats,
            "roi": {k: self.roi.get(k) for k in ("lo", "hi", "n_clusters", "persistent")},
        }
        (self.out / "controller_report.json").write_text(json.dumps(report, indent=1, default=_jsonable))
        recs = [{k: v for k, v in s.__dict__.items() if k != "pose"} for s in self.stations]
        (self.out / "stations.json").write_text(json.dumps(recs, default=_jsonable))
        self.emit("finish", mission_time_s=sim_mission_time)
        self.plan_f.close()
        self.log(f"[done] mission {sim_mission_time / 60:.1f} min, {report['stations']} stations, "
                 f"{report['captures']} captures, estimated {100 * est['estimated_fraction']:.1f}%")


def _jsonable(o):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.bool_):
        return bool(o)
    return str(o)
