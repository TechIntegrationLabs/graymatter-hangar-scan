import json

from contracts import messages as m
from controller.mission import Mission


class _BumpClient:
    def call(self, msg):
        return m.Ack(
            t=12.0,
            mission_time=12.0,
            ok=False,
            safety=[m.SafetyEvent(unit_id="rover_0", t=12.0, kind="bump", message="stopped")],
        )


def test_safety_event_is_logged_without_crashing(tmp_path, monkeypatch):
    monkeypatch.delenv("HANGAR_CFG_OVERRIDES", raising=False)
    mis = Mission(_BumpClient(), tmp_path, log=lambda s: None)
    mis.clock = {"rover_0": 0.0}
    ack = mis.call(m.MoveBase(unit_id="rover_0", waypoints=[[0.0, 0.0, 0.0]]))
    mis.plan_f.close()
    assert not ack.ok
    assert mis.safety == [{"unit": "rover_0", "t": 12.0, "event": "bump", "message": "stopped"}]
    rows = [json.loads(line) for line in (tmp_path / "plan.jsonl").read_text().splitlines()]
    assert rows[-1]["kind"] == "safety" and rows[-1]["event"] == "bump"
