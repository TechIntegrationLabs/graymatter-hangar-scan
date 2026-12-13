import json
import os

import numpy as np

from common import se3
from controller.mission import Mission


class _NoClient:
    def call(self, msg):  # pragma: no cover - odometry mode never talks to the instrument
        raise AssertionError(f"unexpected call {type(msg).__name__}")


def _mission(tmp_path, monkeypatch, overrides=None):
    if overrides is None:
        monkeypatch.delenv("HANGAR_CFG_OVERRIDES", raising=False)
    else:
        monkeypatch.setenv("HANGAR_CFG_OVERRIDES", json.dumps(overrides))
    mis = Mission(_NoClient(), tmp_path, log=lambda s: None)
    mis.kind = {"rover_0": "rover", "crane_0": "crane"}
    mis.sensor_of = {"rover_0": "tls_0", "crane_0": "tls_1"}
    mis.mount = {"tls_0": se3.from_xyz_rpy(0, 0, 1.6, 0, 0, 0), "tls_1": se3.from_xyz_rpy(0, 0, 0, np.pi, 0, 0)}
    mis.clock = {"rover_0": 3.0, "crane_0": 4.0}
    mis.odo = {"rover_0": np.array([5.0, -2.0, 0.5]), "crane_0": np.zeros(3)}
    mis.est = {"rover_0": np.array([9.0, 9.0, 9.0]), "crane_0": np.array([1.0, 2.0, 15.0])}
    return mis


def test_default_is_resection(tmp_path, monkeypatch):
    mis = _mission(tmp_path, monkeypatch)
    assert mis.cfg["localization"]["pose_source"] == "resection"
    mis.plan_f.close()


def test_override_selects_odometry_and_poses_from_dead_reckoning(tmp_path, monkeypatch):
    mis = _mission(tmp_path, monkeypatch, {"localization": {"pose_source": "odometry"}})
    assert mis.cfg["localization"]["pose_source"] == "odometry"
    assert "aimed_sectors" in mis.cfg["localization"]  # merged per section, other keys kept
    ok, rec = mis.localize("rover_0")  # _NoClient fails the test if a target scan is attempted
    assert ok and rec.targets_used == 0
    T = np.asarray(rec.T_world_sensor)
    assert np.allclose(T[:3, 3], [5.0, -2.0, 1.6])  # odometry, not the est (9, 9) a resection would set
    assert abs(se3.yaw_of(T) - 0.5) < 1e-9
    assert np.allclose(mis.est["rover_0"], [9.0, 9.0, 9.0])  # est is left alone
    ok, rec = mis.localize("crane_0")
    T = np.asarray(rec.T_world_sensor)
    assert np.allclose(T[:3, 3], [1.0, 2.0, 15.0]) and T[2, 2] < 0  # encoder pose, inverted mount
    assert rec.pose.ok and rec.sigma_pos_m > 0
    mis.plan_f.close()
    os.environ.pop("HANGAR_CFG_OVERRIDES", None)
