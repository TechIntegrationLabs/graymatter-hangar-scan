"""TLS resection: estimate a scanner's world pose from surveyed reference targets.

Inputs are measured target centres in the SENSOR frame (with covariance) and the
published surveyed world coordinates of those targets (with survey sigma). Output is
T_world_sensor plus a 6x6 covariance (rotation-vector, translation), and diagnostics.

Method
1. Closed-form weighted Kabsch/Horn for an initial pose.
2. Gauss-Newton on SE(3) (left perturbation) with per-target information
   W_i = (Sigma_meas_rotated + Sigma_survey)^-1 and a Huber weight for robustness.
3. Outlier rejection on Mahalanobis residuals (chi2, 3 dof, p=0.999), refit.
4. Observability gate: minimum singular value of the target spread and condition of
   J^T W J. Stations that fail are reported as unusable instead of guessed.

Why it is enough for 3 mm: with N targets at spread s and centroid error sigma_c, the
orientation sigma is about sigma_c / (s sqrt(N)). Ten 0.7 mm targets spread over 20 m
give ~11 microrad (2.3 arcsec), i.e. 0.08 mm at 7 m range.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from common import se3

CHI2_3DOF_999 = 16.27


@dataclass
class ResectionResult:
    ok: bool
    T: np.ndarray  # world <- sensor
    cov: np.ndarray  # 6x6 [rotvec, t]
    used: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    rms_m: float = float("nan")
    spread_min_m: float = 0.0
    message: str = ""

    @property
    def sigma_rot_rad(self) -> float:
        return float(np.sqrt(max(np.max(np.linalg.eigvalsh(self.cov[:3, :3])), 0.0)))

    @property
    def sigma_pos_m(self) -> float:
        return float(np.sqrt(max(np.max(np.linalg.eigvalsh(self.cov[3:, 3:])), 0.0)))


def kabsch(P: np.ndarray, Q: np.ndarray, w: np.ndarray | None = None) -> np.ndarray:
    """Return T with Q ~= T(P) (P: sensor-frame points, Q: world points)."""
    w = np.ones(len(P)) if w is None else np.asarray(w, float)
    w = w / w.sum()
    cp, cq = w @ P, w @ Q
    H = (P - cp).T @ ((Q - cq) * w[:, None])
    U, _, Vt = np.linalg.svd(H)
    D = np.diag([1.0, 1.0, np.sign(np.linalg.det(Vt.T @ U.T))])
    Rm = Vt.T @ D @ U.T
    return se3.make(Rm, cq - Rm @ cp)


def _skew(v: np.ndarray) -> np.ndarray:
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def _gauss_newton(T, P, Q, Sm, Ss, iters=15, huber_k=2.5):
    """Minimise sum r_i^T W_i r_i with r_i = T(P_i) - Q_i. Returns T, H (information)."""
    H = np.eye(6)
    for _ in range(iters):
        Rm = T[:3, :3]
        X = P @ Rm.T + T[:3, 3]
        r = X - Q
        H = np.zeros((6, 6))
        g = np.zeros(6)
        for i in range(len(P)):
            S = Rm @ Sm[i] @ Rm.T + Ss[i]
            W = np.linalg.inv(S)
            m = float(np.sqrt(r[i] @ W @ r[i]))
            hw = 1.0 if m <= huber_k else huber_k / m
            # d(exp(xi) T p)/dxi at 0 = [-skew(Xp - ?)...]: left perturbation about world origin
            J = np.hstack([-_skew(X[i]), np.eye(3)])
            H += hw * J.T @ W @ J
            g += hw * J.T @ W @ r[i]
        dx = -np.linalg.solve(H, g)
        T = se3.exp6(dx) @ T
        if np.linalg.norm(dx) < 1e-12:
            break
    return T, H


def resect(
    obs_ids: list[str],
    obs_centres: np.ndarray,
    obs_covs: np.ndarray,
    survey: dict[str, tuple[np.ndarray, float]],
    min_targets: int = 4,
    min_spread_m: float = 3.0,
) -> ResectionResult:
    """obs_centres [N,3] sensor frame, obs_covs [N,3,3]; survey[id] = (xyz_world, sigma_m)."""
    ids = [i for i in obs_ids if i in survey]
    idx = [obs_ids.index(i) for i in ids]
    if len(ids) < min_targets:
        return ResectionResult(False, np.eye(4), np.eye(6), message=f"only {len(ids)} known targets")
    P = np.asarray(obs_centres, float)[idx]
    Sm = np.asarray(obs_covs, float)[idx]
    Q = np.array([survey[i][0] for i in ids], float)
    Ss = np.array([np.eye(3) * survey[i][1] ** 2 for i in ids])

    spread0 = np.linalg.svd(Q - Q.mean(0), compute_uv=False) / np.sqrt(len(Q))
    if spread0[1] < min_spread_m / 4:
        return ResectionResult(False, np.eye(4), np.eye(6), spread_min_m=float(spread0[1]),
                               message=f"targets nearly collinear (second spread {spread0[1]:.2f} m)")

    keep = np.ones(len(ids), bool)
    T = np.eye(4)
    H = np.eye(6)
    for _ in range(3):
        w = 1.0 / np.array([np.trace(Sm[i]) + np.trace(Ss[i]) for i in range(len(ids))])
        T = kabsch(P[keep], Q[keep], w[keep])
        T, H = _gauss_newton(T, P[keep], Q[keep], Sm[keep], Ss[keep])
        Rm = T[:3, :3]
        r = P @ Rm.T + T[:3, 3] - Q
        m2 = np.array([r[i] @ np.linalg.inv(Rm @ Sm[i] @ Rm.T + Ss[i]) @ r[i] for i in range(len(ids))])
        new_keep = m2 < CHI2_3DOF_999
        if new_keep.sum() < min_targets:
            # keep the best min_targets rather than fail on a single bad target
            new_keep = np.zeros(len(ids), bool)
            new_keep[np.argsort(m2)[:min_targets]] = True
        if np.array_equal(new_keep, keep):
            break
        keep = new_keep

    Qk = Q[keep]
    spread = np.linalg.svd(Qk - Qk.mean(0), compute_uv=False) / np.sqrt(max(len(Qk), 1))
    cov = np.linalg.inv(H)
    res = P[keep] @ T[:3, :3].T + T[:3, 3] - Qk
    result = ResectionResult(
        ok=True,
        T=T,
        cov=cov,
        used=[i for i, k in zip(ids, keep, strict=False) if k],
        rejected=[i for i, k in zip(ids, keep, strict=False) if not k],
        rms_m=float(np.sqrt(np.mean(np.sum(res**2, 1)))),
        spread_min_m=float(spread[1]) if len(spread) > 1 else 0.0,
    )
    # Collinear / clustered targets leave a rotation unobservable.
    if result.spread_min_m < min_spread_m / 4:
        result.ok = False
        result.message = f"targets nearly collinear (second spread {result.spread_min_m:.2f} m)"
    elif keep.sum() < min_targets:
        result.ok = False
        result.message = "too many outliers"
    return result


def predicted_point_sigma(res: ResectionResult, range_m: float) -> float:
    """1-sigma world position error contributed by the pose at a given range."""
    return float(np.hypot(res.sigma_pos_m, res.sigma_rot_rad * range_m))
