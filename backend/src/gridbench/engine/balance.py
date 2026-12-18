"""Plant energy balance: instantaneous flows at the utility boundary, self-consumption and
the day's energy ledger (reset at simulated midnight), plus a per-simulated-minute trend.

Utility boundary = buses not fed by a transformer (their own grid connection). Grid > 0
imports, < 0 exports. Self-consumption = load served by on-site generation, i.e. the load
that is not imported (nearest source first, same rule as Simulation._pv_shares)."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .simulation import Simulation

DAY_POINTS = 24 * 60          # one sample per simulated minute


@dataclass
class DayLedger:
    day: date | None = None
    gen_kwh: float = 0.0
    load_kwh: float = 0.0
    import_kwh: float = 0.0
    export_kwh: float = 0.0
    self_kwh: float = 0.0
    bess_charge_kwh: float = 0.0
    bess_discharge_kwh: float = 0.0


@dataclass
class EnergyBalance:
    gen_kw: float = 0.0          # PV inverters AC output
    load_kw: float = 0.0
    grid_kw: float = 0.0         # + import / − export at the utility boundary
    bess_kw: float = 0.0         # + discharge / − charge
    self_kw: float = 0.0         # load met by on-site sources
    ledger: DayLedger = field(default_factory=DayLedger)
    trend: deque = field(default_factory=lambda: deque(maxlen=DAY_POINTS))
    _last_minute: str = ""

    def step(self, sim: Simulation, dt: float) -> None:
        self.gen_kw = sum(s.runtime.reading.ac_power_w for s in sim.inverters.values()) / 1000
        self.load_kw = sum(b.load_kw for b in sim.buses.values())
        self.bess_kw = sum(b.runtime.reading.p_kw for b in sim.batteries.values())
        self.grid_kw = sum(b.load_kw + b.trafo_kw - b.gen_kw for b in sim.buses.values()
                           if sim.feeding_transformer(b.cfg.id) is None and sim.bus_live(b.cfg.id))
        self.self_kw = max(0.0, min(self.load_kw, self.load_kw - max(0.0, self.grid_kw)))
        self._accumulate(sim, dt)
        self._sample(sim)

    def _accumulate(self, sim: Simulation, dt: float) -> None:
        today = sim.clock.now.date()
        if self.ledger.day != today:
            self.ledger = DayLedger(day=today)
        h = dt / 3600
        lg = self.ledger
        lg.gen_kwh += self.gen_kw * h
        lg.load_kwh += self.load_kw * h
        lg.import_kwh += max(0.0, self.grid_kw) * h
        lg.export_kwh += max(0.0, -self.grid_kw) * h
        lg.self_kwh += self.self_kw * h
        lg.bess_discharge_kwh += max(0.0, self.bess_kw) * h
        lg.bess_charge_kwh += max(0.0, -self.bess_kw) * h

    def _sample(self, sim: Simulation) -> None:
        minute = sim.clock.now.strftime("%Y-%m-%dT%H:%M")
        if minute == self._last_minute:
            return
        self._last_minute = minute
        self.trend.append({"t": minute + ":00", "gen_kw": round(self.gen_kw, 3),
                           "load_kw": round(self.load_kw, 3), "net_kw": round(self.grid_kw, 3),
                           "bess_kw": round(self.bess_kw, 3)})

    def view(self) -> dict:
        lg = {k: (round(v, 3) if isinstance(v, float) else v)
              for k, v in asdict(self.ledger).items() if k != "day"}
        sources = self.gen_kw + max(0.0, self.bess_kw)
        return {
            "gen_kw": round(self.gen_kw, 3), "load_kw": round(self.load_kw, 3),
            "grid_kw": round(self.grid_kw, 3), "bess_kw": round(self.bess_kw, 3),
            "self_kw": round(self.self_kw, 3),
            "self_pct_load": round(100 * self.self_kw / self.load_kw, 1) if self.load_kw > 1e-6 else None,
            "self_pct_gen": (round(100 * min(self.self_kw, sources) / sources, 1)
                             if sources > 1e-6 else None),
            "day": lg,
        }
