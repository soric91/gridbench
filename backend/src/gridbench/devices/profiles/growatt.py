"""Growatt — "Growatt Inverter Modbus RTU Protocol II" V1.39 (TL-X / TL3-X, base 0).

Input registers (FC4) for telemetry, holding registers for settings/control.
32-bit values high word first; power in 0.1 W, energy in 0.1 kWh.
"""

from __future__ import annotations

from datetime import datetime

from ...domain.inverter import Fault, InverterRuntime, InvState
from ..catalog import InverterSpec
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected, serial_for

FAULT_CODE = {
    Fault.GRID_LOSS: 25,          # No AC Connection
    Fault.LOW_INSULATION: 26,     # PV Isolation Low
    Fault.DC_OVERVOLTAGE: 29,     # PV Voltage High
    Fault.GRID_OVERVOLTAGE: 30,   # AC V Outrange
    Fault.GRID_UNDERVOLTAGE: 30,
    Fault.WIRING: 30,
    Fault.GRID_OVERFREQ: 31,      # AC F Outrange
    Fault.GRID_UNDERFREQ: 31,
}
MAX_PV = 4
_PV_BASE = [(3, 4, 5), (7, 8, 9), (11, 12, 13), (15, 16, 17)]


def _ir(addr, name, dtype, gain=1.0, unit="", desc="", verify=False):
    return Point(name, "ir", addr, dtype, gain, unit, "r", desc, 0, False, verify)


def _hr(addr, name, dtype="u16", gain=1.0, unit="", access="rw", desc="", length=0):
    return Point(name, "hr", addr, dtype, gain, unit, access, desc, length)


def build_map() -> RegisterMap:
    pts = [
        _ir(0, "status", "u16", desc="0 waiting, 1 normal, 3 fault"),
        _ir(1, "ppv", "u32", 10, "W", "Input power"),
    ]
    for k, (va, ia, pa) in enumerate(_PV_BASE[:MAX_PV]):
        pts += [_ir(va, f"pv{k + 1}_v", "u16", 10, "V", f"PV{k + 1} voltage"),
                _ir(ia, f"pv{k + 1}_i", "u16", 10, "A", f"PV{k + 1} current"),
                _ir(pa, f"pv{k + 1}_p", "u32", 10, "W", f"PV{k + 1} power")]
    pts += [
        _ir(35, "pac", "u32", 10, "W", "Output power"),
        _ir(37, "fac", "u16", 100, "Hz", "Grid frequency"),
        _ir(38, "vac1", "u16", 10, "V", "Three/single phase grid voltage 1"),
        _ir(39, "iac1", "u16", 10, "A", "Grid output current 1"),
        _ir(40, "pac1", "u32", 10, "VA", "Grid output power 1"),
        _ir(42, "vac2", "u16", 10, "V", "Grid voltage 2"),
        _ir(43, "iac2", "u16", 10, "A", "Grid output current 2"),
        _ir(44, "pac2", "u32", 10, "VA", "Grid output power 2"),
        _ir(46, "vac3", "u16", 10, "V", "Grid voltage 3"),
        _ir(47, "iac3", "u16", 10, "A", "Grid output current 3"),
        _ir(48, "pac3", "u32", 10, "VA", "Grid output power 3"),
        _ir(50, "vac_rs", "u16", 10, "V", "Line voltage R-S"),
        _ir(51, "vac_st", "u16", 10, "V", "Line voltage S-T"),
        _ir(52, "vac_tr", "u16", 10, "V", "Line voltage T-R"),
        _ir(53, "eac_today", "u32", 10, "kWh", "Today generate energy"),
        _ir(55, "eac_total", "u32", 10, "kWh", "Total generate energy"),
        _ir(57, "time_total", "u32", 2, "s", "Work time total (0.5 s)"),
        _ir(93, "temp1", "i16", 10, "°C", "Inverter temperature"),
        _ir(94, "temp2", "i16", 10, "°C", "IPM temperature"),
        _ir(98, "p_bus", "u16", 10, "V", "P bus voltage"),
        _ir(99, "n_bus", "u16", 10, "V", "N bus voltage"),
        _ir(104, "derating_mode", "u16", desc="0 none, 1 PV, 3 Vac, 4 Fac, 5 Tboost, 6 Tinv, 7 control"),
        _ir(105, "fault_code", "u16", desc="Fault main code (25 No AC connection…)"),
        _ir(110, "warning_code", "u16", desc="Warning main code"),
        _hr(0, "on_off", desc="Remote on (1) / off (0)"),
        _hr(1, "safety_bits", desc="Safety function enable bits (stored)"),
        _hr(2, "pf_cmd_memory", desc="Keep HR3/4/5/99 after restart 1/0 (stored)"),
        _hr(3, "active_p_rate", unit="%", desc="Max output active power 0–100 %"),
        _hr(4, "reactive_p_rate", unit="%", desc="Max output reactive power 0–100 % (PFModel 4/5)"),
        _hr(5, "power_factor", "u16", 10000, desc="Output PF ×10000, 0.8–1 (PFModel 1)"),
        _hr(9, "fw_version", "str", access="r", desc="Firmware version", length=3),
        _hr(15, "lcd_language", desc="LCD language (stored)"),
        _hr(16, "country_selected", desc="Country selected or not (stored)"),
        _hr(17, "vpv_start", gain=10, unit="V", desc="Input start voltage (stored)"),
        _hr(18, "time_start", unit="s", desc="Start time (stored)"),
        _hr(19, "restart_delay", unit="s", desc="Restart delay after fault (stored)"),
        _hr(20, "power_start_slope", desc="Power start slope (stored)"),
        _hr(21, "power_restart_slope", desc="Power restart slope (stored)"),
        _hr(22, "baud_select", desc="Communication baud rate select (stored)"),
        _hr(23, "serial_number", "str", access="r", desc="Serial number", length=5),
        _hr(28, "module", "u32", access="r", desc="Inverter module"),
        _hr(30, "com_address", desc="Communication address 1–247 (stored; next restart)"),
        _hr(45, "sys_year", desc="System time — year"), _hr(46, "sys_month", desc="month"),
        _hr(47, "sys_day", desc="day"), _hr(48, "sys_hour", desc="hour"),
        _hr(49, "sys_min", desc="minute"), _hr(50, "sys_sec", desc="second"),
        _hr(51, "sys_weekday", desc="weekday"),
        *[_hr(a, n, desc=f"{d} (stored, raw)") for a, n, d in PROTECTION],
        _hr(89, "pf_model", desc="PF function model 0 PF=1, 1 PF set, 4 under-exc. Q, 5 over-exc. Q "
                                 "(VERIFICAR encoding)"),
    ]
    return RegisterMap(pts, fill=[("ir", 0, 124), ("hr", 0, 89)])


