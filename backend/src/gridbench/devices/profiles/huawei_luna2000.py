"""Huawei LUNA2000-2.0MWH / 5.0MWH (Smart String ESS) read through a SmartLogger-style map.

ILLUSTRATIVE map, VERIFICAR against "SmartLogger ModBus Interface Definitions" and the PCS /
ESS manual of the exact firmware. Battery block addresses follow the public SUN2000 battery
registers (37000 area, big-endian holding FC3); utility-scale specifics (counters, limits,
control block 47500) are placeholders. Gain = divisor like huawei.py.

Sign: Huawei convention — charge/discharge power and bus current are POSITIVE WHILE CHARGING
(the simulator domain is + discharge; the profile inverts it).
Control (holding, write):
  40200 startup_cmd / 40201 shutdown_cmd   write any value = run / stop
  47086 working_mode      0 manual (power setpoint), 1 automatic (self-consumption)
  47500 power_setpoint    i32 kW×1000 (W), + charging / − discharging, |P| <= rated else exc. 03
  47502 maintenance_mode  1 = maintenance (PCS idle), 0 = normal
"""

from __future__ import annotations

from datetime import datetime

from ...domain.battery import BatteryRuntime, BessFault, BessMode, BessState
from ..catalog import BessSpec
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected, serial_for
from .bess_common import alarm_bits, apply_setpoint, first_alarm_code, set_mode

ALARM1 = {BessFault.SOC_HIGH: 0, BessFault.SOC_LOW: 1, BessFault.OVER_TEMP: 2,
          BessFault.LOW_INSULATION: 3, BessFault.PCS_FAULT: 4, BessFault.GRID_FAULT: 5}
FAULT_CODE = {BessFault.PCS_FAULT: 3001, BessFault.GRID_FAULT: 2032, BessFault.OVER_TEMP: 3101,
              BessFault.LOW_INSULATION: 2062, BessFault.SOC_HIGH: 3201, BessFault.SOC_LOW: 3202}
# 0 offline, 1 standby, 2 running, 3 fault, 4 sleep
RUNNING = {BessState.OFF: 0, BessState.MAINTENANCE: 4, BessState.STANDBY: 1,
           BessState.CHARGING: 2, BessState.DISCHARGING: 2, BessState.FAULT: 3}


def _p(name, addr, dtype, gain=1.0, unit="", access="r", desc="", length=0):
    return Point(name, "hr", addr, dtype, gain, unit, access, desc, length, False, True)


def build_map() -> RegisterMap:
    pts = [
        _p("model_name", 30000, "str", desc="Model", length=15),
        _p("sn", 30015, "str", desc="Serial number", length=10),
        _p("running_status", 37000, "u16", desc="0 offline 1 standby 2 running 3 fault 4 sleep"),
        _p("charge_discharge_power", 37001, "i32", 1000, "kW", desc="Power, + CHARGING"),
        _p("bus_voltage", 37003, "u16", 10, "V", desc="DC bus voltage"),
        _p("soc", 37004, "u16", 10, "%", desc="State of charge"),
        _p("soh", 37005, "u16", 10, "%", desc="State of health"),
        _p("rated_charge_power", 37007, "u32", 1000, "kW", desc="Rated charge power"),
        _p("rated_discharge_power", 37009, "u32", 1000, "kW", desc="Rated discharge power"),
        _p("rated_capacity", 37011, "u32", 1000, "kWh", desc="Rated capacity"),
        _p("max_charge_power", 37013, "u32", 1000, "kW", desc="Max charge power now (BMS)"),
        _p("max_discharge_power", 37015, "u32", 1000, "kW", desc="Max discharge power now (BMS)"),
        _p("bus_current", 37021, "i16", 10, "A", desc="DC current, + charging"),
        _p("cell_temp_max", 37022, "i16", 10, "°C", desc="Cell temperature, maximum"),
        _p("cell_temp_min", 37023, "i16", 10, "°C", desc="Cell temperature, minimum"),
        _p("cell_temp_avg", 37024, "i16", 10, "°C", desc="Cell temperature, average"),
        _p("daily_charge", 37046, "u32", 100, "kWh", desc="Energy charged today"),
        _p("daily_discharge", 37048, "u32", 100, "kWh", desc="Energy discharged today"),
        _p("total_charge", 37066, "u32", 100, "kWh", desc="Accumulated charged energy"),
        _p("total_discharge", 37068, "u32", 100, "kWh", desc="Accumulated discharged energy"),
        _p("alarm1", 37200, "u16", desc="Alarm 1 bitfield"),
        _p("alarm2", 37201, "u16", desc="Alarm 2 bitfield"),
        _p("fault_code", 37202, "u16", desc="Main fault code"),
        _p("startup_cmd", 40200, "u16", access="rw", desc="Run (write any value)"),
        _p("shutdown_cmd", 40201, "u16", access="rw", desc="Stop (write any value)"),
        _p("working_mode", 47086, "u16", access="rw", desc="0 manual power setpoint, 1 automatic"),
        _p("power_setpoint", 47500, "i32", 1000, "kW", "rw", "Power setpoint, + CHARGING"),
        _p("maintenance_mode", 47502, "u16", access="rw", desc="1 = maintenance"),
    ]
    return RegisterMap(pts, fill=[("hr", 37000, 37030), ("hr", 37040, 37075)])


