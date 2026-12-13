"""Mission clock: one clock per unit (units work in parallel). A command advances only
its own unit; mission time is the max over units."""
from __future__ import annotations


class MissionClock:
    def __init__(self) -> None:
        self._t: dict[str, float] = {}

    def add_unit(self, unit_id: str) -> None:
        self._t.setdefault(unit_id, 0.0)

    def now(self, unit_id: str) -> float:
        return self._t[unit_id]

    def advance(self, unit_id: str, dt: float) -> float:
        if dt < 0:
            raise ValueError("negative duration")
        self._t[unit_id] += float(dt)
        return self._t[unit_id]

    def reach(self, unit_id: str, t: float) -> float:
        """Move a unit's clock forward to t if it is not there yet (instruments working side by side)."""
        self._t[unit_id] = max(self._t[unit_id], float(t))
        return self._t[unit_id]

    def mission_time(self) -> float:
        return max(self._t.values(), default=0.0)

    def per_unit(self) -> dict[str, float]:
        return dict(self._t)
