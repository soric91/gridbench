"""Sungrow SG — "Communication Protocol of PV Grid-Connected String Inverters" (V1.1.85, 2026).

Input registers (FC4) for telemetry, holding (FC3/6/16) for control. The document uses
base-1 numbering: protocol address = documented address − 1 (doc 5031 → 5030).
32-bit values: low word first (CDAB), as reported by integrators.
"""

from __future__ import annotations

from datetime import datetime

from ...domain.inverter import Fault, InverterRuntime, InvState
from ..catalog import InverterSpec
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected, serial_for

WORK_STATE = {
    InvState.RUNNING: 0x0000, InvState.SHUTDOWN_CMD: 0x8000, InvState.GRID_CHECK: 0x1200,
    InvState.STANDBY_NO_IRRADIANCE: 0x1400, InvState.STARTING: 0x1600,
    InvState.LIMITED: 0x8200, InvState.DERATING_TEMP: 0x8100, InvState.FAULT: 0x5500,
}
FAULT_CODE = {
    Fault.GRID_OVERVOLTAGE: 2, Fault.GRID_UNDERVOLTAGE: 4, Fault.GRID_OVERFREQ: 8,
    Fault.GRID_UNDERFREQ: 9, Fault.GRID_LOSS: 10, Fault.WIRING: 13, Fault.LOW_INSULATION: 39,
    Fault.DC_OVERVOLTAGE: 70,
}
DEVICE_TYPE = {"SG5.0RS": 0x2606, "SG10RT": 0x243D, "SG110CX": 0x2C08,
               "SG125HV": 0x0129, "SG350HX": 0x2C1B}
MAX_MPPT = 3


def _ir(doc, name, dtype, gain=1.0, unit="", desc="", length=0, verify=False):
    return Point(name, "ir", doc - 1, dtype, gain, unit, "r", f"{desc} (doc {doc})", length,
                 dtype in ("u32", "i32"), verify)


def _hr(doc, name, dtype="u16", gain=1.0, unit="", desc="", verify=False):
    return Point(name, "hr", doc - 1, dtype, gain, unit, "rw", f"{desc} (doc {doc})", 0,
                 False, verify)


def build_map() -> RegisterMap:
    pts = [
        _ir(4990, "sn", "str", desc="Serial number", length=10),
        _ir(5000, "device_type", "u16", desc="Device type code", verify=True),
        _ir(5001, "nominal_power", "u16", 10, "kW", "Nominal active power"),
        _ir(5002, "output_type", "u16", desc="0 1P, 1 3P4L, 2 3P3L"),
        _ir(5003, "daily_yield", "u16", 10, "kWh", "Daily power yields"),
        _ir(5004, "total_yield", "u32", 1, "kWh", "Total power yields"),
        _ir(5006, "total_running_time", "u32", 1, "h", "Total running time"),
        _ir(5008, "internal_temp", "i16", 10, "°C", "Internal temperature"),
        _ir(5009, "apparent_power", "u32", 1, "VA", "Total apparent power"),
    ]
    for k in range(MAX_MPPT):
        pts.append(_ir(5011 + 2 * k, f"mppt{k + 1}_v", "u16", 10, "V", f"MPPT {k + 1} voltage"))
        pts.append(_ir(5012 + 2 * k, f"mppt{k + 1}_i", "u16", 10, "A", f"MPPT {k + 1} current"))
    pts += [
        _ir(5017, "dc_power", "u32", 1, "W", "Total DC power"),
        _ir(5019, "v_a", "u16", 10, "V", "A-B line / phase A voltage"),
        _ir(5020, "v_b", "u16", 10, "V", "B-C line / phase B voltage"),
        _ir(5021, "v_c", "u16", 10, "V", "C-A line / phase C voltage"),
        _ir(5022, "i_a", "u16", 10, "A", "Phase A current"),
        _ir(5023, "i_b", "u16", 10, "A", "Phase B current"),
        _ir(5024, "i_c", "u16", 10, "A", "Phase C current"),
        _ir(5031, "active_power", "u32", 1, "W", "Total active power"),
        _ir(5033, "reactive_power", "i32", 1, "var", "Reactive power"),
        _ir(5035, "power_factor", "i16", 1000, "", "Power factor"),
        _ir(5036, "grid_frequency", "u16", 10, "Hz", "Grid frequency"),
        _ir(5038, "work_state", "u16", desc="Work state (0x0000 run, 0x5500 fault…)"),
        _ir(5045, "fault_code", "u16", desc="Fault/alarm code 1", verify=True),
        _ir(5071, "insulation", "u16", 1, "kΩ", "Array insulation resistance"),
        _ir(5113, "daily_running_time", "u16", 1, "min", "Daily running time"),
        _ir(5144, "total_yield_precise", "u32", 10, "kWh", "Total power yields (0.1 kWh)"),
        _hr(5000, "clock_year", desc="System clock: year"),
        _hr(5001, "clock_month", desc="System clock: month"),
        _hr(5002, "clock_day", desc="System clock: day"),
        _hr(5003, "clock_hour", desc="System clock: hour"),
        _hr(5004, "clock_minute", desc="System clock: minute"),
        _hr(5005, "clock_second", desc="System clock: second"),
        # ---- Holding (RW) per "户用及工商业光伏并网逆变器通信协议" V1.1.85 (2026-03-27), table 4.
        # Q(P)/Q(U) curves 5048–5154 are not simulated.
        _hr(5006, "start_stop", desc="0xCF start, 0xCE stop"),
        _hr(5007, "limit_switch", desc="Power limitation 0xAA enable / 0x55 disable (default on)"),
        _hr(5008, "limit_setting", gain=10, unit="%", desc="Power limitation 0–100 % (0.1 %; needs 5007)"),
        _hr(5010, "export_limit_switch", desc="Feed-in limitation 0xAA/0x55 (stored; needs meter)"),
        _hr(5011, "export_limit_kw", gain=100, unit="kW", desc="Feed-in limit value 0.01 kW (stored)"),
        _hr(5015, "export_limit_pct", gain=10, unit="%", desc="Feed-in limit ratio 0.1 % (stored)"),
        _hr(5019, "pf_setting", "i16", 1000, desc="Power factor setting (needs 5036 = 0xA1)"),
        _hr(5020, "overload_switch", desc="Active overload 0xAA/0x55: 5008 up to 110 % when on"),
        _hr(5033, "night_q_pct", "i16", 10, "%", desc="Night SVG reactive ratio ±100 % (needs 5035)"),
        _hr(5034, "local_remote", desc="1 remote, 2 local (protocol writes refused), 3 both"),
        _hr(5035, "night_svg_switch", desc="Night SVG 0xAA enable / 0x55 disable"),
        _hr(5036, "q_mode", desc="Reactive mode 0x55 off(PF=1), 0xA1 PF, 0xA2 Q %, 0xA3 Q(P), 0xA4 Q(U)"),
        _hr(5037, "q_pct", "i16", 10, "%", desc="Reactive ratio ±100 % (0.1 %; needs 5036 = 0xA2)"),
        _hr(5039, "limit_kw", gain=10, unit="kW", desc="Power limitation actual value 0.1 kW (needs 5007)"),
        _hr(5040, "q_kvar", "i16", 10, "kvar", desc="Reactive limitation actual value 0.1 kvar (needs 0xA2)"),
        _hr(5041, "pid_repair", desc="PID repair 0xAA/0x55 (stored)"),
        _hr(5042, "pid_protect", desc="PID protection 0xAA/0x55 (stored)"),
    ]
    return RegisterMap(pts, fill=[("ir", 4989, 5145), ("hr", 4999, 5042)])


