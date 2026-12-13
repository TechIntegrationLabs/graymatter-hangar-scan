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
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml

from common import se3
from common.hangar_map import FLOOR_X, FLOOR_Y, HangarMap
from contracts import messages as m
from controller.discovery.foreground import extract_foreground
from controller.discovery.roi import RoiAccumulator
from controller.fusion.store import RawPointStore
from controller.localization.station import StationPose, localize_station
from controller.planning import nbv
from controller.planning.path import Grid2D, path_length
from controller.planning.surfels import SurfelModel

REPO = Path(__file__).resolve().parents[1]
ANGULAR_SIGMA = 4.85e-5 * 1.5  # RTC 10" x realism factor (config/sensors.yaml)
MAX_RAYS_PER_CAPTURE = 2.0e7  # instrument accepts up to 25 M rays per request


def _load_yaml(name: str) -> dict:
    return yaml.safe_load((REPO / "config" / name).read_text())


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
        self.log = log
        self.map = HangarMap()
        self.survey = load_survey()
        self.plan_f = open(self.out / "plan.jsonl", "w")
        self.stations: list[StationRecord] = []
        self.safety: list[dict] = []
        self.mission_time = 0.0
        self.wall0 = time.time()
        sw = self.cfg.get("sweep", {})
        self.s_target = float(sw.get("target_spacing_m", 0.0025))
        self.surfels = SurfelModel(voxel=0.15, s_target=self.s_target)
        self.grid = Grid2D(res=0.1)
        self.grid.mark_static_from_hangar(self.map)
        self.roi_acc = RoiAccumulator.from_config(self.cfg)
        self.roi_result = None
        self.roi = {"lo": [0, 0, 0], "hi": [0, 0, 0], "n_clusters": 0, "persistent": False}
        self.target_xyz = np.array([v[0] for v in self.survey.values()])
        self._store = None
        self.packet_poses: dict[int, list] = {}

    # ------------------------------------------------------------------ plumbing
    def emit(self, kind: str, **kw):
        kw["kind"] = kind
        kw["t"] = self.mission_time
        self.plan_f.write(json.dumps(kw, default=_jsonable) + "\n")
        self.plan_f.flush()

    def call(self, msg):
        r = self.c.call(msg)
        if isinstance(r, m.Ack):
            self.mission_time = max(self.mission_time, r.mission_time)
            for o in r.odometry:
                self.odo[o.unit_id] = np.asarray(o.pose_estimate, float)
            for b in r.battery:
                self.soc[b.unit_id] = b.soc
            for s in r.safety:
                ev = {"unit": s.unit_id, "t": s.t, "kind": s.kind, "message": s.message}
                self.safety.append(ev)
                self.emit("safety", **ev)
                self.log(f"[safety] {ev}")
        elif hasattr(r, "t"):
            self.mission_time = max(self.mission_time, float(r.t))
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
        self.rovers = [u for u in fi.units if u.kind == "rover"]
        self.cranes = [u for u in fi.units if u.kind == "crane"]
        self.mount = {s: np.asarray(v, float).reshape(4, 4) for u in fi.units for s, v in u.sensor_mounts.items()}
        self.sensor_of = {u.unit_id: u.sensor_ids[0] for u in fi.units if u.sensor_ids}
        self.sensor_index = {s: i for i, s in enumerate(sorted(self.mount))}
        self.odo = {u.unit_id: np.asarray(u.start_estimate, float) for u in fi.units}
        self.est = {u.unit_id: np.asarray(u.start_estimate, float) for u in fi.units}  # best planar estimate
        self.soc = {u.unit_id: 1.0 for u in fi.units}
        self.emit("fleet", units=[{"unit": u.unit_id, "kind": u.kind, "product": u.product,
                                   "sensors": u.sensor_ids} for u in fi.units])
        self.log(f"fleet: {[u.unit_id for u in fi.units]} contract {fi.contract_version}")

    # ------------------------------------------------------------------ station
    def localize(self, unit: str) -> tuple[bool, StationRecord | None]:
        sensor = self.sensor_of[unit]
        ts = self.call(m.ScanTargets(sensor_id=sensor))
        res = localize_station(ts, self.survey)
        if not res.ok:
            n = len(ts.observations)
            self.log(f"[resect] {unit} failed: {res.message} ({n} targets)")
            self.emit("resection_failed", unit=unit, targets=n, message=res.message)
            return False, None
        res.sensor_id = sensor
        rec = StationRecord(unit=unit, sensor=sensor, t=self.mission_time, T_world_sensor=res.T_world_sensor.tolist(),
                            sigma_pos_m=res.sigma_pos, sigma_rot_rad=res.sigma_rot,
                            targets_used=len(res.used), rms_m=res.rms, pose=res)
        self.stations.append(rec)
        T_wc = res.T_world_sensor @ se3.inv(self.mount[sensor])
        self.est[unit] = planar_of(T_wc)
        self.emit("station", unit=unit, sensor=sensor, T=rec.T_world_sensor, sigma_pos_m=rec.sigma_pos_m,
                  sigma_rot_rad=rec.sigma_rot_rad, targets=rec.targets_used, rms_m=rec.rms_m)
        return True, rec

    def capture_all(self, rec: StationRecord, window, purpose: str):
        """Capture a window, split in azimuth so that no request exceeds the instrument's ray cap."""
        az0, az1, el0, el1, step = window
        el0, el1 = max(el0, np.radians(-60.0)), min(el1, np.radians(90.0))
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
        el0, el1 = max(el0, np.radians(-60.0)), min(el1, np.radians(90.0))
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
        self.store.add(pb, rec.pose, self.sensor_index[rec.sensor])
        self.packet_poses[pb.packet_id] = T.tolist()
        xyz = pb.xyz.astype(np.float64)
        world = se3.apply(T, xyz)
        rng = np.linalg.norm(xyz, axis=1)
        sigma = np.sqrt(pb.quality.astype(float) ** 2 + rec.sigma_pos_m**2 + (rec.sigma_rot_rad * rng) ** 2
                        + (ANGULAR_SIGMA * rng) ** 2)
        sigma[pb.mixed.astype(bool)] = np.inf
        return pb, world, sigma

    # ------------------------------------------------------------------ discovery
    def discovery_scan(self, rec: StationRecord, step: float):
        win = (-np.pi, np.pi, np.radians(-60.0), np.radians(90.0), step)
        for pb, world, sigma in self.capture_all(rec, win, "discovery"):
            self.grid.mark_observed_rays(np.asarray(rec.T_world_sensor)[:2, 3], world[np.isfinite(sigma)])
            fg = extract_foreground(pb, rec.pose, self.map, target_xyz=self.target_xyz,
                                    margin_m=float(self.cfg["discovery"].get("foreground_margin_m", 0.08)))
            mask = fg.fg_mask | fg.floor_mask
            pts = fg.world[mask].astype(np.float64)
            self.roi_acc.add(len(self.stations) - 1, pts)
            self.log(f"[discovery] station {len(self.stations)}: {len(world)} returns, {len(pts)} foreground")
            if len(pts):
                self.grid.mark_points(pts, z_max=2.1)
                self.surfels.add_points(pts, sensor_origin=np.asarray(rec.T_world_sensor)[:3, 3], sigma=sigma[mask])

    def update_roi(self):
        r = self.roi_acc.compute()
        self.roi_result = r if r.ok else None
        roi = {"lo": r.aabb_min.tolist(), "hi": r.aabb_max.tolist(), "n_clusters": int(r.n_clusters),
               "persistent": bool(r.ok and self.roi_acc.n_stations >= 2), "message": r.message}
        self.roi = roi
        self.emit("roi", lo=list(map(float, roi["lo"])), hi=list(map(float, roi["hi"])),
                  clusters=int(roi.get("n_clusters", 0)))
        return roi

    def discovery_tour(self, unit: str):
        step = float(self.cfg["discovery"].get("coarse_step_rad", 0.0012))
        # wall-side stations, visited nearest-first through observed free floor
        tour = [(-30, -26), (0, -30), (30, -26), (34, 0), (30, 26), (0, 30), (-30, 26), (-34, 0)]
        max_tour = int(self.cfg["discovery"].get("max_stations", 5))
        visited = 0
        while visited < max_tour and tour:
            here = self.est[unit][:2]
            tour.sort(key=lambda p: np.hypot(p[0] - here[0], p[1] - here[1]))
            goal = np.array(tour.pop(0), float)
            if not self.drive(unit, goal):
                continue
            ok, rec = self.localize(unit)
            if not ok:
                continue
            self.discovery_scan(rec, step)
            visited += 1
            roi = self.update_roi()
            if visited >= 3 and roi.get("persistent", False):
                break

    # ------------------------------------------------------------------ motion
    def drive(self, unit: str, goal_xy: np.ndarray, yaw: float | None = None) -> bool:
        inflate = 0.44 + float(self.cfg["sweep"].get("clearance_m", 0.35))
        free = self.grid.free_mask(inflate)
        start = self.est[unit][:2]
        wp = self.grid.astar(start, goal_xy, free, self.grid.clearance())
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
        if not ack.ok or any(s.kind in ("bump", "blocked") for s in ack.safety):
            # we stopped somewhere along the path: odometry delta is our best guess until the next resection
            self.est[unit] = se2_compose(se2_inv(corr), self.odo[unit])
            k = self.grid.ij(np.asarray(goal_xy)[None])[0]
            self.grid.dynamic[max(k[0] - 3, 0):k[0] + 4, max(k[1] - 3, 0):k[1] + 4] = True
            return False
        self.est[unit] = se2_compose(se2_inv(corr), self.odo[unit])
        if self.soc.get(unit, 1.0) < float(self.cfg.get("battery_dock_soc", 0.15)):
            self.call(m.Dock(unit_id=unit))
        return True

    # ------------------------------------------------------------------ NBV
    def candidates(self, unit: str) -> list[nbv.Candidate]:
        c, nrm, area, frac, valid = self.surfels.arrays()
        need = valid & (frac < 0.9)
        if not need.any():
            return []
        mast = float(self.mount[self.sensor_of[unit]][2, 3])
        sw = self.cfg["sweep"]
        lo, hi = sw.get("standoff_m", [2.0, 7.0])
        pts = c[need]
        nh = nrm[need][:, :2]
        nlen = np.linalg.norm(nh, axis=1)
        # seeds: surfels downsampled on a 2 m grid
        key = np.floor(pts[:, :2] / 2.0).astype(int)
        _, first = np.unique(key, axis=0, return_index=True)
        seeds = []
        for i in first:
            p = pts[i]
            dirs = [nh[i] / nlen[i]] if nlen[i] > 0.3 else []
            dirs += [np.array([np.cos(a), np.sin(a)]) for a in np.linspace(0, 2 * np.pi, 6, endpoint=False)]
            for d in dirs:
                for s in (lo, 0.5 * (lo + hi), hi):
                    seeds.append(p[:2] + d * (s + max(0.0, 0.3 * (p[2] - mast))))
        seeds = np.array(seeds)
        inside = (seeds[:, 0] > FLOOR_X[0] + 1) & (seeds[:, 0] < FLOOR_X[1] - 1) & \
                 (seeds[:, 1] > FLOOR_Y[0] + 1) & (seeds[:, 1] < FLOOR_Y[1] - 1)
        seeds = seeds[inside]
        free = self.grid.free_mask(0.44 + float(sw.get("clearance_m", 0.35)))
        k = self.grid.ij(seeds)
        seeds = seeds[free[k[:, 0], k[:, 1]]]
        if len(seeds) == 0:
            return []
        # thin to 0.75 m
        key = np.floor(seeds / 0.75).astype(int)
        _, first = np.unique(key, axis=0, return_index=True)
        seeds = seeds[first]
        rng = np.random.default_rng(len(self.stations))
        if len(seeds) > 400:
            seeds = seeds[rng.choice(len(seeds), 400, replace=False)]
        occ = nbv.OcclusionScene(self.map.mesh.vertices, self.map.mesh.faces, self.surfels.occupancy_points(),
                                 self.surfels.voxel)
        out = []
        for s in seeds:
            cand = nbv.Candidate(xyz=np.array([s[0], s[1], mast]), carrier="rover", base=(s[0], s[1], 0.0))
            nbv.evaluate_candidate(cand, c, nrm, need, occ, self.s_target,
                                   max_inc_deg=float(sw.get("max_incidence_deg", 70)))
            if len(cand.visible):
                out.append(cand)
        return out

    def station_windows(self, rec: StationRecord, max_inc_deg: float):
        """Range-binned capture windows in the SENSOR frame for under-sampled surfels seen from here."""
        c, nrm, area, frac, valid = self.surfels.arrays()
        need = valid & (frac < 0.9)
        T = np.asarray(rec.T_world_sensor)
        Ti = se3.inv(T)
        o = T[:3, 3]
        d = c - o
        r = np.linalg.norm(d, axis=1)
        cosi = -np.einsum("ij,ij->i", d / r[:, None], nrm)
        ok = need & (cosi > np.cos(np.radians(max_inc_deg))) & (r > 0.8) & (r < 30)
        idx = np.nonzero(ok)[0]
        if len(idx) == 0:
            return []
        occ = nbv.OcclusionScene(self.map.mesh.vertices, self.map.mesh.faces, self.surfels.occupancy_points(),
                                 self.surfels.voxel)
        vis = occ.visible(o, c[idx] + nrm[idx] * self.surfels.voxel * 0.95, stop_short=0.02)
        idx = idx[vis]
        wins = []
        for r0, r1 in ((0, 2), (2, 4), (4, 8), (8, 14), (14, 30)):
            sel = idx[(r[idx] >= r0) & (r[idx] < r1)]
            if len(sel) < 3:
                continue
            ps = se3.apply(Ti, c[sel])
            w, _ = nbv.scan_window(np.zeros(3), ps, np.linalg.norm(ps, axis=1), cosi[sel], self.s_target,
                                   self.surfels.voxel)
            wins.append(w)
        return wins

    def nbv_rounds(self, unit: str):
        sw = self.cfg["sweep"]
        stop_gain = float(sw.get("stop_gain_per_min_m2", 0.05))
        patience = int(sw.get("stop_rounds", 3))
        budget_s = float(os.environ.get("HANGAR_MISSION_BUDGET_S") or self.cfg.get("mission_budget_s", 4 * 3600))
        flat = 0
        rnd = 0
        while self.mission_time < budget_s and flat < patience:
            rnd += 1
            cands = self.candidates(unit)
            if not cands:
                self.log("[nbv] no candidates left")
                break
            c, nrm, area, frac, valid = self.surfels.arrays()
            batch = nbv.select_batch(cands, area, 1.0 - frac, self.est[unit][:2], travel_speed=1.0,
                                     max_batch=int(sw.get("batch", 6)))
            if not batch:
                break
            route = nbv.order_route(batch, self.est[unit][:2])
            est0 = self.surfels.estimated_coverage()["estimated_well_sampled_m2"]
            t0 = self.mission_time
            self.emit("nbv_round", round=rnd, candidates=len(cands),
                      batch=[list(map(float, b.xyz)) for b in route])
            for cand in route:
                if self.mission_time >= budget_s:
                    break
                if not self.drive(unit, np.asarray(cand.xyz[:2])):
                    continue
                ok, rec = self.localize(unit)
                if not ok:
                    continue
                for w in self.station_windows(rec, float(sw.get("max_incidence_deg", 70))):
                    for _pb, world, sigma in self.capture_all(rec, w, "detail"):
                        keep     = self._near_object(world)
                        self.surfels.add_points(world[keep], sensor_origin=np.asarray(rec.T_world_sensor)[:3, 3],
                                                sigma=sigma[keep], sigma_max=float(self.cfg["export"].get(
                                                    "max_predicted_sigma_m", 0.0025)) * 0.6)
                        self.grid.mark_points(world[keep], z_max=2.1)
                        self.grid.mark_observed_rays(np.asarray(rec.T_world_sensor)[:2, 3], world[np.isfinite(sigma)])
            est1 = self.surfels.estimated_coverage()
            gain_rate = (est1["estimated_well_sampled_m2"] - est0) / max((self.mission_time - t0) / 60.0, 1e-6)
            self.log(f"[nbv] round {rnd}: est. well-sampled {est1['estimated_well_sampled_m2']:.1f} m2 "
                     f"({100 * est1['estimated_fraction']:.1f}% estimated), {gain_rate:.3f} m2/min, "
                     f"t={self.mission_time / 60:.1f} min")
            self.emit("coverage_estimate", round=rnd, gain_m2_per_min=gain_rate, **est1)
            flat = flat + 1 if gain_rate < stop_gain else 0

    def _near_object(self, world: np.ndarray) -> np.ndarray:
        """Points inside the ROI box and away from the hangar structure (planning only, never export)."""
        lo, hi = np.asarray(self.roi["lo"]), np.asarray(self.roi["hi"])
        inb = np.all((world >= lo) & (world <= hi), axis=1)
        if inb.any():
            sub = np.nonzero(inb)[0]
            far = self.map.distance(world[sub]) > 0.05
            inb[sub[~far]] = False
        return inb

    # ------------------------------------------------------------------ run
    def run(self):
        self.hello()
        unit = self.rovers[0].unit_id
        ok, rec = self.localize(unit)
        if ok:
            self.discovery_scan(rec, float(self.cfg["discovery"].get("coarse_step_rad", 0.0012)))
        self.update_roi()
        self.discovery_tour(unit)
        roi = self.update_roi()
        self.log(f"[roi] {roi.get('lo')} .. {roi.get('hi')}, persistent={roi.get('persistent')}")
        if roi.get("n_clusters", 0) > 0:
            self.nbv_rounds(unit)
        self.finish()

    def finish(self):
        from controller.fusion.export import export

        sim_mission_time = self.mission_time
        t_exp = time.time()
        stats = export(self.store, self.out, self.cfg, hangar=self.map, roi=self.roi_result)
        est = self.surfels.estimated_coverage()
        report = {
            "mission_time_s": sim_mission_time,
            "controller_wall_clock_s": time.time() - self.wall0,
            "export_wall_clock_s": time.time() - t_exp,
            "stations": len(self.stations),
            "captures": sum(len(s.captures) for s in self.stations),
            "resection": {
                "median_sigma_pos_mm": 1e3 * float(np.median([s.sigma_pos_m for s in self.stations]))
                if self.stations else None,
                "median_rms_mm": 1e3 * float(np.median([s.rms_m for s in self.stations])) if self.stations else None,
            },
            "estimated_coverage": est,
            "safety_events": self.safety,
            "export": stats,
            "roi": {k: (list(map(float, v)) if hasattr(v, "__len__") else v)
                    for k, v in getattr(self, "roi", {}).items() if k in ("lo", "hi", "n_clusters", "persistent")},
        }
        (self.out / "controller_report.json").write_text(json.dumps(report, indent=1, default=_jsonable))
        (self.out / "stations.json").write_text(json.dumps([s.__dict__ for s in self.stations], default=_jsonable))
        self.emit("finish", mission_time_s=sim_mission_time)
        self.plan_f.close()
        self.c.call(m.Finish(reason="done"))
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
