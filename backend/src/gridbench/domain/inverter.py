"""Grid-tied PV inverter runtime: MPPT, grid protection, start-up, limits, counters."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from ..devices.catalog import InverterSpec
from .connection import Connection
from .grid import GridState
from .pv import PV_MODULES, MpptConfig, operating_point
from .transport import TransportConfig

START_RAMP_S = 60.0          # soft start: 0 → available power
P_START_FRACTION = 0.004     # below this DC power the inverter cannot feed the grid
TEMP_DERATE_START_C = 60.0
TEMP_DERATE_END_C = 75.0
F_TOLERANCE = {50.0: (47.5, 51.5), 60.0: (57.5, 61.5)}


class InvState(StrEnum):
    STANDBY_NO_IRRADIANCE = "standby_no_irradiance"
    GRID_CHECK = "grid_check"
    STARTING = "starting"
    RUNNING = "running"
    LIMITED = "limited"
    DERATING_TEMP = "derating_temp"
    FAULT = "fault"
    SHUTDOWN_CMD = "shutdown_cmd"


class Fault(StrEnum):
    GRID_LOSS = "grid_loss"
    GRID_OVERVOLTAGE = "grid_overvoltage"
    GRID_UNDERVOLTAGE = "grid_undervoltage"
    GRID_OVERFREQ = "grid_overfrequency"
    GRID_UNDERFREQ = "grid_underfrequency"
    WIRING = "wiring_mismatch"
    DC_OVERVOLTAGE = "dc_overvoltage"
    LOW_INSULATION = "low_insulation"


FAULT_LABELS = {
    Fault.GRID_LOSS: "Ausencia de red (barraje sin tensión)",
    Fault.GRID_OVERVOLTAGE: "Sobretensión de red",
    Fault.GRID_UNDERVOLTAGE: "Subtensión de red",
    Fault.GRID_OVERFREQ: "Sobrefrecuencia",
    Fault.GRID_UNDERFREQ: "Subfrecuencia",
    Fault.WIRING: "Conexión incompatible con el barraje",
    Fault.DC_OVERVOLTAGE: "Sobretensión DC de string (Voc > máx.)",
    Fault.LOW_INSULATION: "Baja resistencia de aislamiento",
}


class InverterConfig(BaseModel):
    id: str
    in_service: bool = True   # False = out of service: kept in the plant, not simulated
    name: str
    spec_key: str
    bus_id: str
    mppts: list[MpptConfig]
    transport: TransportConfig
    spatial_offset_s: float = Field(default=0.0, ge=0, le=600)
    reconnect_s: float | None = Field(default=None, ge=5, le=900)
    initial_total_kwh: float | None = Field(default=None, ge=0)
    serial_number: str | None = None


@dataclass
class MpptReading:
    voltage: float = 0.0
    current: float = 0.0
    power: float = 0.0
    voc: float = 0.0


@dataclass
class Commands:
    on: bool = True
    limit_pct: float = 100.0         # % of max_kw
    limit_kw: float | None = None    # fixed active power limit
    limit_revert_at: datetime | None = None
    pf_setpoint: float = 1.0         # signed: >0 over-excited (inject Q)
    q_pct: float | None = None       # reactive setpoint, % of max_kva
    night_q_pct: float | None = None  # reactive at night (SVG / "Q at night"), % of max_kva
    p_ramp_pct_s: float | None = None  # active power gradient, % of Pmax per second
    q_ramp_pct_s: float | None = None  # reactive power gradient, % of Smax per second
    q_revert_at: datetime | None = None  # PF / Q setpoints fall back to defaults at this time


@dataclass
class InverterReading:
    """Everything a register map may need, in SI/engineering units."""

    state: InvState = InvState.STANDBY_NO_IRRADIANCE
    faults: set[Fault] = field(default_factory=set)
    mppt: list[MpptReading] = field(default_factory=list)
    dc_power_w: float = 0.0
    ac_power_w: float = 0.0
    reactive_var: float = 0.0
    apparent_va: float = 0.0
    power_factor: float = 1.0
    v_ac: list[float] = field(default_factory=list)      # terminal voltages (LL or LN)
    v_ln: list[float] = field(default_factory=list)
    i_ac: list[float] = field(default_factory=list)
    frequency_hz: float = 0.0
    efficiency: float = 0.0
    temperature_c: float = 25.0
    insulation_mohm: float = 10.0
    daily_kwh: float = 0.0
    total_kwh: float = 0.0
    peak_today_w: float = 0.0
    running_hours: float = 0.0
    startup_time: datetime | None = None
    shutdown_time: datetime | None = None
    grid_check_remaining_s: float = 0.0
    limit_active_pct: float = 100.0


class InverterRuntime:
    def __init__(self, cfg: InverterConfig, spec: InverterSpec, seed: int) -> None:
        self.cfg = cfg
        self.spec = spec
        self.cmd = Commands()
        self._rng = random.Random(seed)
        r = self._rng
        years = r.uniform(0.3, 4.0)
        default_total = spec.rated_kw * r.uniform(1150, 1550) * years
        self.reading = InverterReading(
            total_kwh=cfg.initial_total_kwh if cfg.initial_total_kwh is not None else default_total,
            running_hours=years * 365 * r.uniform(10.5, 12.0),
            insulation_mohm=r.uniform(2.5, 18.0),
        )
        self._insulation_base = self.reading.insulation_mohm
        self._grid_ok_for = 0.0
        self._ramp = 0.0
        self._day = None
        self._ambient = 25.0
        self.reading.mppt = [MpptReading() for _ in cfg.mppts]
        self.injection_kw = 0.0
        self.injection_kvar = 0.0
        self._last_p = 0.0   # W, for the active power gradient
        self._last_q = 0.0   # var, for the reactive power gradient
        self._dt = 0.0
        self._now: datetime | None = None

    # ------------------------------------------------------------------ helpers
    @property
    def reconnect_s(self) -> float:
        return self.cfg.reconnect_s or self.spec.reconnect_s

    def efficiency(self, load_fraction: float) -> float:
        """Loss model: no-load + linear + resistive losses (p.u.), scaled to the datasheet
        peak efficiency → ~90 % at 2 % load, peak near 50 % load, slight drop at full load."""
        x = max(load_fraction, 0.002)
        c = (1 - self.spec.eta_max) / 0.012
        losses = c * (0.002 + 0.006 * x + 0.006 * x * x)
        return x / (x + losses)

    def _noise(self, value: float, rel: float = 0.002) -> float:
        return value * (1 + self._rng.gauss(0, rel))

    # ------------------------------------------------------------------ tick
    def isolate(self) -> None:
        """Out of service (switched off at its AC/DC isolators): no output, no measurements;
        energy counters and running hours are kept for when it returns."""
        rd = self.reading
        self.reading = InverterReading(
            state=InvState.SHUTDOWN_CMD, daily_kwh=rd.daily_kwh, total_kwh=rd.total_kwh,
            peak_today_w=rd.peak_today_w, running_hours=rd.running_hours,
            temperature_c=rd.temperature_c, insulation_mohm=rd.insulation_mohm,
            mppt=[type(m)() for m in rd.mppt] if rd.mppt else [])
        self.injection_kw = self.injection_kvar = 0.0
        self._last_p = self._last_q = 0.0

    def step(self, now: datetime, dt: float, poa: list[float], ambient_c: float,
             grid: GridState | None, conn: Connection | None) -> None:
        self._roll_day(now)
        self._ambient = ambient_c
        self._now, self._dt = now, dt
        rd = self.reading
        dc_points = self._dc_side(poa, ambient_c)
        dc_avail = sum(p.power for p in dc_points)
        rd.faults = self._check_faults(grid, conn, dc_points)
        terminal_v = conn.terminal_voltages(grid) if (conn and grid) else []
        self._update_state(now, dt, dc_avail, rd.faults)
        p_ac = self._ac_power(now, dt, dc_avail)
        self._apply_outputs(p_ac, dc_points, dc_avail, terminal_v, grid, conn)
        self._thermal(now, dt, p_ac)
        self._counters(now, dt, p_ac)

    def _roll_day(self, now: datetime) -> None:
        if self._day != now.date():
            if self._day is not None:
                self.reading.daily_kwh = 0.0
                self.reading.peak_today_w = 0.0
            self._day = now.date()

    def _dc_side(self, poa: list[float], ambient_c: float) -> list[MpptReading]:
        out: list[MpptReading] = []
        for idx, mcfg in enumerate(self.cfg.mppts):
            module = PV_MODULES[mcfg.module_key]
            op = operating_point(mcfg, module, poa[idx] if idx < len(poa) else 0.0, ambient_c)
            v = min(max(op.vmp, 0.0), self.spec.mppt_max_v)
            i = min(op.imp, self.spec.max_input_current_a)
            if 0 < op.vmp < self.spec.mppt_min_v:
                # Below the MPPT window the tracker pins the minimum voltage: power drops.
                i *= max(0.0, op.vmp / self.spec.mppt_min_v) ** 3
                v = self.spec.mppt_min_v if op.voc > self.spec.mppt_min_v else op.vmp
            power = v * i if op.voc >= self.spec.start_v * 0.8 else 0.0
            out.append(MpptReading(voltage=v, current=i, power=power, voc=op.voc))
        return out

    def _check_faults(self, grid: GridState | None, conn: Connection | None,
                      dc: list[MpptReading]) -> set[Fault]:
        faults: set[Fault] = set()
        if any(m.voc > self.spec.dc_max_v for m in dc):
            faults.add(Fault.DC_OVERVOLTAGE)
        if conn and conn.problem:
            faults.add(Fault.WIRING)
        if grid is None or not grid.energized:
            faults.add(Fault.GRID_LOSS)
            return faults
        volts = conn.terminal_voltages(grid) if conn else []
        nominal = conn.terminal_nominal_v if conn else self.spec.ac_nominal_v
        if conn and conn.mode == "direct":
            nominal = self.spec.ac_nominal_v
        if volts and nominal:
            hi = max(volts) / nominal
            lo = min(volts) / nominal
            if hi > self.spec.v_max_pu:
                faults.add(Fault.GRID_OVERVOLTAGE)
            if lo < self.spec.v_min_pu:
                faults.add(Fault.GRID_UNDERVOLTAGE)
        f_nominal = 50.0 if abs(grid.frequency_hz - 50) < abs(grid.frequency_hz - 60) else 60.0
        f_lo, f_hi = F_TOLERANCE[f_nominal]
        if grid.frequency_hz > f_hi:
            faults.add(Fault.GRID_OVERFREQ)
        elif grid.frequency_hz < f_lo:
            faults.add(Fault.GRID_UNDERFREQ)
        if self.reading.insulation_mohm < 0.1:
            faults.add(Fault.LOW_INSULATION)
        return faults

    def _update_state(self, now: datetime, dt: float, dc_avail: float, faults: set[Fault]) -> None:
        rd = self.reading
        was_feeding = rd.state in (InvState.RUNNING, InvState.LIMITED, InvState.STARTING,
                                   InvState.DERATING_TEMP)
        has_dc = dc_avail > self.spec.rated_kw * 1000 * P_START_FRACTION
        if not self.cmd.on:
            rd.state = InvState.SHUTDOWN_CMD
            self._grid_ok_for = 0.0
        elif faults:
            rd.state = InvState.FAULT
            self._grid_ok_for = 0.0
        elif not has_dc:
            rd.state = InvState.STANDBY_NO_IRRADIANCE
            self._grid_ok_for = 0.0
        else:
            self._grid_ok_for += dt
            if self._grid_ok_for < self.reconnect_s and not was_feeding:
                rd.state = InvState.GRID_CHECK
            elif not was_feeding:
                rd.state = InvState.STARTING
                self._ramp = 0.0
                rd.startup_time = now
        rd.grid_check_remaining_s = max(0.0, self.reconnect_s - self._grid_ok_for) \
            if rd.state == InvState.GRID_CHECK else 0.0
        is_feeding = rd.state in (InvState.RUNNING, InvState.LIMITED, InvState.STARTING,
                                  InvState.DERATING_TEMP)
        if was_feeding and not is_feeding:
            rd.shutdown_time = now
            self._ramp = 0.0

    def _active_limit_w(self, now: datetime) -> float:
        cmd = self.cmd
        if cmd.limit_revert_at and now >= cmd.limit_revert_at:
            cmd.limit_pct, cmd.limit_kw, cmd.limit_revert_at = 100.0, None, None
        limit = self.spec.max_kw * 1000 * max(0.0, min(100.0, cmd.limit_pct)) / 100
        if cmd.limit_kw is not None:
            limit = min(limit, cmd.limit_kw * 1000)
        return limit

    def _ac_power(self, now: datetime, dt: float, dc_avail: float) -> float:
        rd = self.reading
        if rd.state not in (InvState.STARTING, InvState.RUNNING, InvState.LIMITED,
                            InvState.DERATING_TEMP):
            rd.limit_active_pct = self.cmd.limit_pct
            self._last_p = 0.0
            return 0.0
        pmax = self.spec.max_kw * 1000
        avail_ac = dc_avail * self.efficiency(dc_avail / pmax)
        limit = self._active_limit_w(now)
        temp_factor = 1.0
        if rd.temperature_c > TEMP_DERATE_START_C:
            span = TEMP_DERATE_END_C - TEMP_DERATE_START_C
            temp_factor = max(0.0, 1 - (rd.temperature_c - TEMP_DERATE_START_C) / span)
        cap = min(pmax * temp_factor, limit)
        self._ramp = min(1.0, self._ramp + dt / START_RAMP_S)
        p = min(avail_ac, cap) * (self._ramp if self._ramp < 1 else 1.0)
        if self._ramp < 1.0:
            rd.state = InvState.STARTING
        elif avail_ac > limit + 1 and limit < pmax * temp_factor:
            rd.state = InvState.LIMITED
        elif temp_factor < 1 and avail_ac > pmax * temp_factor:
            rd.state = InvState.DERATING_TEMP
        else:
            rd.state = InvState.RUNNING
        rd.limit_active_pct = limit / pmax * 100
        return self._gradient(max(0.0, p), "_last_p", self.cmd.p_ramp_pct_s, pmax)

    def _gradient(self, target: float, attr: str, pct_s: float | None, base: float) -> float:
        """Rate-limit a setpoint change (Huawei 42015/42017-style %/s gradients). Start-up
        and trips are not affected: only a running output follows the gradient."""
        last = getattr(self, attr)
        if pct_s and self._dt > 0 and (last != 0 or target == 0):
            step = base * pct_s / 100 * self._dt
            target = max(last - step, min(last + step, target))
        setattr(self, attr, target)
        return target

    def _reactive(self, p: float) -> float:
        cmd = self.cmd
        if cmd.q_revert_at and self._now and self._now >= cmd.q_revert_at:
            cmd.pf_setpoint, cmd.q_pct, cmd.q_revert_at = 1.0, None, None
        smax = self.spec.max_kva * 1000
        if p <= 0:
            # Night SVG: only when connected and idle for lack of sun (grid present, no fault)
            night = cmd.night_q_pct is not None and cmd.on \
                and self.reading.state == InvState.STANDBY_NO_IRRADIANCE
            q = smax * cmd.night_q_pct / 100 if night else 0.0
        elif cmd.q_pct is not None:
            q = smax * cmd.q_pct / 100
        else:
            pf = max(0.8, min(1.0, abs(cmd.pf_setpoint))) or 1.0
            q = p * math.tan(math.acos(pf)) * (1 if cmd.pf_setpoint >= 0 else -1)
        q_lim = math.sqrt(max(0.0, smax ** 2 - p ** 2))
        q = max(-q_lim, min(q_lim, q))
        return self._gradient(q, "_last_q", cmd.q_ramp_pct_s, smax)

    def _apply_outputs(self, p_ac: float, dc_points: list[MpptReading], dc_avail: float,
                       terminal_v: list[float], grid: GridState | None,
                       conn: Connection | None) -> None:
        rd = self.reading
        q = self._reactive(p_ac)
        s = math.hypot(p_ac, q)
        eff = self.efficiency(p_ac / (self.spec.max_kw * 1000)) if p_ac > 0 else 0.0
        dc_used = p_ac / eff if eff > 0 else 0.0
        share = dc_used / dc_avail if dc_avail > 0 else 0.0
        rd.mppt = []
        for m in dc_points:
            if p_ac <= 0:
                rd.mppt.append(MpptReading(voltage=m.voc if m.voc > 1 else 0.0, current=0.0,
                                           power=0.0, voc=m.voc))
                continue
            # When curtailed the tracker moves toward Voc to shed power.
            v = m.voltage + (m.voc - m.voltage) * (1 - min(1.0, share)) * 0.7
            pw = m.power * min(1.0, share)
            rd.mppt.append(MpptReading(voltage=self._noise(v), current=pw / v if v > 0 else 0.0,
                                       power=pw, voc=m.voc))
        rd.dc_power_w = dc_used
        rd.ac_power_w = self._noise(p_ac, 0.001) if p_ac > 0 else 0.0
        rd.reactive_var = q
        rd.apparent_va = s
        rd.power_factor = (p_ac / s) * (1 if q >= 0 else -1) if s > 0 else 1.0
        rd.efficiency = eff
        rd.v_ac = [self._noise(v, 0.0015) for v in terminal_v]
        phases = self.spec.ac_phases
        if phases == 3 and rd.v_ac:
            rd.v_ln = [v / math.sqrt(3) for v in rd.v_ac]
            denom = sum(rd.v_ac) / len(rd.v_ac) * math.sqrt(3)
            base = s / denom if denom > 0 else 0.0
            rd.i_ac = [self._noise(base, 0.004) for _ in range(3)]
        else:
            rd.v_ln = list(rd.v_ac)
            rd.i_ac = [s / rd.v_ac[0] if rd.v_ac and rd.v_ac[0] > 0 else 0.0]
        rd.frequency_hz = self._noise(grid.frequency_hz, 0.00005) if grid and grid.energized else 0.0
        loss = conn.transformer_loss_kw(s / 1000) if (conn and grid and grid.energized) else 0.0
        self.injection_kw = p_ac / 1000 - (loss if p_ac > 0 else 0.0)
        self.injection_kvar = q / 1000

    def _thermal(self, now: datetime, dt: float, p_ac: float) -> None:
        rd = self.reading
        load = p_ac / (self.spec.max_kw * 1000)
        target = self._ambient + 6 + 30 * load
        a = math.exp(-dt / 600.0) if dt > 0 else 1.0
        rd.temperature_c = target + (rd.temperature_c - target) * a
        # Insulation: lower in the humid early morning, recovers as modules warm up.
        hour = now.hour + now.minute / 60
        humidity_dip = 0.55 + 0.45 * min(1.0, max(0.0, (hour - 5.0) / 4.0)) if hour < 9 else 1.0
        rd.insulation_mohm = max(0.05, self._insulation_base * humidity_dip
                                 * (1 + self._rng.gauss(0, 0.01)))

    def _counters(self, now: datetime, dt: float, p_ac: float) -> None:
        rd = self.reading
        if p_ac > 0 and dt > 0:
            kwh = p_ac / 1000 * dt / 3600
            rd.daily_kwh += kwh
            rd.total_kwh += kwh
            rd.running_hours += dt / 3600
        rd.peak_today_w = max(rd.peak_today_w, rd.ac_power_w)
