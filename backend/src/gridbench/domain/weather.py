"""Cloud model: moving cloud cells over the plant.

Each cell has a start time, a duration and an opacity. Inverters sit at different
spatial offsets (seconds of cloud travel), so a passing cloud shades them one after
another instead of all at once — like a real plant. Near cloud edges irradiance briefly
overshoots the clear-sky value (cloud-edge enhancement, up to ~+12 %).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta

EDGE_WINDOW_S = 25.0
EDGE_GAIN = 0.12
MAX_CELLS = 200


@dataclass(frozen=True)
class CloudCell:
    start: datetime
    duration_s: float
    opacity: float  # fraction of irradiance removed at the cell core (0..0.95)
    manual: bool = False

    @property
    def end(self) -> datetime:
        return self.start + timedelta(seconds=self.duration_s)


@dataclass
class WeatherState:
    mode: str = "auto"  # auto: climate of the site | manual: fixed cover | clear
    manual_cover: float = 0.0  # 0..1 used when mode == "manual"
    cloudiness_override: float | None = None
    cells: list[CloudCell] = field(default_factory=list)


class CloudModel:
    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self.state = WeatherState()
        self._last_spawn: datetime | None = None

    def inject(self, now: datetime, opacity: float, duration_s: float) -> CloudCell:
        cell = CloudCell(now, max(5.0, duration_s), max(0.05, min(0.95, opacity)), True)
        self._push(cell)
        return cell

    def clear(self) -> None:
        self.state.cells = []

    def step(self, now: datetime, site_cloudiness: float) -> None:
        """Spawn climate-driven cells; dt-agnostic so time-lapse stays consistent."""
        self._prune(now)
        if self.state.mode != "auto":
            self._last_spawn = now
            return
        cloudiness = self.state.cloudiness_override
        if cloudiness is None:
            cloudiness = site_cloudiness
        if self._last_spawn is None or now < self._last_spawn:
            self._last_spawn = now
            return
        elapsed = (now - self._last_spawn).total_seconds()
        # Mean gap between clouds: ~40 min on a clear site, ~2 min on an overcast one.
        mean_gap = 120.0 + (1 - cloudiness) ** 2 * 2400.0
        cursor = self._last_spawn
        while elapsed > 0:
            gap = self._rng.expovariate(1 / mean_gap)
            if gap > elapsed:
                break
            cursor += timedelta(seconds=gap)
            elapsed -= gap
            duration = self._rng.uniform(20, 120) + cloudiness * self._rng.uniform(30, 420)
            opacity = min(0.9, self._rng.uniform(0.25, 0.55) + cloudiness * self._rng.uniform(0, 0.35))
            self._push(CloudCell(cursor, duration, opacity))
        self._last_spawn = cursor if elapsed > 0 else now

    def clear_sky_index(self, now: datetime, offset_s: float = 0.0) -> float:
        """Fraction of clear-sky irradiance reaching a point delayed by `offset_s`."""
        if self.state.mode == "manual":
            return max(0.05, 1 - 0.9 * self.state.manual_cover)
        t = now - timedelta(seconds=offset_s)
        shade = 0.0  # overlapping cells do not stack: the thickest one dominates
        enhancement = 0.0
        for cell in self.state.cells:
            if cell.start <= t < cell.end:
                shade = max(shade, cell.opacity * _core_profile(cell, t))
            else:
                gap = min(abs((t - cell.start).total_seconds()), abs((t - cell.end).total_seconds()))
                if gap < EDGE_WINDOW_S:
                    enhancement = max(enhancement, EDGE_GAIN * (1 - gap / EDGE_WINDOW_S) * cell.opacity)
        index = 1.0 - shade
        return max(0.05, index) * (1 + enhancement if index > 0.97 else 1)

    def _push(self, cell: CloudCell) -> None:
        self.state.cells.append(cell)
        if len(self.state.cells) > MAX_CELLS:
            self.state.cells = self.state.cells[-MAX_CELLS:]

    def _prune(self, now: datetime) -> None:
        horizon = now - timedelta(minutes=30)
        self.state.cells = [c for c in self.state.cells if c.end > horizon and c.start < now + timedelta(hours=2)]


def _core_profile(cell: CloudCell, t: datetime) -> float:
    """Soft edges: opacity ramps over the first/last 15 % of the cell."""
    pos = (t - cell.start).total_seconds() / cell.duration_s
    edge = 0.15
    if pos < edge:
        return pos / edge
    if pos > 1 - edge:
        return (1 - pos) / edge
    return 1.0
