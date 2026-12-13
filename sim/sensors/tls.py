"""Terrestrial laser scanner model (Leica RTC500 / RTC700 class). PRIVILEGED.

Model (all numbers come from the `sim` block of config/sensors.yaml):
 * True sensor pose = carrier true pose @ nominal mount @ extrinsic error (drawn once per
   sensor). The instrument is levelled: only yaw (and the inverted flip) of that composite is
   kept, plus a residual compensator tilt drawn once per setup.
 * Rays are cast from the TRUE pose through the commanded (az, el) grid perturbed by angular
   noise, so angular error shows up as lateral error exactly as on a real instrument. The
   reported xyz is range * unit(COMMANDED direction) in the sensor frame.
 * Range noise sigma = factor * (a + b*R) / max(cos incidence, 0.2), plus a per-setup range
   offset ~ N(0, a_off) and a per-setup scale error ~ N(0, ppm) * 1e-6 * R.
 * Incidence validity: kept with probability 1 up to 70 deg, linearly to 0 at 85 deg.
 * Mixed pixels: for hits within 30 m the beam footprint (radius (exit + div*R)/2) is
   sampled with 4 sub-rays. If any sub-ray range differs from the main by > 3 beam radii
   (or misses) the return is flagged mixed and the mean of the hitting sub-ray ranges is
   reported (flying-pixel behaviour of real scanners).
   SUBSAMPLING [ASM]: sub-rays are only cast for pixels whose range-image second difference
   (either grid axis) exceeds 3 beam radii, dilated by the beam footprint in pixels (step
   edges within one footprint). Planar slopes up to ~75 deg incidence have zero second
   difference and a sub-ray spread below 3 beam radii, so they are skipped; beyond 75 deg
   the pixel is flagged mixed analytically (a slope spreads sub-ray ranges by b*tan(inc)).
   Features thinner than the grid step with small depth jump (<3 b) are not flagged.
 * Timing: the mirror turns at a fixed rate and the head rotates under it, so a scan costs
   head rotation: duration = columns of rotation / mirror turns per second + settle (once per
   setup) + upload. One mirror turn measures the column ahead of the head and the column behind
   it, which is why a full dome needs half a turn of the head; the mirror rate is calibrated on
   that (full_dome_s_at_6mm) and capped by the pulse rate at fine steps. A window on one side
   only therefore costs twice as much per column as a full circle. Within one setup, a window
   and the window opposite it at the same step share their rotation (TLS.charged_columns).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.ndimage import binary_dilation
from scipy.spatial.transform import Rotation as Rot

from common import se3
from sim.noise import child_rng
from sim.world import World

CAP_RAYS = 25_000_000
BATCH_RAYS = 2_000_000
HALO_COLS = 3
EL_MIN = math.radians(-60.0)
EL_MAX = math.radians(90.0)
MIN_STEP = 5e-5
SUBRAY_MAX_RANGE_M = 30.0
GRAZING_COS = math.cos(math.radians(75.0))
DOME_STEP_RAD = 0.0006  # 6 mm at 10 m
PAIR_BINS = 1800  # azimuth bins over half a turn (0.1 deg) for the rotation shared by opposite windows


class CaptureTooLarge(ValueError):
    pass


@dataclass
class TLSParams:
    product: str
    factor: float
    a: float
    b: float
    off_a: float
    off_ppm: float
    ang_sigma: float
    beam_exit: float
    beam_div: float
    inc_lo: float
    inc_hi: float
    tgt_sigma: float
    tilt_sigma: float
    settle_s: float
    upload_s_per_mpts: float
    rmin: float
    rmax: float
    tgt_max: float
    pts_per_s: float
    full_dome_s: float
    min_step: float = 0.0  # finest angular step the product offers (datasheet)

    @classmethod
    def from_cfg(cls, c: dict) -> TLSParams:
        s = c["sim"]
        return cls(
            product=c["product"],
            factor=float(s["realism_factor"]),
            a=float(s["range_sigma_m"]["a"]),
            b=float(s["range_sigma_m"]["b_per_m"]),
            off_a=float(s["range_offset_sigma_m"]["a"]),
            off_ppm=float(s["range_offset_sigma_m"]["ppm"]),
            ang_sigma=float(s["angular_sigma_rad"]),
            beam_exit=float(s["beam_exit_diameter_m"]),
            beam_div=float(s["beam_divergence_rad"]),
            inc_lo=float(s["incidence_dropout_deg"][0]),
            inc_hi=float(s["incidence_dropout_deg"][1]),
            tgt_sigma=float(s["target_centre_sigma_m"]),
            tilt_sigma=float(s["tilt_compensator_sigma_rad"]),
            settle_s=float(s["setup_settle_s"]),
            upload_s_per_mpts=float(s["upload_s_per_mpts"]),
            rmin=float(c["range"]["min_m"]),
            rmax=float(c["range"]["max_m"]),
            tgt_max=float(c["range"]["target_detection_max_m"]),
            pts_per_s=float(c["rate"]["points_per_s"]),
            full_dome_s=float(c["rate"]["full_dome_s_at_6mm"]),
            min_step=float(c.get("resolution", {}).get("finest_step_rad", 0.0)),
        )

    @property
    def column_rate(self) -> float:
        """Columns (azimuth steps) per second, calibrated so a full 360 deg dome at 0.6 mrad
        (6 mm at 10 m) takes full_dome_s_at_6mm: (2*pi/0.0006) / full_dome_s."""
        return (2 * math.pi / DOME_STEP_RAD) / self.full_dome_s

    @property
    def mirror_rate(self) -> float:
        """Mirror turns per second: a full dome at 0.6 mrad is half a turn of the head, one
        mirror turn per azimuth step, in full_dome_s_at_6mm."""
        return (math.pi / DOME_STEP_RAD) / self.full_dome_s

    def turn_rate(self, step: float) -> float:
        """Mirror turns per second usable at this step: the pulse rate must cover a whole turn
        (2*pi / step points), which slows the finest settings."""
        return min(self.mirror_rate, self.pts_per_s * step / (2 * math.pi))


@dataclass
class CaptureResult:
    xyz: np.ndarray
    quality: np.ndarray
    mixed: np.ndarray
    n_rays: int
    n_cols: int
    n_rows: int
    n_subrays: int
    az: tuple[float, float]
    el: tuple[float, float]


def grid_axes(az_min: float, az_max: float, el_min: float, el_max: float, step: float):
    """Commanded (az, el) grid. Elevation is clipped to the instrument's -60..+90 deg."""
    if not (step >= MIN_STEP):
        raise ValueError(f"step {step} below instrument minimum {MIN_STEP}")
    if az_max < az_min:
        raise ValueError("az_max < az_min")
    span = az_max - az_min
    if span >= 2 * math.pi - 1e-9:
        n_az = int(round(2 * math.pi / step))
    else:
        n_az = int(math.floor(span / step + 1e-9)) + 1
    lo, hi = max(el_min, EL_MIN), min(el_max, EL_MAX)
    n_el = int(math.floor((hi - lo) / step + 1e-9)) + 1 if hi >= lo else 0
    az = az_min + step * np.arange(n_az)
    el = lo + step * np.arange(n_el)
    return az, el