# HR52–81: grid protection / reconnection limits and times (V1.39). Stored and read back;
# the simulated trip thresholds come from the datasheet, not from these.
_PROT_NAMES = [
    "Vac low", "Vac high", "Fac low", "Fac high", "Vac low 2", "Vac high 2", "Fac low 2",
    "Fac high 2", "Vac low 3", "Vac high 3", "Fac low 3", "Fac high 3", "Vac low connect",
    "Vac high connect", "Fac low connect", "Fac high connect", "Vac low1 time", "Vac high1 time",
    "Vac low2 time", "Vac high2 time", "Fac low1 time", "Fac high1 time", "Fac low2 time",
    "Fac high2 time", "Vac low3 time", "Vac high3 time", "Fac low3 time", "Fac high3 time",
    "U10min", "PV voltage high fault"]
PROTECTION = [(52 + k, "prot_" + n.lower().replace(" ", "_"), n) for k, n in enumerate(_PROT_NAMES)]
STORED = {"safety_bits", "pf_cmd_memory", "lcd_language", "country_selected", "vpv_start",
          "time_start", "restart_delay", "power_start_slope", "power_restart_slope", "baud_select",
          *(n for _, n, _ in PROTECTION)}


class GrowattProfile(DeviceProfile):
    key = "growatt"
    label = "Growatt Modbus RTU Protocol II V1.39"

    def __init__(self, spec: InverterSpec, device_id: str, unit_id: int) -> None:
        super().__init__(build_map())
        self.spec = spec
        self.sn = serial_for("BXJ", device_id, 10)
        self.unit_id = unit_id
        self._pf_model = 0      # PF = 1 until the SCADA selects a mode
        self._pf = 1.0
        self._q_rate = 0.0

    def values(self, rt: InverterRuntime, now: datetime) -> dict:
        rd, spec, cmd = rt.reading, self.spec, rt.cmd
        status = 3 if rd.state == InvState.FAULT else (1 if rd.ac_power_w > 0 else 0)
        three = spec.ac_phases == 3 and len(rd.v_ac) == 3
        v_ph = rd.v_ln if three else (rd.v_ac[:1] + [0, 0] if rd.v_ac else [0, 0, 0])
        i_ph = rd.i_ac if three else (rd.i_ac[:1] + [0, 0] if rd.i_ac else [0, 0, 0])
        s_ph = [v_ph[k] * i_ph[k] for k in range(3)]
        bus_v = max((m.voc for m in rd.mppt), default=0.0) * 0.55 if rd.ac_power_w > 0 else 0.0
        v = {
            "status": status, "ppv": rd.dc_power_w, "pac": rd.ac_power_w, "fac": rd.frequency_hz,
            "vac1": v_ph[0], "iac1": i_ph[0], "pac1": s_ph[0],
            "vac2": v_ph[1], "iac2": i_ph[1], "pac2": s_ph[1],
            "vac3": v_ph[2], "iac3": i_ph[2], "pac3": s_ph[2],
            "vac_rs": rd.v_ac[0] if three else 0, "vac_st": rd.v_ac[1] if three else 0,
            "vac_tr": rd.v_ac[2] if three else 0,
            "eac_today": rd.daily_kwh, "eac_total": rd.total_kwh,
            "time_total": rd.running_hours * 3600, "temp1": rd.temperature_c,
            "temp2": rd.temperature_c + 4, "p_bus": bus_v, "n_bus": bus_v,
            "derating_mode": 7 if rd.state == InvState.LIMITED else (6 if rd.state == InvState.DERATING_TEMP else 0),
            "fault_code": next((FAULT_CODE[f] for f in FAULT_CODE if f in rd.faults), 0),
            "warning_code": 0,
            "on_off": 1 if cmd.on else 0, "active_p_rate": cmd.limit_pct,
            "reactive_p_rate": self._q_rate, "power_factor": self._pf,
            "fw_version": "TJ1", "serial_number": self.sn, "module": 0x00010001,
            "com_address": self.unit_id, "pf_model": self._pf_model,
            "sys_year": now.year, "sys_month": now.month, "sys_day": now.day,
            "sys_hour": now.hour, "sys_min": now.minute, "sys_sec": now.second,
            "sys_weekday": now.isoweekday() % 7,
        }
        v.update(self.stored)
        for k in range(MAX_PV):
            m = rd.mppt[k] if k < len(rd.mppt) else None
            v[f"pv{k + 1}_v"] = m.voltage if m else 0.0
            v[f"pv{k + 1}_i"] = m.current if m else 0.0
            v[f"pv{k + 1}_p"] = m.power if m else 0.0
        return v

    def on_write(self, point: Point, value: float, rt: InverterRuntime, now: datetime) -> None:
        cmd = rt.cmd
        if point.name == "on_off":
            if int(value) not in (0, 1):
                raise WriteRejected("0/1")
            cmd.on = int(value) == 1
        elif point.name == "active_p_rate":
            if not 0 <= value <= 100:
                raise WriteRejected("0..100 %")
            cmd.limit_pct = value
        elif point.name == "reactive_p_rate":
            if not 0 <= value <= 100:
                raise WriteRejected("0..100 %")
            self._q_rate = value
        elif point.name == "power_factor":
            if not 0.8 <= value <= 1:
                raise WriteRejected("0.8..1")
            self._pf = value
        elif point.name == "pf_model":
            if int(value) not in range(8):
                raise WriteRejected("0..7")
            self._pf_model = int(value)
        elif point.name == "com_address":
            self.remember(point, value, 1, 247)
            return
        elif point.name in STORED:
            self.remember(point, value)
            return
        else:
            return
        self._apply_reactive(cmd)

    def _apply_reactive(self, cmd) -> None:
        """HR89 PFModel decides which setting drives the reactive output (V1.39)."""
        m = self._pf_model
        cmd.q_pct, cmd.pf_setpoint = None, 1.0
        if m == 1:
            cmd.pf_setpoint = self._pf
        elif m in (4, 5):   # under-excited absorbs Q, over-excited injects Q
            cmd.q_pct = self._q_rate * (1 if m == 5 else -1) * self.spec.max_kw / self.spec.max_kva
