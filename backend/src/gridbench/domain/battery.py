"""Utility-scale LFP battery energy storage system (BESS), AC-coupled through its PCS.

Sign convention (everywhere in the simulator): P > 0 = DISCHARGE (the BESS feeds the busbar,
like a generator); P < 0 = CHARGE (the BESS is a load). The bus meter therefore sees charging
as consumption (import) and discharging as generation. Vendor register maps may invert the
sign (Huawei: + charging); that is done inside each profile.

Model
- One-way efficiency = sqrt(round-trip efficiency): the AC side moves P, the cells move
  P·η when charging and P/η when discharging. SOC integrates the cell energy over the
  usable capacity (nameplate × SOH).
- BMS: SOC window [soc_min, soc_max] (the integration is clipped so SOC lands exactly on
  the limit), power taper in the last TAPER_PCT of SOC, hot derating, trip above 50 °C.
- PCS: follows the grid (needs a live bus and its feeder closed), ramp-rate limited.
- Control: "manual" follows the setpoint, "auto" does PV self-consumption / peak shaving.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from ..devices.catalog import BessSpec
from .transport import TransportConfig

TAPER_PCT = 5.0                # SOC span where the BMS tapers the power toward the limit
TAPER_MIN = 0.2                # taper floor (fraction of rated power)
GRID_RECONNECT_S = 30.0        # PCS waits this long after the grid returns
OVERTEMP_TRIP_C = 50.0
OVERTEMP_CLEAR_C = 45.0
DERATE_START_C = 40.0
THERMAL_TAU_S = 900.0
P_ZERO_FRACTION = 0.001        # |P| below this fraction of rated = idle
LIMIT_TOL_PCT = 0.05           # SOC alarms within this distance of a limit

# LFP open-circuit voltage per cell (V) against SOC (%): flat plateau, steep ends.
_OCV = [(0, 2.90), (5, 3.15), (10, 3.22), (20, 3.26), (50, 3.30), (80, 3.33),
        (90, 3.38), (95, 3.45), (100, 3.60)]


class BessState(StrEnum):
    OFF = "off"
    STANDBY = "standby"
    CHARGING = "charging"
    DISCHARGING = "discharging"
    FAULT = "fault"
    MAINTENANCE = "maintenance"


class BessMode(StrEnum):
    MANUAL = "manual"
    AUTO = "auto"


class BessFault(StrEnum):
    SOC_HIGH = "soc_high"            # BMS over-SOC
    SOC_LOW = "soc_low"              # BMS under-SOC
    OVER_TEMP = "over_temp"
    LOW_INSULATION = "low_insulation"
    PCS_FAULT = "pcs_fault"
    GRID_FAULT = "grid_fault"        # PCS: no grid / voltage or frequency out of range


FAULT_LABELS = {
    BessFault.SOC_HIGH: "BMS: SOC máximo (sobrecarga)",
    BessFault.SOC_LOW: "BMS: SOC mínimo (sobredescarga)",
    BessFault.OVER_TEMP: "Sobretemperatura de celdas",
    BessFault.LOW_INSULATION: "Baja resistencia de aislamiento DC",
    BessFault.PCS_FAULT: "Falla del PCS",
    BessFault.GRID_FAULT: "Falla de red (ausencia o fuera de rango)",
}
STATE_LABELS = {
    BessState.OFF: "Apagado", BessState.STANDBY: "Standby", BessState.CHARGING: "Cargando",
    BessState.DISCHARGING: "Descargando", BessState.FAULT: "Falla",
    BessState.MAINTENANCE: "Mantenimiento",
}
# SOC alarms from the limits are informative; every injected fault and the real ones below trip.
TRIPPING = {BessFault.OVER_TEMP, BessFault.LOW_INSULATION, BessFault.PCS_FAULT,
            BessFault.GRID_FAULT}


class BessRejected(ValueError):
    """Command refused (out of range); profiles answer it as Modbus exception 03."""


class BatteryConfig(BaseModel):
    id: str
    in_service: bool = True   # False = out of service: kept in the plant, not simulated
    name: str
    spec_key: str
    bus_id: str
    transport: TransportConfig
    energy_kwh: float = Field(gt=0, le=100000)      # nameplate (new)
    power_kw: float = Field(gt=0, le=50000)         # rated charge = discharge power
    soc_pct: float = Field(default=50.0, ge=0, le=100)
    soh_pct: float = Field(default=98.0, ge=50, le=100)
    soc_min_pct: float = Field(default=5.0, ge=0, le=100)
    soc_max_pct: float = Field(default=95.0, ge=0, le=100)
    ramp_pct_per_s: float = Field(default=10.0, gt=0, le=100)   # of rated power per second
    mode: BessMode = BessMode.MANUAL
    setpoint_kw: float = 0.0                        # manual: + discharge / − charge
    on: bool = True
    maintenance: bool = False
    # auto mode (self-consumption / peak shaving)
    export_limit_kw: float = Field(default=0.0, ge=0)   # surplus above this is charged
    import_limit_kw: float = Field(default=0.0, ge=0)   # deficit above this is discharged
    peak_start_h: float = Field(default=18.0, ge=0, le=24)
    peak_end_h: float = Field(default=22.0, ge=0, le=24)
    reserve_soc_pct: float = Field(default=20.0, ge=0, le=100)  # kept for the peak window
    charged_kwh: float | None = Field(default=None, ge=0)       # lifetime AC energy in
    discharged_kwh: float | None = Field(default=None, ge=0)    # lifetime AC energy out

    @model_validator(mode="after")
    def _window(self) -> "BatteryConfig":
        if self.soc_min_pct >= self.soc_max_pct:
            raise ValueError("soc_min_pct debe ser menor que soc_max_pct")
        return self


@dataclass
class BusFlow:
    """What the auto controller sees on its busbar (batteries excluded)."""

    load_kw: float = 0.0
    pv_kw: float = 0.0
    share: float = 1.0       # fraction of the bus need this unit takes (parallel BESS)


@dataclass
class BatteryReading:
    state: BessState = BessState.STANDBY
    faults: set[BessFault] = field(default_factory=set)
    alarms: set[BessFault] = field(default_factory=set)
    p_kw: float = 0.0               # AC, + discharge
    p_dc_kw: float = 0.0            # cell terminals, + discharge
    target_kw: float = 0.0
    soc_pct: float = 50.0
    soh_pct: float = 98.0
    v_dc: float = 0.0
    i_dc: float = 0.0               # + discharge
    t_max_c: float = 25.0
    t_min_c: float = 25.0
    t_avg_c: float = 25.0
    max_charge_kw: float = 0.0
    max_discharge_kw: float = 0.0
    usable_kwh: float = 0.0         # energy still dischargeable down to soc_min (cells)
    charged_kwh: float = 0.0
    discharged_kwh: float = 0.0
    daily_charged_kwh: float = 0.0
    daily_discharged_kwh: float = 0.0
    reconnect_remaining_s: float = 0.0


def cell_voltage(soc_pct: float) -> float:
    """LFP open-circuit cell voltage by linear interpolation of the OCV table."""
    soc = max(0.0, min(100.0, soc_pct))
    for (x0, y0), (x1, y1) in zip(_OCV, _OCV[1:]):
        if soc <= x1:
            return y0 + (y1 - y0) * (soc - x0) / (x1 - x0)
    return _OCV[-1][1]


def in_window(hour: float, start: float, end: float) -> bool:
    """Daily window [start, end) that may wrap past midnight."""
    return start <= hour < end if start <= end else (hour >= start or hour < end)


def auto_target_kw(cfg: BatteryConfig, soc_pct: float, flow: BusFlow, hour: float) -> float:
    """Self-consumption / peak-shaving setpoint (+ discharge, − charge).

    - PV surplus that would be exported above `export_limit_kw` is charged.
    - A load deficit above `import_limit_kw` is discharged; outside the evening peak window
      only down to `reserve_soc_pct`, inside it down to the BMS minimum.
    """
    surplus = flow.pv_kw - flow.load_kw
    if surplus > cfg.export_limit_kw:
        return -(surplus - cfg.export_limit_kw) * flow.share
    need = (flow.load_kw - flow.pv_kw) - cfg.import_limit_kw
    if need > 0:
        peak = in_window(hour, cfg.peak_start_h, cfg.peak_end_h)
        floor = cfg.soc_min_pct if peak else max(cfg.soc_min_pct, cfg.reserve_soc_pct)
        if soc_pct > floor:
            return need * flow.share
    return 0.0


class BatteryRuntime:
    def __init__(self, cfg: BatteryConfig, spec: BessSpec, seed: int) -> None:
        self.cfg = cfg
        self.spec = spec
        self._rng = random.Random(seed)
        self.injected: set[BessFault] = set()
        self.changed = False                     # persisted state must be saved
        self._overtemp = False
        self._grid_ok_for = GRID_RECONNECT_S
        self._day = None
        self._eta = math.sqrt(spec.eta_roundtrip)
        v_nom = spec.cells_series * 3.2
        i_rated = cfg.power_kw * 1000 / v_nom / self._eta
        self._r_pack = 0.004 * v_nom / i_rated   # ~0.4 % voltage sag at rated current
        if cfg.discharged_kwh is None:
            cycles = self._rng.uniform(20, 250)
            cfg.discharged_kwh = cfg.energy_kwh * cycles
        if cfg.charged_kwh is None:
            cfg.charged_kwh = cfg.discharged_kwh / spec.eta_roundtrip * self._rng.uniform(1.0, 1.02)
        self.reading = BatteryReading(
            soc_pct=cfg.soc_pct, soh_pct=cfg.soh_pct, charged_kwh=cfg.charged_kwh,
            discharged_kwh=cfg.discharged_kwh,
            state=BessState.OFF if not cfg.on else BessState.STANDBY)
        self._limits(0.0)
        self._electrical()

    # ------------------------------------------------------------------ properties
    @property
    def injection_kw(self) -> float:
        return self.reading.p_kw

    @property
    def capacity_kwh(self) -> float:
        return self.cfg.energy_kwh * self.cfg.soh_pct / 100

    @property
    def cycles(self) -> float:
        return self.reading.discharged_kwh / self.cfg.energy_kwh

    # ------------------------------------------------------------------ commands
    def command_setpoint(self, kw: float) -> None:
        if not math.isfinite(kw) or abs(kw) > self.cfg.power_kw * 1.0001:
            raise BessRejected(f"consigna fuera de ±{self.cfg.power_kw:g} kW")
        self.cfg.setpoint_kw = kw
        self.cfg.mode = BessMode.MANUAL
        self.changed = True

    def command_mode(self, mode: BessMode) -> None:
        self.cfg.mode = mode
        self.changed = True

    def command_run(self, on: bool) -> None:
        self.cfg.on = on
        self.changed = True

    def command_maintenance(self, on: bool) -> None:
        self.cfg.maintenance = on
        self.changed = True

    def inject_fault(self, fault: BessFault) -> None:
        self.injected.add(fault)

    def clear_fault(self, fault: BessFault | None = None) -> None:
        if fault is None:
            self.injected.clear()
        else:
            self.injected.discard(fault)

    def sync_to_cfg(self) -> None:
        """Mirror the live state into the persisted config."""
        rd, cfg = self.reading, self.cfg
        cfg.soc_pct, cfg.charged_kwh, cfg.discharged_kwh = rd.soc_pct, rd.charged_kwh, rd.discharged_kwh

    # ------------------------------------------------------------------ tick
    def step(self, now: datetime, dt: float, grid_ok: bool, ambient_c: float,
             flow: BusFlow | None) -> None:
        rd, cfg = self.reading, self.cfg
        self._roll_day(now)
        self._grid_ok_for = self._grid_ok_for + dt if grid_ok else 0.0
        rd.reconnect_remaining_s = max(0.0, GRID_RECONNECT_S - self._grid_ok_for) if grid_ok else 0.0
        rd.faults = self._faults(grid_ok)
        self._limits(dt)
        rd.target_kw = self._target(now, flow)
        tripped = bool(rd.faults & TRIPPING) or bool(self.injected)
        if tripped or self._grid_ok_for < GRID_RECONNECT_S:
            rd.p_kw = 0.0                         # the PCS opens its contactor at once
        else:
            rd.p_kw = self._ramp(dt)
        rd.p_kw = self._energy_clip(rd.p_kw, dt)
        self._integrate(dt)
        self._electrical()
        self._thermal(dt, ambient_c)
        rd.alarms = rd.faults | self._limit_alarms()
        rd.state = self._state(tripped)
        rd.usable_kwh = max(0.0, rd.soc_pct - cfg.soc_min_pct) / 100 * self.capacity_kwh

    # ------------------------------------------------------------------ internals
    def _roll_day(self, now: datetime) -> None:
        if self._day != now.date():
            if self._day is not None:
                self.reading.daily_charged_kwh = self.reading.daily_discharged_kwh = 0.0
            self._day = now.date()

    def _faults(self, grid_ok: bool) -> set[BessFault]:
        faults = set(self.injected)
        if self._overtemp:
            faults.add(BessFault.OVER_TEMP)
        if not grid_ok:
            faults.add(BessFault.GRID_FAULT)
        return faults

    def _limit_alarms(self) -> set[BessFault]:
        rd, cfg = self.reading, self.cfg
        alarms = set()
        if rd.soc_pct >= cfg.soc_max_pct - LIMIT_TOL_PCT:
            alarms.add(BessFault.SOC_HIGH)
        if rd.soc_pct <= cfg.soc_min_pct + LIMIT_TOL_PCT:
            alarms.add(BessFault.SOC_LOW)
        return alarms

    @staticmethod
    def _taper(headroom_pct: float) -> float:
        if headroom_pct <= 0:
            return 0.0
        return max(TAPER_MIN, min(1.0, headroom_pct / TAPER_PCT))

    def _limits(self, dt: float) -> None:
        rd, cfg = self.reading, self.cfg
        hot = 1.0
        if rd.t_max_c > DERATE_START_C:
            hot = max(0.3, 1 - (rd.t_max_c - DERATE_START_C) / (OVERTEMP_TRIP_C - DERATE_START_C) * 0.7)
        rd.max_charge_kw = cfg.power_kw * hot * self._taper(cfg.soc_max_pct - rd.soc_pct)
        rd.max_discharge_kw = cfg.power_kw * hot * self._taper(rd.soc_pct - cfg.soc_min_pct)

    def _target(self, now: datetime, flow: BusFlow | None) -> float:
        cfg, rd = self.cfg, self.reading
        if not cfg.on or cfg.maintenance:
            return 0.0
        if cfg.mode == BessMode.AUTO:
            hour = now.hour + now.minute / 60
            raw = auto_target_kw(cfg, rd.soc_pct, flow, hour) if flow else 0.0
        else:
            raw = cfg.setpoint_kw
        return max(-rd.max_charge_kw, min(rd.max_discharge_kw, raw))

    def _ramp(self, dt: float) -> float:
        rd = self.reading
        if dt <= 0:
            return rd.p_kw
        step = self.cfg.power_kw * self.cfg.ramp_pct_per_s / 100 * dt
        return rd.p_kw + max(-step, min(step, rd.target_kw - rd.p_kw))

    def _energy_clip(self, p_kw: float, dt: float) -> float:
        """Never cross the SOC window within one step (lands exactly on the limit)."""
        if dt <= 0 or p_kw == 0:
            return p_kw
        rd, cfg, hours = self.reading, self.cfg, dt / 3600
        cap = self.capacity_kwh
        if p_kw < 0:
            room = max(0.0, cfg.soc_max_pct - rd.soc_pct) / 100 * cap
            return -min(-p_kw, room / (self._eta * hours))
        stored = max(0.0, rd.soc_pct - cfg.soc_min_pct) / 100 * cap
        return min(p_kw, stored * self._eta / hours)

    def _integrate(self, dt: float) -> None:
        rd = self.reading
        p = rd.p_kw
        rd.p_dc_kw = p / self._eta if p > 0 else p * self._eta
        if dt <= 0 or p == 0:
            return
        kwh_ac = abs(p) * dt / 3600
        d_soc = rd.p_dc_kw * dt / 3600 / self.capacity_kwh * 100   # + discharge lowers SOC
        rd.soc_pct = max(0.0, min(100.0, rd.soc_pct - d_soc))
        if p < 0:
            rd.charged_kwh += kwh_ac
            rd.daily_charged_kwh += kwh_ac
        else:
            rd.discharged_kwh += kwh_ac
            rd.daily_discharged_kwh += kwh_ac

    def _electrical(self) -> None:
        rd, spec = self.reading, self.spec
        v_oc = spec.cells_series * cell_voltage(rd.soc_pct)
        i = rd.p_dc_kw * 1000 / v_oc if v_oc > 0 else 0.0
        rd.i_dc = i
        rd.v_dc = (v_oc - i * self._r_pack) * (1 + self._rng.gauss(0, 0.0005))

    def _thermal(self, dt: float, ambient_c: float) -> None:
        rd = self.reading
        load = abs(rd.p_kw) / self.cfg.power_kw
        offset = 30.0 if BessFault.OVER_TEMP in self.injected else 0.0
        target = 25 + 0.15 * (ambient_c - 25) + 8 * load * load + offset   # liquid-cooled rack
        a = math.exp(-dt / THERMAL_TAU_S) if dt > 0 else 1.0
        rd.t_avg_c = target + (rd.t_avg_c - target) * a
        rd.t_max_c = rd.t_avg_c + 1.5 + 2.0 * load
        rd.t_min_c = rd.t_avg_c - 1.5 - 1.0 * load
        if rd.t_max_c >= OVERTEMP_TRIP_C:
            self._overtemp = True
        elif rd.t_max_c <= OVERTEMP_CLEAR_C:
            self._overtemp = False

    def _state(self, tripped: bool) -> BessState:
        rd, cfg = self.reading, self.cfg
        idle = abs(rd.p_kw) < cfg.power_kw * P_ZERO_FRACTION
        if tripped:
            return BessState.FAULT
        if not idle:
            return BessState.DISCHARGING if rd.p_kw > 0 else BessState.CHARGING
        if not cfg.on:
            return BessState.OFF
        if cfg.maintenance:
            return BessState.MAINTENANCE
        return BessState.STANDBY