ON_OFF = (0xAA, 0x55)
Q_MODES = (0x55, 0xA1, 0xA2, 0xA3, 0xA4)


class SungrowProfile(DeviceProfile):
    key = "sungrow"
    label = "Sungrow PV Grid-Connected String Inverters protocol"

    def __init__(self, spec: InverterSpec, device_id: str) -> None:
        super().__init__(build_map())
        self.spec = spec
        self.sn = serial_for("A2", device_id, 20)
        self._limit_enabled = True          # doc: 5007 "默认使能" (enabled by default)
        self._daily_minutes = 0.0
        self.stored.update(export_limit_switch=0x55, export_limit_kw=spec.max_kw,
                           export_limit_pct=100, overload_switch=0x55, local_remote=3,
                           night_svg_switch=0x55, q_mode=0x55, pid_repair=0x55, pid_protect=0x55)

    def values(self, rt: InverterRuntime, now: datetime) -> dict:
        rd, spec, cmd = rt.reading, self.spec, rt.cmd
        three = spec.ac_phases == 3 and len(rd.v_ac) == 3
        v = {
            "sn": self.sn, "device_type": DEVICE_TYPE.get(spec.model, 0x2C00),
            "nominal_power": spec.rated_kw, "output_type": 1 if three else 0,
            "daily_yield": rd.daily_kwh, "total_yield": rd.total_kwh,
            "total_running_time": rd.running_hours, "internal_temp": rd.temperature_c,
            "apparent_power": rd.apparent_va, "dc_power": rd.dc_power_w,
            "active_power": rd.ac_power_w, "reactive_power": rd.reactive_var,
            "power_factor": rd.power_factor, "grid_frequency": rd.frequency_hz,
            "work_state": WORK_STATE[rd.state], "fault_code": _fault(rd.faults),
            "insulation": min(65535, rd.insulation_mohm * 1000),
            "daily_running_time": min(1440, rd.running_hours * 60 % 1440),
            "total_yield_precise": rd.total_kwh,
            "clock_year": now.year, "clock_month": now.month, "clock_day": now.day,
            "clock_hour": now.hour, "clock_minute": now.minute, "clock_second": now.second,
            "start_stop": 0xCF if cmd.on else 0xCE,
            "limit_switch": 0xAA if self._limit_enabled else 0x55,
            "limit_setting": cmd.limit_pct if self._limit_enabled else 100.0,
            "limit_kw": cmd.limit_kw if cmd.limit_kw is not None else spec.max_kw,
            "pf_setting": cmd.pf_setpoint,
            "q_pct": cmd.q_pct or 0.0, "q_kvar": spec.max_kva * (cmd.q_pct or 0.0) / 100,
            "night_q_pct": cmd.night_q_pct or 0.0,
        }
        v.update(self.stored)
        for k in range(MAX_MPPT):
            m = rd.mppt[k] if k < len(rd.mppt) else None
            v[f"mppt{k + 1}_v"] = m.voltage if m else 0.0
            v[f"mppt{k + 1}_i"] = m.current if m else 0.0
        volts = rd.v_ac if three else (rd.v_ac[:1] + [0, 0] if rd.v_ac else [0, 0, 0])
        amps = rd.i_ac if three else (rd.i_ac[:1] + [0, 0] if rd.i_ac else [0, 0, 0])
        v.update({"v_a": volts[0], "v_b": volts[1], "v_c": volts[2],
                  "i_a": amps[0], "i_b": amps[1], "i_c": amps[2]})
        return v

    def on_write(self, point: Point, value: float, rt: InverterRuntime, now: datetime) -> None:
        cmd, name, st = rt.cmd, point.name, self.stored
        if name.startswith("clock_"):
            return
        if st["local_remote"] == 2 and name != "local_remote":
            raise WriteRejected("control local (5034 = 2): solo desde la app")
        if name == "start_stop":
            if int(value) not in (0xCF, 0xCE):
                raise WriteRejected("0xCF/0xCE")
            cmd.on = int(value) == 0xCF
        elif name == "limit_switch":
            self._enum(point, value, ON_OFF)
            self._limit_enabled = int(value) == 0xAA
            if not self._limit_enabled:
                cmd.limit_pct, cmd.limit_kw = 100.0, None
        elif name in ("limit_setting", "limit_kw"):
            self._limit_write(name, value, cmd)
        elif name in ("pf_setting", "q_pct", "q_kvar"):
            self._reactive_write(name, value, cmd)
        elif name == "q_mode":
            self._enum(point, value, Q_MODES)
            if int(value) == 0x55:                  # off: power factor back to 1
                cmd.pf_setpoint, cmd.q_pct = 1.0, None
            elif int(value) != 0xA2:
                cmd.q_pct = None
        elif name == "night_svg_switch":
            self._enum(point, value, ON_OFF)
            if int(value) == 0x55:
                cmd.night_q_pct = None
        elif name == "night_q_pct":
            if st["night_svg_switch"] != 0xAA:
                raise WriteRejected("primero 5035 = 0xAA")
            if not -100 <= value <= 100:
                raise WriteRejected("±100 %")
            cmd.night_q_pct = value
        elif name in ("export_limit_switch", "overload_switch", "pid_repair", "pid_protect"):
            self._enum(point, value, ON_OFF)
        elif name == "local_remote":
            self._enum(point, value, (1, 2, 3))
        elif name == "export_limit_kw":
            self.remember(point, value, 0, self.spec.max_kw)
        elif name == "export_limit_pct":
            self.remember(point, value, 0, 100)

    def _enum(self, point: Point, value: float, allowed: tuple[int, ...]) -> None:
        if int(value) not in allowed:
            raise WriteRejected("/".join(hex(a) if a > 9 else str(a) for a in allowed))
        self.stored[point.name] = int(value)

    def _limit_write(self, name: str, value: float, cmd) -> None:
        if not self._limit_enabled:
            raise WriteRejected("primero 5007 = 0xAA")
        if name == "limit_kw":
            if not 0 <= value <= self.spec.max_kw:
                raise WriteRejected(f"0..{self.spec.max_kw} kW")
            cmd.limit_kw = None if value >= self.spec.max_kw else value
            return
        top = 110 if self.stored["overload_switch"] == 0xAA else 100
        if not 0 <= value <= top:
            raise WriteRejected(f"0..{top} %")
        cmd.limit_pct = min(100.0, value)

    def _reactive_write(self, name: str, value: float, cmd) -> None:
        mode = self.stored["q_mode"]
        if name == "pf_setting":
            if mode != 0xA1:
                raise WriteRejected("primero 5036 = 0xA1")
            if not 0.8 <= abs(value) <= 1:
                raise WriteRejected("|PF| 0.8..1")
            cmd.pf_setpoint, cmd.q_pct = value, None
            return
        if mode != 0xA2:
            raise WriteRejected("primero 5036 = 0xA2")
        pct = value if name == "q_pct" else value / self.spec.max_kva * 100
        if not -100 <= pct <= 100:
            raise WriteRejected("±100 %")
        cmd.q_pct = pct


def _fault(faults: set[Fault]) -> int:
    for f in (Fault.GRID_LOSS, Fault.GRID_OVERVOLTAGE, Fault.GRID_UNDERVOLTAGE,
              Fault.GRID_OVERFREQ, Fault.GRID_UNDERFREQ, Fault.WIRING, Fault.DC_OVERVOLTAGE,
              Fault.LOW_INSULATION):
        if f in faults:
            return FAULT_CODE[f]
    return 0
