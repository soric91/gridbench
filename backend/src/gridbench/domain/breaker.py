"""Motorized circuit breakers around a busbar.

- INCOMING ("entrada"): utility side, before the busbar. Open → the busbar is dead.
- PV_TOTALIZER ("totalizador FV"): after the busbar, groups every inverter of that busbar.
  Open → all inverters lose the grid (anti-islanding trip); the site load stays fed.
- BESS_FEEDER ("alimentador BESS"): after the busbar, groups every battery of that busbar.
  Open → the batteries lose the grid (PCS trips); inverters and load are unaffected.

A motor operator closes/opens on remote command. After closing, the closing spring must
recharge before the next close (SPRING_RECHARGE_S). Auxiliary contacts are 24 VDC signals:
52a (closed), 52b (open) and a trip-alarm contact; they read ~24 V when made, ~0 V otherwise.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from .transport import TransportConfig

SPRING_RECHARGE_S = 4.0
AUX_SUPPLY_V = 24.0


class BreakerRole(StrEnum):
    INCOMING = "incoming"
    PV_TOTALIZER = "pv_totalizer"
    BESS_FEEDER = "bess_feeder"
    TRAFO_FEEDER = "trafo_feeder"


# Which breakers make sense on each voltage level: MV busbar = incoming + transformer feeder;
# LV busbar = incoming + PV totalizer + BESS feeder (inverters and batteries only live on LV).
MV_ROLES = {"incoming", "trafo_feeder"}
LV_ROLES = {"incoming", "pv_totalizer", "bess_feeder"}


ROLE_LABELS = {BreakerRole.INCOMING: "Entrada (antes del barraje)",
               BreakerRole.PV_TOTALIZER: "Totalizador FV (después del barraje)",
               BreakerRole.BESS_FEEDER: "Alimentador BESS (después del barraje)",
               BreakerRole.TRAFO_FEEDER: "Alimentador del transformador (MT, hacia el trafo)"}


class BreakerIoLink(BaseModel):
    """Hard-wired control through a remote I/O coupler (EX-1130). Channels are "slot:ch",
    ch 0-based. One DO = maintained contact (1 close, 0 open); with open_do = two pulse
    commands (rising edge on close_do closes, on open_do opens). DIs get the 52a / trip
    contacts so the master reads the real position."""

    rio_id: str
    close_do: str = Field(pattern=r"^\d+:\d+$")
    open_do: str | None = Field(default=None, pattern=r"^\d+:\d+$")
    closed_di: str | None = Field(default=None, pattern=r"^\d+:\d+$")
    tripped_di: str | None = Field(default=None, pattern=r"^\d+:\d+$")


class BreakerConfig(BaseModel):
    id: str
    in_service: bool = True   # False = out of service: kept in the plant, not simulated
    name: str
    bus_id: str
    role: BreakerRole
    spec_key: str = "gridbench_generic"      # devices/switchgear.py; old scenarios = generic
    rated_a: float = Field(default=250, gt=0, le=6300)
    transport: TransportConfig | None = None  # only when the reference talks Modbus
    closed: bool = True
    tripped: bool = False
    operations: int = Field(default=0, ge=0)
    io: BreakerIoLink | None = None

    @model_validator(mode="after")
    def _one_control_method(self) -> BreakerConfig:
        """Old scenarios: generic Modbus breaker that was also wired to a remote I/O
        (two control methods) becomes a hard-wired NSX + MT and loses its own Modbus."""
        if self.spec_key == "gridbench_generic" and self.io is not None:
            self.spec_key, self.transport = "schneider_nsx_mt", None
        return self


class BreakerRejected(Exception):
    """Command refused by the device (answered as Modbus exception 03)."""


@dataclass
class BreakerReading:
    closed: bool
    tripped: bool
    spring_charged: bool
    operations: int
    current_a: float = 0.0
    downstream_live: bool = False
    v_52a: float = 0.0
    v_52b: float = 0.0
    v_trip: float = 0.0


OVERCURRENT_PICKUP = 1.2   # × In, default 51P-1 setting (VERIFICAR: user setting in the relay)
OVERCURRENT_DELAY_S = 2.0


class BreakerRuntime:
    """State machine of one motorized breaker. Time is real (monotonic) seconds:
    the motor and spring do not speed up with the simulated clock."""

    def __init__(self, cfg: BreakerConfig, seed: int, close_s: float = 0.0, open_s: float = 0.0,
                 min_cycle_s: float | None = None, can_trip: bool = True) -> None:
        self.cfg = cfg
        self._rng = random.Random(seed)
        self._spring_ready_at = 0.0
        self.close_s, self.open_s, self.can_trip = close_s, open_s, can_trip
        self.min_cycle_s = min_cycle_s          # None = SPRING_RECHARGE_S (generic device)
        self.pending: tuple[bool, float] | None = None  # (close?, due) while the motor runs
        self.trip_cause = "manual" if cfg.tripped else ""
        # protection relay (e.g. REF615 51P-1): pickup A and definite time s; None = no relay
        self.pickup_a: float | None = None
        self.trip_delay_s = OVERCURRENT_DELAY_S
        self._over_since: float | None = None
        # measurements at the breaker for relays that publish them (set by the simulation)
        self.meter: dict = {"p_kw": 0.0, "q_kvar": 0.0, "pf": 1.0, "v_pu": 0.0}
        self.reading = BreakerReading(cfg.closed and not cfg.tripped, cfg.tripped, True,
                                      cfg.operations)
        self.changed = False  # persisted state must be saved

    def command(self, close: bool, now_s: float) -> None:
        rd = self.reading
        if self.pending is not None:
            raise BreakerRejected("maniobra en curso")
        if close == rd.closed:
            return
        if close:
            if rd.tripped:
                raise BreakerRejected("disparado: hacer reset antes de cerrar")
            if now_s < self._spring_ready_at:
                raise BreakerRejected("resorte de cierre cargándose")
            cycle = SPRING_RECHARGE_S if self.min_cycle_s is None else self.min_cycle_s
            self._spring_ready_at = now_s + cycle
        delay = self.close_s if close else self.open_s
        if delay > 0:
            self.pending = (close, now_s + delay)
            return
        self._move(close)

    def _move(self, close: bool) -> None:
        rd = self.reading
        rd.closed = close
        rd.operations += 1
        self._sync()

    def trip(self, cause: str = "manual") -> None:
        if not self.can_trip:
            raise BreakerRejected("el equipo no tiene protección ni disparo")
        self.pending = None
        rd = self.reading
        if rd.closed:
            rd.operations += 1
        rd.closed, rd.tripped = False, True
        self.trip_cause = cause
        self._sync()

    def reset(self) -> None:
        if self.reading.tripped:
            self.reading.tripped = False
            self.trip_cause = ""
            self._sync()

    def step(self, now_s: float, current_a: float, downstream_live: bool) -> None:
        if self.pending is not None and now_s >= self.pending[1]:
            close, self.pending = self.pending[0], None
            self._move(close)
        rd = self.reading
        rd.spring_charged = now_s >= self._spring_ready_at
        rd.current_a = current_a if rd.closed else 0.0
        rd.downstream_live = downstream_live
        rd.v_52a = self._contact(rd.closed)
        rd.v_52b = self._contact(not rd.closed)
        rd.v_trip = self._contact(rd.tripped)
        self._protect(now_s)

    def _protect(self, now_s: float) -> None:
        """Definite-time overcurrent (51P-1) of the relay, when one is attached."""
        rd = self.reading
        if self.pickup_a is None or not rd.closed or rd.current_a <= self.pickup_a:
            self._over_since = None
            return
        if self._over_since is None:
            self._over_since = now_s
        elif now_s - self._over_since >= self.trip_delay_s:
            self._over_since = None
            self.trip("overcurrent")

    def _sync(self) -> None:
        """Mirror the position into the persisted config."""
        rd = self.reading
        self.cfg.closed, self.cfg.tripped, self.cfg.operations = rd.closed, rd.tripped, rd.operations
        self.changed = True

    def _contact(self, made: bool) -> float:
        """24 VDC auxiliary contact as seen by a digital input card (with ripple)."""
        if made:
            return AUX_SUPPLY_V + self._rng.gauss(0, 0.12)
        return max(0.0, self._rng.gauss(0.05, 0.03))
