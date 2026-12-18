"""Sungrow PowerTitan (ST2752UX-like) — PCS+BMS container, Modbus TCP.

ILLUSTRATIVE map, VERIFICAR against the Sungrow "Communication Protocol" of the ESS and the
exact firmware. Style follows sungrow.py: input registers FC4 for telemetry, holding registers
(FC3/6/16) for control, document numbering base 1 (protocol address = documented − 1),
32-bit words low-word first (CDAB).

Sign: P > 0 = DISCHARGE (same as the simulator domain).
Control (holding, document addresses):
  43000 start_stop       0xCF run / 0xCE stop (like the Sungrow inverter)
  43001 control_mode     0 manual (setpoint), 1 automatic (PV self-consumption / peak shaving)
  43002 power_setpoint   i32 CDAB, 0.1 kW, + discharge / − charge, |P| <= rated else exc. 03
  43004 maintenance      1 = maintenance (PCS idle), 0 = normal
"""

from __future__ import annotations

from datetime import datetime

from ...domain.battery import BatteryRuntime, BessFault, BessMode, BessState
from ..catalog import BessSpec
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected, serial_for
from .bess_common import alarm_bits, apply_setpoint, first_alarm_code, set_mode

# 0 stop, 1 standby, 2 charging, 3 discharging, 4 fault, 5 maintenance
SYSTEM_STATE = {BessState.OFF: 0, BessState.STANDBY: 1, BessState.CHARGING: 2,
                BessState.DISCHARGING: 3, BessState.FAULT: 4, BessState.MAINTENANCE: 5}
ALARM1 = {BessFault.SOC_HIGH: 0, BessFault.SOC_LOW: 1, BessFault.OVER_TEMP: 2,
          BessFault.LOW_INSULATION: 3, BessFault.PCS_FAULT: 4, BessFault.GRID_FAULT: 5}
FAULT_CODE = {BessFault.PCS_FAULT: 301, BessFault.GRID_FAULT: 10, BessFault.OVER_TEMP: 401,
              BessFault.LOW_INSULATION: 39, BessFault.SOC_HIGH: 501, BessFault.SOC_LOW: 502}
START, STOP = 0xCF, 0xCE


def _ir(doc, name, dtype, gain=1.0, unit="", desc=""):
    return Point(name, "ir", doc - 1, dtype, gain, unit, "r", f"{desc} (doc {doc})", 0,
                 dtype in ("u32", "i32"), True)


def _hr(doc, name, dtype="u16", gain=1.0, unit="", desc=""):
    return Point(name, "hr", doc - 1, dtype, gain, unit, "rw", f"{desc} (doc {doc})", 0,
                 dtype in ("u32", "i32"), True)


