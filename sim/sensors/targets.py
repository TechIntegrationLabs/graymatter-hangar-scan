"""Survey-sphere acquisition scan (ScanTargets). PRIVILEGED (uses true target centres)."""
from __future__ import annotations

import math

import numpy as np

from sim.world import SPHERE_GID

EL_MIN = math.radians(-60.0)
EL_MAX = math.radians(90.0)


def scan_targets(tls, rng: np.random.Generator):
    """Visible spheres within target_detection_max_m with a clear line of sight (the first
    hit along the ray to the centre must be that sphere). Centre in the sensor frame with
    sigma = target_centre_sigma * max(1, R/10) per axis, angular lateral noise, and the
    station range offset along the line of sight. Returns [(id, centre[3], cov[9]), ...]."""
    p = tls.p
    world = tls.world
    T = tls.true_pose()
    Rm, o = T[:3, :3], T[:3, 3]
    c = world.target_true_xyz
    if len(c) == 0:
        return []
    v = c - o
    r = np.linalg.norm(v, axis=1)
    vs = v @ Rm  # R^T v
    el = np.arcsin(np.clip(vs[:, 2] / np.maximum(r, 1e-9), -1, 1))
    el_lo = max(EL_MIN, getattr(tls, "el_floor", EL_MIN))  # a low mounting hides part of the dome
    cand = np.flatnonzero((r <= p.tgt_max) & (r >= p.rmin) & (el >= el_lo) & (el <= EL_MAX))
    if len(cand) == 0:
        return []
    d = v[cand] / r[cand, None]
    res = world.cast(np.broadcast_to(o, (len(cand), 3)), d, normals=False)
    vis = (res["gid"] == SPHERE_GID) & (res["pid"] // world.sphere_nf == cand)
    out = []
    off0, ppm, _ = tls.setup_params(tls.unit.setup_id)
    for k in np.flatnonzero(vis):
        i = int(cand[k])
        R = float(r[i])
        u = vs[i] / R
        P = np.eye(3) - np.outer(u, u)
        sc = p.tgt_sigma * max(1.0, R / 10.0)
        sl = p.ang_sigma * R
        noise = sc * rng.normal(size=3) + sl * (P @ rng.normal(size=3))
        off = off0 + ppm * 1e-6 * R
        meas = vs[i] + noise + off * u
        s_off2 = p.off_a**2 + (p.off_ppm * 1e-6 * R) ** 2
        cov = sc**2 * np.eye(3) + sl**2 * P + s_off2 * np.outer(u, u)
        out.append((world.target_ids[i], meas.tolist(), cov.reshape(-1).tolist()))
    return out