class HuaweiLunaProfile(DeviceProfile):
    key = "huawei_luna2000"
    label = "Huawei LUNA2000 ESS vía SmartLogger (ilustrativo)"

    def __init__(self, spec: BessSpec, device_id: str) -> None:
        super().__init__(build_map())
        self.spec = spec
        self.sn = serial_for("ES", device_id, 20)

    def values(self, rt: BatteryRuntime, now: datetime) -> dict:
        rd, cfg = rt.reading, rt.cfg
        return {
            "model_name": self.spec.model, "sn": self.sn, "running_status": RUNNING[rd.state],
            "charge_discharge_power": -rd.p_kw, "bus_voltage": rd.v_dc, "soc": rd.soc_pct,
            "soh": rd.soh_pct, "rated_charge_power": cfg.power_kw,
            "rated_discharge_power": cfg.power_kw, "rated_capacity": cfg.energy_kwh,
            "max_charge_power": rd.max_charge_kw, "max_discharge_power": rd.max_discharge_kw,
            "bus_current": -rd.i_dc, "cell_temp_max": rd.t_max_c, "cell_temp_min": rd.t_min_c,
            "cell_temp_avg": rd.t_avg_c, "daily_charge": rd.daily_charged_kwh,
            "daily_discharge": rd.daily_discharged_kwh, "total_charge": rd.charged_kwh,
            "total_discharge": rd.discharged_kwh, "alarm1": alarm_bits(rd.alarms, ALARM1),
            "alarm2": 0, "fault_code": first_alarm_code(rd.faults, FAULT_CODE),
            "startup_cmd": 0, "shutdown_cmd": 0,
            "working_mode": 1 if cfg.mode == BessMode.AUTO else 0,
            "power_setpoint": -cfg.setpoint_kw, "maintenance_mode": int(cfg.maintenance),
        }

    def on_write(self, point: Point, value: float, rt: BatteryRuntime, now: datetime) -> None:
        name = point.name
        if name == "startup_cmd":
            rt.command_run(True)
        elif name == "shutdown_cmd":
            rt.command_run(False)
        elif name == "working_mode":
            if int(value) not in (0, 1):
                raise WriteRejected("0 manual / 1 automático")
            set_mode(rt, int(value) == 1)
        elif name == "power_setpoint":
            apply_setpoint(rt, -value)                 # kW; Huawei: + charging
        elif name == "maintenance_mode":
            if int(value) not in (0, 1):
                raise WriteRejected("0 normal / 1 mantenimiento")
            rt.command_maintenance(int(value) == 1)
