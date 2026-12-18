"""Simulated clock: adjustable time of day and time-lapse speed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

MAX_SPEED = 3600.0
MIN_SPEED = 0.1


@dataclass(frozen=True)
class ClockSnapshot:
    sim_time: datetime
    speed: float
    paused: bool


class SimClock:
    """Simulation time decoupled from wall time.

    `advance(real_dt)` moves the clock `real_dt * speed` seconds unless paused.
    The returned value is the simulated delta, used by every model to integrate.
    """

    def __init__(self, start: datetime | None = None, speed: float = 1.0) -> None:
        self._now = start or datetime.now().replace(microsecond=0)
        self._speed = _clamp_speed(speed)
        self._paused = False

    @property
    def now(self) -> datetime:
        return self._now

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def paused(self) -> bool:
        return self._paused

    def advance(self, real_dt: float) -> float:
        if self._paused:
            return 0.0
        sim_dt = real_dt * self._speed
        self._now += timedelta(seconds=sim_dt)
        return sim_dt

    def set_time(self, value: datetime) -> None:
        self._now = value.replace(tzinfo=None)

    def set_speed(self, speed: float) -> None:
        self._speed = _clamp_speed(speed)

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    def snapshot(self) -> ClockSnapshot:
        return ClockSnapshot(self._now, self._speed, self._paused)


def _clamp_speed(speed: float) -> float:
    return max(MIN_SPEED, min(MAX_SPEED, float(speed)))
