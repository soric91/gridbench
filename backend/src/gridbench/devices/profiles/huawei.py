"""Huawei SUN2000 — "Solar Inverter Modbus Interface Definitions" (holding FC3, big-endian).

Addresses as used by public integrations (wlcrs/huawei_solar, TapHome). Gain = divisor.
Writable registers checked against "Solar Inverter Modbus Interface Definitions" Issue 05 (2023-02-16).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ...domain.inverter import Fault, InverterRuntime, InvState
from ..catalog import InverterSpec
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected, epoch_local, serial_for

MAX_PV = 24

STATUS = {
    InvState.STANDBY_NO_IRRADIANCE: 0xA000,
    InvState.GRID_CHECK: 0x0003,
    InvState.STARTING: 0x0100,
    InvState.RUNNING: 0x0200,
    InvState.LIMITED: 0x0201,
    InvState.DERATING_TEMP: 0x0202,
    InvState.FAULT: 0x0300,
    InvState.SHUTDOWN_CMD: 0x0301,
}

# Alarm 1 (32008) bits and their Huawei alarm IDs.
ALARM1_BITS = {
    Fault.DC_OVERVOLTAGE: (0, 2001),     # High String Input Voltage
    Fault.GRID_LOSS: (7, 2032),          # Grid Loss
    Fault.GRID_UNDERVOLTAGE: (8, 2033),  # Grid Undervoltage
    Fault.GRID_OVERVOLTAGE: (9, 2034),   # Grid Overvoltage
    Fault.WIRING: (10, 2035),            # Grid Volt. Imbalance (abnormal wiring)
    Fault.GRID_OVERFREQ: (11, 2036),     # Grid Overfrequency
    Fault.GRID_UNDERFREQ: (12, 2037),    # Grid Underfrequency
}
ALARM2_BITS = {Fault.LOW_INSULATION: (1, 2062)}  # Low Insulation Resistance


def _p(name, addr, dtype, gain=1.0, unit="", access="r", desc="", length=0, verify=False):
    return Point(name, "hr", addr, dtype, gain, unit, access, desc, length, False, verify)


def build_map(spec: InverterSpec) -> RegisterMap:
    pts = [
        _p("model_name", 30000, "str", desc="Model", length=15),
        _p("sn", 30015, "str", desc="Serial number", length=10),
        _p("pn", 30025, "str", desc="Part number", length=10),
        _p("model_id", 30070, "u16", desc="Model ID"),
        _p("pv_strings", 30071, "u16", desc="Number of PV strings"),
        _p("mppt_count", 30072, "u16", desc="Number of MPP trackers"),
        _p("rated_power", 30073, "u32", 1000, "kW", desc="Rated power (Pn)"),
        _p("pmax", 30075, "u32", 1000, "kW", desc="Maximum active power (Pmax)"),
        _p("smax", 30077, "u32", 1000, "kVA", desc="Maximum apparent power (Smax)"),
        _p("qmax_out", 30079, "i32", 1000, "kvar", desc="Max reactive power fed to grid"),
        _p("state1", 32000, "u16", desc="State 1 (bitfield)"),
        _p("state2", 32002, "u16", desc="State 2 (bitfield)"),
        _p("state3", 32003, "u32", desc="State 3 (bitfield)"),
        _p("alarm1", 32008, "u16", desc="Alarm 1 (bitfield)"),
        _p("alarm2", 32009, "u16", desc="Alarm 2 (bitfield)"),
        _p("alarm3", 32010, "u16", desc="Alarm 3 (bitfield)"),
    ]
    for k in range(MAX_PV):
        pts.append(_p(f"pv{k + 1}_v", 32016 + 2 * k, "i16", 10, "V", desc=f"PV{k + 1} voltage"))
        pts.append(_p(f"pv{k + 1}_i", 32017 + 2 * k, "i16", 100, "A", desc=f"PV{k + 1} current"))
    pts += [
        _p("input_power", 32064, "i32", 1000, "kW", desc="Input (DC) power"),
        _p("v_ab", 32066, "u16", 10, "V", desc="Line voltage A-B"),
        _p("v_bc", 32067, "u16", 10, "V", desc="Line voltage B-C"),
        _p("v_ca", 32068, "u16", 10, "V", desc="Line voltage C-A"),
        _p("v_a", 32069, "u16", 10, "V", desc="Phase A voltage"),
        _p("v_b", 32070, "u16", 10, "V", desc="Phase B voltage"),
        _p("v_c", 32071, "u16", 10, "V", desc="Phase C voltage"),
        _p("i_a", 32072, "i32", 1000, "A", desc="Phase A current"),
        _p("i_b", 32074, "i32", 1000, "A", desc="Phase B current"),
        _p("i_c", 32076, "i32", 1000, "A", desc="Phase C current"),
        _p("peak_power_day", 32078, "i32", 1000, "kW", desc="Peak active power of current day"),
        _p("active_power", 32080, "i32", 1000, "kW", desc="Active power"),
        _p("reactive_power", 32082, "i32", 1000, "kvar", desc="Reactive power"),
        _p("power_factor", 32084, "i16", 1000, desc="Power factor"),
        _p("grid_frequency", 32085, "u16", 100, "Hz", desc="Grid frequency"),
        _p("efficiency", 32086, "u16", 100, "%", desc="Efficiency"),
        _p("internal_temp", 32087, "i16", 10, "°C", desc="Internal temperature"),
        _p("insulation", 32088, "u16", 1000, "MΩ", desc="Insulation resistance"),
        _p("device_status", 32089, "u16", desc="Device status (0x0200 on-grid, 0xA000 no irradiation…)"),
        _p("fault_code", 32090, "u16", desc="Fault code"),
        _p("startup_time", 32091, "u32", unit="epoch", desc="Startup time"),
        _p("shutdown_time", 32093, "u32", unit="epoch", desc="Shutdown time"),
        _p("total_yield", 32106, "u32", 100, "kWh", desc="Accumulated energy yield"),
        _p("daily_yield", 32114, "u32", 100, "kWh", desc="Daily energy yield"),
        # ---- Writable registers, "Solar Inverter Modbus Interface Definitions" Issue 05
        # (2023-02-16) §3, rows 89–113. Q-U / cosφ-P / PF-U curves (40133/40154/40175, MLD)
        # are not simulated.
        _p("system_time", 40000, "u32", unit="epoch", access="rw", desc="System time"),
        _p("qu_mode", 40037, "u16", access="rw",
           desc="[Grid sched.] Q-U curve mode: 0 non-hysteresis, 1 hysteresis (stored)"),
        _p("qu_trigger_pct", 40038, "u16", unit="%", access="rw",
           desc="[Grid sched.] Q-U dispatch trigger power 0–100 % (stored)"),
        _p("fixed_kw_derating", 40120, "u16", 10, "kW", access="rw",
           desc="[Grid sched.] Fixed active power derated, 0–Pmax kW"),
        _p("pf_setting", 40122, "i16", 1000, access="rw",
           desc="[Grid sched.] Reactive power compensation (PF): (–1,–0.8]∪[0.8,1]"),
        _p("q_s_setting", 40123, "i16", 1000, access="rw",
           desc="[Grid sched.] Reactive power compensation Q/S, –1…1 (fixed Q = value × Smax)"),
        # Issue 05 lists 40125 as U16; kept I16 (same bytes for 0–1000) because the SCADA
        # template bench/templates/huawei_sun2000_100ktl_ush0.json and qa/ check type == I16.
        _p("power_derating_pct", 40125, "i16", 10, "%", access="rw",
           desc="[Grid sched.] Active power derating, 0–100 % of Pmax (0.1 %)"),
        _p("power_derating_fixed", 40126, "u32", 1, "W", access="rw",
           desc="[Grid sched.] Fixed active power derated, 0–Pmax W"),
        _p("night_q_kvar", 40129, "i32", 1000, "kvar", access="rw",
           desc="[Grid sched.] Reactive power compensation at night, –Qmax…Qmax"),
        _p("q_adjust_time", 40196, "u16", unit="s", access="rw",
           desc="[Grid sched.] Reactive power adjustment time 1–120 s (stored)"),
        _p("qu_exit_pct", 40198, "u16", unit="%", access="rw",
           desc="[Grid sched.] Q-U power percentage to exit scheduling (stored)"),
        _p("startup_cmd", 40200, "u16", access="rw", desc="Startup (write-only)"),
        _p("shutdown_cmd", 40201, "u16", access="rw", desc="Shutdown (write-only)"),
        _p("grid_code", 42000, "u16", access="rw", desc="Grid code (stored)"),
        _p("q_gradient", 42015, "u32", 1000, "%/s", access="rw",
           desc="[Grid sched.] Reactive power change gradient 0.1–1000 %/s"),
        _p("p_gradient", 42017, "u32", 1000, "%/s", access="rw",
           desc="[Grid sched.] Active power change gradient 0.1–1000 %/s"),
        _p("schedule_valid_s", 42019, "u32", unit="s", access="rw",
           desc="[Grid sched.] Schedule instruction valid duration 0–86400 s (0 = permanent)"),
        _p("failsafe_kw", 42405, "i32", 1000, "kW", access="rw",
           desc="Failsafe active power limit (stored)"),
        _p("time_zone", 43006, "i16", unit="min", access="rw", desc="Time zone –720…840 min"),
        _p("fast_scheduling", 45086, "u16", access="rw",
           desc="Fast power scheduling 0 disable / 1 enable (stored)"),
    ]
    return RegisterMap(pts, fill=[("hr", 30000, 30080), ("hr", 32000, 32115)])


class HuaweiProfile(DeviceProfile):
    key = "huawei"
    label = "Huawei SUN2000 Modbus Interface Definitions"

    def __init__(self, spec: InverterSpec, device_id: str) -> None:
        super().__init__(build_map(spec))
        self.spec = spec
        self.sn = serial_for("HV", device_id, 20)

    def values(self, rt: InverterRuntime, now: datetime) -> dict:
        rd, spec, cmd = rt.reading, self.spec, rt.cmd
        v = {
            "model_name": spec.model, "sn": self.sn, "pn": "01074" + self.sn[-5:],
            "model_id": 400 + int(spec.rated_kw) % 100,
            "pv_strings": spec.mppt_count * spec.strings_per_mppt, "mppt_count": spec.mppt_count,
            "rated_power": spec.rated_kw, "pmax": spec.max_kw, "smax": spec.max_kva,
            "qmax_out": spec.max_kva * 0.6,
            "state1": _state1(rd.state), "state2": 0b111 if rd.ac_power_w > 0 else 0b001,
            "state3": 0, "alarm1": _bits(rd.faults, ALARM1_BITS),
            "alarm2": _bits(rd.faults, ALARM2_BITS), "alarm3": 0,
            "input_power": rd.dc_power_w / 1000, "peak_power_day": rd.peak_today_w / 1000,
            "active_power": rd.ac_power_w / 1000, "reactive_power": rd.reactive_var / 1000,
            "power_factor": rd.power_factor, "grid_frequency": rd.frequency_hz,
            "efficiency": rd.efficiency * 100, "internal_temp": rd.temperature_c,
            "insulation": rd.insulation_mohm, "device_status": STATUS[rd.state],
            "fault_code": _fault_code(rd.faults),
            "startup_time": epoch_local(rd.startup_time) if rd.startup_time else 0,
            "shutdown_time": epoch_local(rd.shutdown_time) if rd.shutdown_time else 0,
            "total_yield": rd.total_kwh, "daily_yield": rd.daily_kwh,
            "system_time": epoch_local(now), "pf_setting": cmd.pf_setpoint,
            "q_s_setting": (cmd.q_pct or 0.0) / 100,
            "power_derating_pct": cmd.limit_pct,
            "fixed_kw_derating": cmd.limit_kw if cmd.limit_kw is not None else spec.max_kw,
            "power_derating_fixed": (cmd.limit_kw * 1000) if cmd.limit_kw is not None else spec.max_kw * 1000,
            "night_q_kvar": spec.max_kva * (cmd.night_q_pct or 0.0) / 100,
            "q_gradient": cmd.q_ramp_pct_s or 1000.0, "p_gradient": cmd.p_ramp_pct_s or 1000.0,
            "startup_cmd": 0, "shutdown_cmd": 0,
            "qu_mode": 0, "qu_trigger_pct": 0, "q_adjust_time": 10, "qu_exit_pct": 0,
            "grid_code": 0, "schedule_valid_s": 0, "failsafe_kw": spec.max_kw, "time_zone": 0,
            "fast_scheduling": 0,
        }
        v.update(_pv_values(rt, spec))
        v.update(_ac_values(rd, spec))
        v.update(self.stored)
        return v

    def on_write(self, point: Point, value: float, rt: InverterRuntime, now: datetime) -> None:
        cmd, name, pmax, smax = rt.cmd, point.name, self.spec.max_kw, self.spec.max_kva
        if name == "power_derating_pct":
            if not 0 <= value <= 100:
                raise WriteRejected("0..100 %")
            cmd.limit_pct = value
        elif name in ("power_derating_fixed", "fixed_kw_derating"):
            kw = value / 1000 if name == "power_derating_fixed" else value
            if not 0 <= kw <= pmax:
                raise WriteRejected(f"0..{pmax} kW")
            cmd.limit_kw = None if kw >= pmax else kw
        elif name == "pf_setting":
            if not (0.8 <= abs(value) <= 1.0):
                raise WriteRejected("(–1,–0.8]∪[0.8,1]")
            cmd.pf_setpoint, cmd.q_pct = value, None   # PF mode replaces a fixed Q/S
        elif name == "q_s_setting":
            if not -1 <= value <= 1:
                raise WriteRejected("–1..1")
            cmd.q_pct = value * 100
        elif name == "night_q_kvar":
            qmax = smax * 0.6
            if not -qmax <= value <= qmax:
                raise WriteRejected(f"±{qmax:.0f} kvar")
            cmd.night_q_pct = value / smax * 100 if value else None
        elif name in ("q_gradient", "p_gradient"):
            if not 0.1 <= value <= 1000:
                raise WriteRejected("0.1..1000 %/s")
            setattr(cmd, "q_ramp_pct_s" if name == "q_gradient" else "p_ramp_pct_s", value)
        elif name == "startup_cmd":
            cmd.on = True
        elif name == "shutdown_cmd":
            cmd.on = False
        elif name in STORED_RANGES:
            self.remember(point, value, *STORED_RANGES[name])
        self._apply_validity(name, rt, now)

    def _apply_validity(self, name: str, rt: InverterRuntime, now: datetime) -> None:
        """42019: a scheduling command lasts this long, then the inverter reverts to default."""
        secs = self.stored.get("schedule_valid_s", 0)
        if not secs or name not in SCHEDULING:
            return
        until = now + timedelta(seconds=secs)
        if name in ("power_derating_pct", "power_derating_fixed", "fixed_kw_derating"):
            rt.cmd.limit_revert_at = until
        else:
            rt.cmd.q_revert_at = until


SCHEDULING = {"power_derating_pct", "power_derating_fixed", "fixed_kw_derating", "pf_setting",
              "q_s_setting"}
# name → (min, max) for settings kept as-is (no simulated physics)
STORED_RANGES = {
    "qu_mode": (0, 1), "qu_trigger_pct": (0, 100), "q_adjust_time": (1, 120),
    "qu_exit_pct": (0, 100), "grid_code": (0, 65535), "schedule_valid_s": (0, 86400),
    "failsafe_kw": (0, None), "time_zone": (-720, 840), "fast_scheduling": (0, 1),
    "system_time": (946684800, 3155759999),
}


def _state1(state: InvState) -> int:
    if state in (InvState.RUNNING, InvState.STARTING):
        return 0b110
    if state in (InvState.LIMITED, InvState.DERATING_TEMP):
        return 0b1010 if state == InvState.LIMITED else 0b10010
    if state == InvState.FAULT:
        return 1 << 6
    if state == InvState.SHUTDOWN_CMD:
        return (1 << 5) | (1 << 8)
    return 0b1


def _bits(faults: set[Fault], table: dict) -> int:
    word = 0
    for f in faults:
        if f in table:
            word |= 1 << table[f][0]
    return word


def _fault_code(faults: set[Fault]) -> int:
    for f in (Fault.GRID_LOSS, Fault.GRID_OVERVOLTAGE, Fault.GRID_UNDERVOLTAGE,
              Fault.GRID_OVERFREQ, Fault.GRID_UNDERFREQ, Fault.DC_OVERVOLTAGE, Fault.WIRING):
        if f in faults:
            return ALARM1_BITS[f][1]
    return 2062 if Fault.LOW_INSULATION in faults else 0


def _pv_values(rt: InverterRuntime, spec: InverterSpec) -> dict:
    out: dict = {}
    idx = 0
    for m_idx, m in enumerate(rt.reading.mppt):
        strings = max(1, rt.cfg.mppts[m_idx].strings)
        for _ in range(spec.strings_per_mppt):
            if idx >= MAX_PV:
                break
            used = idx - m_idx * spec.strings_per_mppt < rt.cfg.mppts[m_idx].strings
            out[f"pv{idx + 1}_v"] = m.voltage if used else 0.0
            out[f"pv{idx + 1}_i"] = m.current / strings if used else 0.0
            idx += 1
    for k in range(idx, MAX_PV):
        out[f"pv{k + 1}_v"] = 0.0
        out[f"pv{k + 1}_i"] = 0.0
    return out


def _ac_values(rd, spec: InverterSpec) -> dict:
    if spec.ac_phases == 3 and len(rd.v_ac) == 3:
        return {"v_ab": rd.v_ac[0], "v_bc": rd.v_ac[1], "v_ca": rd.v_ac[2],
                "v_a": rd.v_ln[0], "v_b": rd.v_ln[1], "v_c": rd.v_ln[2],
                "i_a": rd.i_ac[0], "i_b": rd.i_ac[1], "i_c": rd.i_ac[2]}
    v = rd.v_ac[0] if rd.v_ac else 0.0
    i = rd.i_ac[0] if rd.i_ac else 0.0
    return {"v_ab": v, "v_bc": 0, "v_ca": 0, "v_a": v, "v_b": 0, "v_c": 0,
            "i_a": i, "i_b": 0, "i_c": 0}
