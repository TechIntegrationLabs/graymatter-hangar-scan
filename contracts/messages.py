"""Contracts v1: the ONLY data that crosses the simulator -> controller boundary.

Frozen 2026-12-12. Change only through the integrator.

Design rules
- Every field the controller can receive is listed here. A compliance test rejects
  any field name that looks like ground truth (see FORBIDDEN_FIELD_PATTERN).
- Point coordinates are delivered in the SENSOR frame. The controller alone decides
  the world pose used to place them (rule 8).
- Arrays travel as raw little-endian bytes with dtype + shape (see codec.py).
- Units: metres, radians, seconds of simulated mission time.

Frames
- world: hangar STL frame (+Z up, origin floor centre).
- TLS sensor frame: origin at the optical centre; z along the instrument's vertical
  axis, x towards azimuth 0. Azimuth = atan2(y, x), elevation = asin(z / r).
- rover base frame: origin on the floor below the base centre, x forward, z up.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

CONTRACT_VERSION = "1.0.0"

FORBIDDEN_FIELD_PATTERN = re.compile(
    r"(vertices|faces|mesh|stl|^gt_|_gt$|true_|object_pose|normal|face_id|coverage|truth)",
    re.IGNORECASE,
)

# ----------------------------------------------------------------------------- commands
# controller -> simulator


@dataclass
class Hello:
    """First message. Simulator replies with FleetInfo."""

    contract_version: str = CONTRACT_VERSION


@dataclass
class MoveBase:
    """Drive a ground carrier along a planned polyline of (x, y, yaw) waypoints in the
    controller's ESTIMATED world frame. The simulator executes it with its own true
    pose + odometry error, so the robot ends near, not at, the commanded pose."""

    unit_id: str
    waypoints: np.ndarray  # float64 [K,3] (x, y, yaw)


@dataclass
class MoveCrane:
    """Move the overhead crane: bridge along X, trolley along Y, hook/head height z."""

    unit_id: str
    bridge_x: float
    trolley_y: float
    head_z: float


@dataclass
class ScanTargets:
    """Quick target-acquisition scan (survey spheres / checkerboards) from a TLS.

    target_ids: surveyed targets to aim at (the controller picks them from the survey file
    and its own pose estimate). Empty = search the whole dome for every target.
    """

    sensor_id: str
    target_ids: list[str] = field(default_factory=list)


@dataclass
class Capture:
    """Windowed area scan. Angles in the sensor frame. step = angular increment (rad)."""

    sensor_id: str
    az_min: float
    az_max: float
    el_min: float
    el_max: float
    step: float


@dataclass
class Dock:
    unit_id: str


@dataclass
class Finish:
    reason: str = "done"


COMMANDS = (Hello, MoveBase, MoveCrane, ScanTargets, Capture, Dock, Finish)

# ----------------------------------------------------------------------------- replies
# simulator -> controller


@dataclass
class UnitInfo:
    unit_id: str
    kind: str  # "rover" | "crane"
    product: str  # e.g. "AgileX Ranger Mini 3.0"
    sensor_ids: list[str]
    # Nominal (designed, published) mounting of each sensor on the carrier: 4x4 row-major.
    # This is calibration data, not truth: the sim adds its own extrinsic error.
    sensor_mounts: dict[str, list[float]]
    start_estimate: list[float]  # (x, y, yaw) for rovers; (bridge_x, trolley_y, head_z) crane


@dataclass
class FleetInfo:
    contract_version: str
    units: list[UnitInfo]
    hangar_sha256: str


@dataclass
class OdometryReading:
    unit_id: str
    t: float
    pose_estimate: list[float]  # (x, y, yaw) dead-reckoned, noisy (GMR prior)


@dataclass
class CraneEncoderReading:
    unit_id: str
    t: float
    bridge_x: float
    trolley_y: float
    head_z: float


@dataclass
class ImuTilt:
    sensor_id: str
    t: float
    roll: float
    pitch: float
    motion_rms: float  # angular motion during the last capture (rad), sway indicator


@dataclass
class BatteryState:
    unit_id: str
    t: float
    soc: float  # 0..1
    charging: bool


@dataclass
class SafetyEvent:
    """Only what a real robot would know: it stopped or bumped. No contact geometry."""

    unit_id: str
    t: float
    kind: str  # "stop" | "bump" | "blocked"
    message: str = ""


@dataclass
class TargetObservation:
    target_id: str
    centre: list[float]  # sensor frame (x, y, z)
    cov: list[float]  # 3x3 row-major, metres^2


@dataclass
class TargetScan:
    sensor_id: str
    t: float
    observations: list[TargetObservation]
    tilt: ImuTilt | None = None


@dataclass
class PointBatch:
    """One windowed capture. xyz in the SENSOR frame (float32 [N,3]).
    quality: float32 [N] predicted 1-sigma range noise (m) as the instrument reports
    it from return intensity; mixed: uint8 [N] 1 if the instrument flagged a mixed /
    edge return. Hash-chained and HMAC-signed by the simulator (signing.py)."""

    packet_id: int
    prev_hash: str
    hmac: str
    sensor_id: str
    t: float
    xyz: np.ndarray
    quality: np.ndarray
    mixed: np.ndarray
    az: tuple[float, float] = (0.0, 0.0)
    el: tuple[float, float] = (0.0, 0.0)
    step: float = 0.0
    tilt: ImuTilt | None = None


@dataclass
class Ack:
    """Reply to every motion / capture command."""

    ok: bool
    t: float  # unit clock after the command (mission time of that unit)
    mission_time: float  # max over all unit clocks
    odometry: list[OdometryReading] = field(default_factory=list)
    crane: list[CraneEncoderReading] = field(default_factory=list)
    battery: list[BatteryState] = field(default_factory=list)
    safety: list[SafetyEvent] = field(default_factory=list)
    message: str = ""


REPLIES = (
    UnitInfo, FleetInfo, OdometryReading, CraneEncoderReading, ImuTilt, BatteryState,
    SafetyEvent, TargetObservation, TargetScan, PointBatch, Ack,
)

ALL_TYPES: dict[str, type] = {c.__name__: c for c in COMMANDS + REPLIES}


def controller_facing_field_names() -> list[tuple[str, str]]:
    """(type, field) for every reply type: used by the denylist compliance test."""
    from dataclasses import fields

    return [(t.__name__, f.name) for t in REPLIES for f in fields(t)]


def assert_no_forbidden_fields(obj: Any) -> None:
    """Recursive runtime guard used by the simulator before sending anything."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and FORBIDDEN_FIELD_PATTERN.search(k):
                raise ValueError(f"forbidden field crossing boundary: {k}")
            assert_no_forbidden_fields(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            assert_no_forbidden_fields(v)