class TLS:
    def __init__(self, sensor_id: str, unit, params: TLSParams, world: World, mount: np.ndarray, seed: int):
        self.sensor_id = sensor_id
        self.unit = unit
        self.p = params
        self.world = world
        self.mount = np.asarray(mount, float)
        self.seed = seed
        self.el_floor = EL_MIN  # lowest usable elevation for this mounting (self-occlusion by the carrier)
        rng = child_rng(seed, "extrinsic", sensor_id)
        # once per sensor: 0.5 mm / 0.005 deg (1 sigma per axis)
        self.T_err = se3.make(
            Rot.from_rotvec(rng.normal(0.0, math.radians(0.005), 3)).as_matrix(), rng.normal(0.0, 0.0005, 3)
        )
        self._setup_cache: dict[int, tuple[float, float, np.ndarray]] = {}
        self.capture_count = 0
        self.target_scan_count = 0
        self.last_scanned_setup = -1
        self._credit: dict[int, np.ndarray] = {}  # per step: rotation already paid for the opposite side
        self._credit_setup = -1

    # ------------------------------------------------------------------ pose
    def nominal_mount(self) -> np.ndarray:
        return self.mount

    def setup_params(self, setup_id: int):
        """(range offset, ppm scale error, tilt rotation vector) drawn once per setup."""
        if setup_id not in self._setup_cache:
            rng = child_rng(self.seed, "setup", self.sensor_id, setup_id)
            off = float(rng.normal(0.0, self.p.off_a))
            ppm = float(rng.normal(0.0, self.p.off_ppm))
            tilt = np.array([rng.normal(0.0, self.p.tilt_sigma), rng.normal(0.0, self.p.tilt_sigma), 0.0])
            self._setup_cache[setup_id] = (off, ppm, tilt)
        return self._setup_cache[setup_id]

    def true_pose(self) -> np.ndarray:
        C = self.unit.carrier_T() @ self.mount @ self.T_err
        inverted = C[2, 2] < 0
        yaw = math.atan2(C[1, 0], C[0, 0])
        R = Rot.from_euler("z", yaw).as_matrix()
        if inverted:
            R = R @ Rot.from_euler("x", math.pi).as_matrix()
        _, _, tilt = self.setup_params(self.unit.setup_id)
        R = Rot.from_rotvec(tilt).as_matrix() @ R
        return se3.make(R, C[:3, 3])

    # ------------------------------------------------------------------ timing
    def settle_due(self) -> bool:
        return self.last_scanned_setup != self.unit.setup_id

    def charged_columns(self, az_min: float, az_max: float, step: float, n_cols: int) -> float:
        """Columns of head rotation this window costs. Each mirror turn measures the azimuth
        ahead and the azimuth behind, so within one setup a window is free where the window
        opposite it (same step) has been paid for, and paying for one pays for its opposite."""
        sid = self.unit.setup_id
        if self._credit_setup != sid:
            self._credit, self._credit_setup = {}, sid
        bin_w = math.pi / PAIR_BINS
        nb = min(int(round((az_max - az_min) / bin_w)), 2 * PAIR_BINS)
        if nb <= 0:
            return float(n_cols)
        cr = self._credit.setdefault(int(round(step * 1e9)), np.zeros((2, PAIR_BINS), bool))
        b0 = int(math.floor((az_min + math.pi) / bin_w + 0.5))
        charged = 0
        for b in range(b0, b0 + nb):
            side, q = (b // PAIR_BINS) % 2, b % PAIR_BINS
            if cr[side, q]:
                cr[side, q] = False
            else:
                charged += 1
                cr[1 - side, q] = True
        return n_cols * charged / nb

    def duration(self, n_cols: float, step: float, n_returns: int, settle: bool) -> float:
        """Seconds for n_cols columns of head rotation at this step (see charged_columns)."""
        base = n_cols / self.p.turn_rate(step)
        return base + (self.p.settle_s if settle else 0.0) + n_returns / 1e6 * self.p.upload_s_per_mpts

    def targets_duration(self, n_obs: int, settle: bool) -> float:
        return 10.0 + 0.2 * n_obs + (self.p.settle_s if settle else 0.0)

    # ------------------------------------------------------------------ capture
    def capture(
        self, az_min: float, az_max: float, el_min: float, el_max: float, step: float
    ) -> CaptureResult:
        p = self.p
        az, el = grid_axes(az_min, az_max, max(el_min, self.el_floor), max(el_max, self.el_floor), step)
        n_az, n_el = len(az), len(el)
        n_rays = n_az * n_el
        if n_rays > CAP_RAYS:
            raise CaptureTooLarge(f"capture of {n_rays} rays exceeds the {CAP_RAYS} cap; split the window")
        rng = child_rng(self.seed, "capture", self.sensor_id, self.capture_count)
        self.capture_count += 1
        res_az = (float(az_min), float(az_max))
        res_el = (float(el[0]) if n_el else 0.0, float(el[-1]) if n_el else 0.0)
        if n_rays == 0:
            return CaptureResult(
                np.zeros((0, 3), np.float32), np.zeros(0, np.float32), np.zeros(0, np.uint8),
                0, n_az, n_el, 0, res_az, res_el,
            )  # fmt: skip

        T = self.true_pose()
        Rm, o = T[:3, :3], T[:3, 3]
        off0, ppm, _ = self.setup_params(self.unit.setup_id)
        b10 = 0.5 * (p.beam_exit + p.beam_div * 10.0)
        dil = int(min(3, max(0, math.ceil(b10 / (step * 10.0)) - 1)))
        cols_per = max(1, BATCH_RAYS // n_el)

        xyz_l, q_l, m_l = [], [], []
        n_sub_total = 0
        for c0 in range(0, n_az, cols_per):
            c1 = min(n_az, c0 + cols_per)
            h0, h1 = max(0, c0 - HALO_COLS), min(n_az, c1 + HALO_COLS)
            nc = h1 - h0
            azn = az[h0:h1, None] + rng.normal(0.0, p.ang_sigma, (nc, n_el))
            eln = el[None, :] + rng.normal(0.0, p.ang_sigma, (nc, n_el))
            ce = np.cos(eln)
            ds = np.stack([ce * np.cos(azn), ce * np.sin(azn), np.sin(eln)], axis=-1).reshape(-1, 3)
            dw = ds @ Rm.T
            res = self.world.cast(np.broadcast_to(o, (len(dw), 3)), dw)
            t_all = res["t"].astype(np.float64)
            hit_all = np.isfinite(t_all)
            tt = np.where(hit_all, t_all, 1e3).reshape(nc, n_el)

            # --- candidate mixed pixels: second difference of the range image along both grid
            # axes exceeds 3 beam radii (a step edge within the footprint; planar slopes have a
            # zero second difference so they are not candidates, grazing slopes are handled by
            # the analytic rule below), dilated by the beam footprint expressed in pixels.
            bb3 = 1.5 * (p.beam_exit + p.beam_div * tt)
            cand = np.zeros((nc, n_el), bool)
            if nc > 2:
                d0 = np.abs(tt[2:] + tt[:-2] - 2.0 * tt[1:-1]) > bb3[1:-1]
                cand[1:-1] |= d0
            if n_el > 2:
                d1 = np.abs(tt[:, 2:] + tt[:, :-2] - 2.0 * tt[:, 1:-1]) > bb3[:, 1:-1]
                cand[:, 1:-1] |= d1
            if dil:
                cand = binary_dilation(cand, iterations=dil)
            cand &= hit_all.reshape(nc, n_el) & (tt < SUBRAY_MAX_RANGE_M)

            sl = slice(c0 - h0, c1 - h0)
            t = t_all.reshape(nc, n_el)[sl].reshape(-1).copy()
            hit = hit_all.reshape(nc, n_el)[sl].reshape(-1)
            d_core = dw.reshape(nc, n_el, 3)[sl].reshape(-1, 3)
            n_core = res["n"].reshape(nc, n_el, 3)[sl].reshape(-1, 3).astype(np.float64)
            cosi = np.abs(np.einsum("ij,ij->i", d_core, n_core))
            mixed = hit & (cosi < GRAZING_COS)  # analytic: slope > ~75 deg spans > 3 beam radii

            idx = np.flatnonzero(cand[sl].reshape(-1))
            if len(idx):
                dc, tc = d_core[idx], t[idx]
                bc = 0.5 * (p.beam_exit + p.beam_div * tc)
                up = np.array([0.0, 0.0, 1.0])
                e1 = np.cross(dc, up)
                bad = np.linalg.norm(e1, axis=1) < 1e-6
                e1[bad] = np.cross(dc[bad], np.array([1.0, 0.0, 0.0]))
                e1 /= np.linalg.norm(e1, axis=1, keepdims=True)
                e2 = np.cross(dc, e1)
                sub_d = []
                for e, sgn in ((e1, 1.0), (e1, -1.0), (e2, 1.0), (e2, -1.0)):
                    q = dc * tc[:, None] + (sgn * bc)[:, None] * e
                    sub_d.append(q / np.linalg.norm(q, axis=1, keepdims=True))
                sub_d = np.concatenate(sub_d)
                ts = self.world.cast_t(np.broadcast_to(o, (len(sub_d), 3)), sub_d).astype(np.float64)
                ts = ts.reshape(4, len(idx))
                n_sub_total += 4 * len(idx)
                fin = np.isfinite(ts)
                differs = (~fin | (np.abs(ts - tc) > 3.0 * bc)).any(axis=0)
                cnt = fin.sum(axis=0)
                mean = np.where(fin, ts, 0.0).sum(axis=0) / np.maximum(cnt, 1)
                use = differs & (cnt > 0)
                t[idx[use]] = mean[use]
                mixed[idx[differs]] = True

            valid = hit & (t >= p.rmin) & (t <= p.rmax)
            iv = np.flatnonzero(valid)
            inc = np.degrees(np.arccos(np.clip(cosi[iv], 0.0, 1.0)))
            p_keep = np.clip((p.inc_hi - inc) / (p.inc_hi - p.inc_lo), 0.0, 1.0)
            keep = rng.random(len(iv)) < p_keep
            ik = iv[keep]
            R = t[ik]
            sigma = p.factor * (p.a + p.b * R) / np.maximum(cosi[ik], 0.2)
            r_meas = R + rng.normal(0.0, 1.0, len(ik)) * sigma + off0 + ppm * 1e-6 * R
            ci, ei = ik // n_el, ik % n_el
            azk, elk = az[c0 + ci], el[ei]
            cek = np.cos(elk)
            xyz = np.stack([cek * np.cos(azk), cek * np.sin(azk), np.sin(elk)], axis=1) * r_meas[:, None]
            xyz_l.append(xyz.astype(np.float32))
            q_l.append(sigma.astype(np.float32))
            m_l.append(mixed[ik].astype(np.uint8))

        xyz = np.concatenate(xyz_l) if xyz_l else np.zeros((0, 3), np.float32)
        q = np.concatenate(q_l) if q_l else np.zeros(0, np.float32)
        m = np.concatenate(m_l) if m_l else np.zeros(0, np.uint8)
        return CaptureResult(xyz, q, m, n_rays, n_az, n_el, n_sub_total, res_az, res_el)

    # ------------------------------------------------------------------ targets
    def scan_targets(self):
        """Visible survey spheres: [(target_id, centre_sensor_frame, cov3x3), ...]."""
        from sim.sensors.targets import scan_targets

        rng = child_rng(self.seed, "targets", self.sensor_id, self.target_scan_count)
        self.target_scan_count += 1
        return scan_targets(self, rng)
