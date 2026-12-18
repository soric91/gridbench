"""Ginlong Solis — "RS485 MODBUS Communication Protocol" (grid-tied).

Input registers (FC4) in the 33xxx range, read at the literal address as public
integrations do (33079 = active power). 32-bit values high word first.
Control registers 43xxx and state codes → VERIFICAR per model/firmware.
"""

from __future__ import annotations

from datetime import datetime

from ...domain.inverter import Fault, InverterRuntime, InvState
from ..catalog import InverterSpec
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected, serial_for

STATUS = {
    InvState.STANDBY_NO_IRRADIANCE: 0x0000, InvState.GRID_CHECK: 0x0001,
    InvState.STARTING: 0x0002, InvState.RUNNING: 0x0003, InvState.LIMITED: 0x0003,
    InvState.DERATING_TEMP: 0x0003, InvState.SHUTDOWN_CMD: 0x1004,
}
FAULT_STATUS = {
    Fault.GRID_OVERVOLTAGE: 0x1010, Fault.GRID_UNDERVOLTAGE: 0x1011,
    Fault.GRID_OVERFREQ: 0x1012, Fault.GRID_UNDERFREQ: 0x1013, Fault.GRID_LOSS: 0x1015,
    Fault.WIRING: 0x1016, Fault.DC_OVERVOLTAGE: 0x1020, Fault.LOW_INSULATION: 0x1033,
}
MAX_DC = 4


def _ir(addr, name, dtype, gain=1.0, unit="", desc="", length=0, verify=False):
    return Point(name, "ir", addr, dtype, gain, unit, "r", desc, length, False, verify)


def _hr(addr, name, gain=1.0, unit="", desc="", dtype="u16"):
    return Point(name, "hr", addr, dtype, gain, unit, "rw", desc, 0, False, True)


def build_map() -> RegisterMap:
    pts = [
        _ir(33000, "product_model", "u16", desc="Product model"),
        _ir(33001, "dsp_version", "u16", desc="DSP software version"),
        _ir(33002, "hmi_version", "u16", desc="HMI major version"),
        _ir(33004, "sn", "str", desc="Inverter SN (ASCII)", length=8, verify=True),
        _ir(33029, "total_energy", "u32", 1, "kWh", "Total energy"),
        _ir(33031, "energy_this_month", "u32", 1, "kWh", "Energy this month"),
        _ir(33033, "energy_last_month", "u32", 1, "kWh", "Energy last month"),
        _ir(33035, "energy_today", "u16", 10, "kWh", "Energy today"),
        _ir(33036, "energy_yesterday", "u16", 10, "kWh", "Energy yesterday"),
    ]
    for k in range(MAX_DC):
        pts.append(_ir(33049 + 2 * k, f"dc{k + 1}_v", "u16", 10, "V", f"DC voltage {k + 1}"))
        pts.append(_ir(33050 + 2 * k, f"dc{k + 1}_i", "u16", 10, "A", f"DC current {k + 1}"))
    pts += [
        _ir(33057, "dc_power", "u32", 1, "W", "Total DC output power"),
        _ir(33073, "v_a", "u16", 10, "V", "A phase / AB line voltage"),
        _ir(33074, "v_b", "u16", 10, "V", "B phase / BC line voltage"),
        _ir(33075, "v_c", "u16", 10, "V", "C phase / CA line voltage"),
        _ir(33076, "i_a", "u16", 10, "A", "A phase current"),
        _ir(33077, "i_b", "u16", 10, "A", "B phase current"),
        _ir(33078, "i_c", "u16", 10, "A", "C phase current"),
        _ir(33079, "active_power", "i32", 1, "W", "Active power"),
        _ir(33081, "reactive_power", "i32", 1, "var", "Reactive power"),
        _ir(33083, "apparent_power", "i32", 1, "VA", "Apparent power"),
        _ir(33093, "inverter_temp", "i16", 10, "°C", "Inverter temperature"),
        _ir(33094, "grid_frequency", "u16", 100, "Hz", "Grid frequency"),
        _ir(33095, "status", "u16", desc="Current state of inverter", verify=True),
        _ir(33121, "working_status", "u16", desc="Working status (bitfield)", verify=True),
        _hr(43007, "power_on_off", desc="0xBE on / 0xDE off"),
        # 43050/43051/43054 named in the RS485_MODBUS protocol revision history (V002B000D017,
        # 2020-05): working mode set, mode-4 reactive power, mode-3 PF. Encoding and gains are
        # not public in the "without control" edition → VERIFICAR against Solis' full map.
        _hr(43050, "working_mode", desc="Working mode: 0 none (PF=1), 3 PF set, 4 reactive power "
                                        "(VERIFICAR)"),
        _hr(43051, "reactive_set", 100, "%", "Mode 4 reactive power, ±100 % of rated (0.01 %, VERIFICAR)", "i16"),
        _hr(43052, "power_limit", 100, "%", "Active power limit (0.01 %)"),
        _hr(43054, "pf_set", 100, desc="Mode 3 power factor ±0.80…1.00 (0.01, VERIFICAR)", dtype="i16"),
        _hr(43070, "power_limit_switch", desc="0xAA enable / 0x55 disable"),
    ]
    return RegisterMap(pts, fill=[("ir", 33000, 33121)])


