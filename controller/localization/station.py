"""Station localization: TLS target scan + surveyed spheres -> world pose of the scanner.

A failed resection makes the station unusable. There is deliberately no fallback to
odometry for point placement.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml

from contracts.messages import TargetScan
from controller.localization.resection import resect

SURVEY_PATH = Path(__file__).resolve().parents[2] / "config" / "survey_targets.yaml"


@dataclass
class StationPose:
    T_world_sensor: np.ndarray
    cov6: np.ndarray
    ok: bool
    used: list[str] = field(default_factory=list)
    rms: float = float("nan")
    message: str = ""
    sensor_id: str = ""
    range_offset: float = 0.0  # per-setup range constant applied to this station's points (m)
    sigma_range_offset: float = 0.0

    @property
    def sigma_rot(self) -> float:
        return float(np.sqrt(max(np.max(np.linalg.eigvalsh(self.cov6[:3, :3])), 0.0)))

    @property
    def sigma_pos(self) -> float:
        return float(np.sqrt(max(np.max(np.linalg.eigvalsh(self.cov6[3:, 3:])), 0.0)))

    @property
    def origin(self) -> np.ndarray:
        return self.T_world_sensor[:3, 3]


def load_survey(path: Path | str = SURVEY_PATH) -> tuple[dict[str, tuple[np.ndarray, float]], float]:
    d = yaml.safe_load(open(path, encoding="utf-8"))
    sig = float(d["survey_sigma_m"])
    return {t["id"]: (np.array(t["xyz"], float), sig) for t in d["targets"]}, sig


def localize_station(scan: TargetScan, survey: dict | None = None, **resect_kw) -> StationPose:
    if survey is None:
        survey, _ = load_survey()
    ids = [o.target_id for o in scan.observations]
    if not ids:
        return StationPose(np.eye(4), np.eye(6), False, message="no targets observed",
                           sensor_id=scan.sensor_id)
    P = np.array([o.centre for o in scan.observations], float)
    C = np.array([np.asarray(o.cov, float).reshape(3, 3) for o in scan.observations])
    res = resect(ids, P, C, survey, **resect_kw)
    if not res.ok:
        return StationPose(np.eye(4), np.eye(6), False, list(res.used), res.rms_m, res.message,
                           scan.sensor_id)
    est = resect_kw.get("range_offset_prior_m") is not None and np.isfinite(res.sigma_range_offset_m)
    return StationPose(res.T, res.cov, True, list(res.used), res.rms_m, res.message, scan.sensor_id,
                       range_offset=res.range_offset_m if est else 0.0,
                       sigma_range_offset=res.sigma_range_offset_m if est else 0.0)


def sensor_to_world(T: np.ndarray, xyz: np.ndarray) -> np.ndarray:
    """float64 math, float32 output."""
    p = np.asarray(xyz, np.float64)
    return (p @ T[:3, :3].T + T[:3, 3]).astype(np.float32)