def build_map() -> RegisterMap:
    pts = [
        Point("sn", "ir", 32989, "str", 1.0, "", "r", "Serial number (doc 32990)", 10, False, True),
        _ir(33000, "system_state", "u16", desc="0 stop 1 standby 2 charging 3 discharging 4 fault 5 maint."),
        _ir(33001, "soc", "u16", 10, "%", "State of charge"),
        _ir(33002, "soh", "u16", 10, "%", "State of health"),
        _ir(33003, "dc_voltage", "u16", 10, "V", "DC pack voltage"),
        _ir(33004, "dc_current", "i16", 10, "A", "DC current, + discharge"),
        _ir(33005, "active_power", "i32", 10, "kW", "AC active power, + discharge"),
        _ir(33007, "reactive_power", "i32", 10, "kvar", "AC reactive power"),
        _ir(33009, "max_charge_power", "u16", 10, "kW", "Max charge power now (BMS)"),
        _ir(33010, "max_discharge_power", "u16", 10, "kW", "Max discharge power now (BMS)"),
        _ir(33011, "cell_temp_max", "i16", 10, "°C", "Cell temperature, maximum"),
        _ir(33012, "cell_temp_min", "i16", 10, "°C", "Cell temperature, minimum"),
        _ir(33013, "cell_temp_avg", "i16", 10, "°C", "Cell temperature, average"),
        _ir(33014, "grid_frequency", "u16", 100, "Hz", "Grid frequency"),
        _ir(33015, "total_charge", "u32", 1, "kWh", "Accumulated charged energy"),
        _ir(33017, "total_discharge", "u32", 1, "kWh", "Accumulated discharged energy"),
        _ir(33019, "daily_charge", "u32", 10, "kWh", "Energy charged today"),
        _ir(33021, "daily_discharge", "u32", 10, "kWh", "Energy discharged today"),
        _ir(33023, "alarm1", "u16", desc="Alarm word 1"),
        _ir(33024, "alarm2", "u16", desc="Alarm word 2"),
        _ir(33025, "fault_code", "u16", desc="Main fault code"),
        _ir(33026, "rated_energy", "u32", 1, "kWh", "Rated energy"),
        _ir(33028, "rated_power", "u16", 10, "kW", "Rated charge / discharge power"),
        _hr(43000, "start_stop", desc="0xCF run, 0xCE stop"),
        _hr(43001, "control_mode", desc="0 manual, 1 automatic"),
        _hr(43002, "power_setpoint", "i32", 10, "kW", "Power setpoint, + discharge"),
        _hr(43004, "maintenance", desc="1 = maintenance"),
    ]
    return RegisterMap(pts, fill=[("ir", 32989, 33028), ("hr", 42999, 43004)])


class SungrowPowerTitanProfile(DeviceProfile):
    key = "sungrow_powertitan"
    label = "Sungrow PowerTitan ST2752UX (ilustrativo)"

    def __init__(self, spec: BessSpec, device_id: str) -> None:
        super().__init__(build_map())
        self.spec = spec
        self.sn = serial_for("PT", device_id, 20)

    def values(self, rt: BatteryRuntime, now: datetime) -> dict:
        rd, cfg = rt.reading, rt.cfg
        return {
            "sn": self.sn, "system_state": SYSTEM_STATE[rd.state], "soc": rd.soc_pct,
            "soh": rd.soh_pct, "dc_voltage": rd.v_dc, "dc_current": rd.i_dc,
            "active_power": rd.p_kw, "reactive_power": 0.0, "max_charge_power": rd.max_charge_kw,
            "max_discharge_power": rd.max_discharge_kw, "cell_temp_max": rd.t_max_c,
            "cell_temp_min": rd.t_min_c, "cell_temp_avg": rd.t_avg_c,
            "grid_frequency": 60.0 if rd.state != BessState.FAULT else 0.0,
            "total_charge": rd.charged_kwh, "total_discharge": rd.discharged_kwh,
            "daily_charge": rd.daily_charged_kwh, "daily_discharge": rd.daily_discharged_kwh,
            "alarm1": alarm_bits(rd.alarms, ALARM1), "alarm2": 0,
            "fault_code": first_alarm_code(rd.faults, FAULT_CODE),
            "rated_energy": cfg.energy_kwh, "rated_power": cfg.power_kw,
            "start_stop": START if cfg.on else STOP,
            "control_mode": 1 if cfg.mode == BessMode.AUTO else 0,
            "power_setpoint": cfg.setpoint_kw, "maintenance": int(cfg.maintenance),
        }

    def on_write(self, point: Point, value: float, rt: BatteryRuntime, now: datetime) -> None:
        name = point.name
        if name == "start_stop":
            if int(value) not in (START, STOP):
                raise WriteRejected("0xCF / 0xCE")
            rt.command_run(int(value) == START)
        elif name == "control_mode":
            if int(value) not in (0, 1):
                raise WriteRejected("0 manual / 1 automático")
            set_mode(rt, int(value) == 1)
        elif name == "power_setpoint":
            apply_setpoint(rt, value)
        elif name == "maintenance":
            if int(value) not in (0, 1):
                raise WriteRejected("0 normal / 1 mantenimiento")
            rt.command_maintenance(int(value) == 1)