class SolisProfile(DeviceProfile):
    key = "solis"
    label = "Solis RS485 MODBUS Communication Protocol"

    def __init__(self, spec: InverterSpec, device_id: str) -> None:
        super().__init__(build_map())
        self.spec = spec
        self.sn = serial_for("1031", device_id, 16)
        self._limit_on = False
        self._mode, self._q_set, self._pf_set = 0, 0.0, 1.0
        self._yesterday = 0.0
        self._day = None

    def values(self, rt: InverterRuntime, now: datetime) -> dict:
        rd, spec, cmd = rt.reading, self.spec, rt.cmd
        if self._day != now.date():
            self._yesterday = rd.daily_kwh if self._day else 0.0
            self._day = now.date()
        three = spec.ac_phases == 3 and len(rd.v_ac) == 3
        volts = rd.v_ln if three else (rd.v_ac[:1] + [0, 0] if rd.v_ac else [0, 0, 0])
        amps = rd.i_ac if three else (rd.i_ac[:1] + [0, 0] if rd.i_ac else [0, 0, 0])
        status = _status(rd.state, rd.faults)
        v = {
            "product_model": 0x0221 if three else 0x0201, "dsp_version": 0x0034,
            "hmi_version": 0x0021, "sn": self.sn,
            "total_energy": rd.total_kwh, "energy_this_month": rd.daily_kwh + now.day * 0.7 * spec.rated_kw * 4,
            "energy_last_month": spec.rated_kw * 4.2 * 30, "energy_today": rd.daily_kwh,
            "energy_yesterday": self._yesterday, "dc_power": rd.dc_power_w,
            "v_a": volts[0], "v_b": volts[1], "v_c": volts[2],
            "i_a": amps[0], "i_b": amps[1], "i_c": amps[2],
            "active_power": rd.ac_power_w, "reactive_power": rd.reactive_var,
            "apparent_power": rd.apparent_va, "inverter_temp": rd.temperature_c,
            "grid_frequency": rd.frequency_hz, "status": status,
            "working_status": 0x0001 if rd.ac_power_w > 0 else (0x0004 if rd.faults else 0x0002),
            "power_on_off": 0xBE if cmd.on else 0xDE,
            "power_limit": cmd.limit_pct, "power_limit_switch": 0xAA if self._limit_on else 0x55,
            "working_mode": self._mode, "reactive_set": self._q_set, "pf_set": self._pf_set,
        }
        for k in range(MAX_DC):
            m = rd.mppt[k] if k < len(rd.mppt) else None
            v[f"dc{k + 1}_v"] = m.voltage if m else 0.0
            v[f"dc{k + 1}_i"] = m.current if m else 0.0
        return v

    def on_write(self, point: Point, value: float, rt: InverterRuntime, now: datetime) -> None:
        cmd = rt.cmd
        if point.name == "power_on_off":
            if int(value) not in (0xBE, 0xDE):
                raise WriteRejected("0xBE/0xDE")
            cmd.on = int(value) == 0xBE
        elif point.name == "power_limit_switch":
            self._limit_on = int(value) == 0xAA
            if not self._limit_on:
                cmd.limit_pct = 100.0
        elif point.name == "power_limit":
            if not 0 <= value <= 110:
                raise WriteRejected("0..110 %")
            self._limit_on = True
            cmd.limit_pct = min(100.0, value)
        elif point.name in ("working_mode", "reactive_set", "pf_set"):
            self._reactive_write(point.name, value, cmd)

    def _reactive_write(self, name: str, value: float, cmd) -> None:
        if name == "working_mode":
            if int(value) not in (0, 3, 4):
                raise WriteRejected("0/3/4")
            self._mode = int(value)
        elif name == "reactive_set":
            if not -100 <= value <= 100:
                raise WriteRejected("±100 %")
            self._q_set = value
        elif not 0.8 <= abs(value) <= 1:
            raise WriteRejected("|PF| 0.8..1")
        else:
            self._pf_set = value
        cmd.q_pct, cmd.pf_setpoint = None, 1.0
        if self._mode == 3:
            cmd.pf_setpoint = self._pf_set
        elif self._mode == 4:
            cmd.q_pct = self._q_set * self.spec.rated_kw / self.spec.max_kva


def _status(state: InvState, faults: set[Fault]) -> int:
    if state == InvState.FAULT:
        for f, code in FAULT_STATUS.items():
            if f in faults:
                return code
    return STATUS.get(state, 0x0000)
