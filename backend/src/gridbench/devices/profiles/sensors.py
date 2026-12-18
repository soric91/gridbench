"""Weather / irradiance sensor register maps (pyranometers, reference cells, T/RH probes).

Sources are listed per sensor in devices.catalog.SENSORS (`source`). Addresses are
0-based PDU addresses (what goes on the wire).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ...domain.station import StationRuntime
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected

_RW = "rw"


class KippSmpProfile(DeviceProfile):
    """Kipp & Zonen SMP smart pyranometers (SMP3/SMP6/SMP10/SMP12). Input registers FC04."""

    key = "kipp_smp"
    label = "Kipp & Zonen SMP Modbus (input registers)"

    def __init__(self, device_id: str, device_type: int) -> None:
        i = "ir"
        super().__init__(RegisterMap([
            Point("device_type", i, 0, "u16", description="IO_DEVICE_TYPE (modelo SMP)",
                  verify=True),
            Point("datamodel_version", i, 1, "u16", description="IO_DATAMODEL_VERSION"),
            Point("operational_mode", i, 2, "u16", description="IO_OPERATIONAL_MODE (0 normal)"),
            Point("status_flags", i, 3, "u16", description="IO_STATUS_FLAGS (0 = OK)"),
            Point("scale_factor", i, 4, "i16",
                  description="IO_SCALE_FACTOR: decimales de IO_SENSOR1_DATA (0)"),
            Point("irradiance", i, 5, "i16", 1, "W/m²",
                  description="IO_SENSOR1_DATA: irradiancia compensada en temperatura"),
            Point("irradiance_raw", i, 6, "i16", 1, "W/m²",
                  description="IO_RAW_SENSOR1_DATA: sin compensar"),
            Point("irradiance_stdev", i, 7, "u16", 1, "W/m²",
                  description="IO_STDEV_SENSOR1: desviación estándar"),
            Point("body_temperature", i, 8, "i16", 10, "°C",
                  description="IO_BODY_TEMPERATURE (0,1 °C)"),
            Point("ext_power", i, 9, "u16", 10, "V", description="IO_EXT_POWER_SENSOR (0,1 V)"),
        ]))
        self._type = device_type

    def values(self, rt: StationRuntime, now: datetime) -> dict:
        rd = rt.reading
        return {"device_type": self._type, "datamodel_version": 102, "operational_mode": 0,
                "status_flags": 0, "scale_factor": 0, "irradiance": rt.poa_reported,
                "irradiance_raw": rd.poa_raw_wm2, "irradiance_stdev": 0.4 + 0.002 * rd.poa_wm2,
                "body_temperature": rd.body_c, "ext_power": 12.1}


class SevenSensorProfile(DeviceProfile):
    """SEVEN Sensor box 3S (irradiance cell + external PT1000 probes + wind). FC04."""

    key = "seven_3s"
    label = "SEVEN Sensor 3S Modbus (input registers, FC04)"

    def __init__(self, device_id: str) -> None:
        i = "ir"
        super().__init__(RegisterMap([
            Point("irradiance", i, 12, "u16", 10, "W/m²",
                  description="Irradiancia compensada en temperatura (0,1 W/m²)"),
            Point("cell_temperature", i, 15, "i16", 10, "°C", description="Temperatura de la celda"),
            Point("ext_temperature_1", i, 21, "i16", 10, "°C",
                  description="Temperatura externa 1: ambiente (3S-AT-PT1000)"),
            Point("ext_temperature_2", i, 29, "i16", 10, "°C",
                  description="Temperatura externa 2: módulo (3S-MT-PT1000)"),
            Point("humidity", i, 33, "u16", 1, "%", description="Humedad relativa"),
            Point("wind_direction", i, 52, "u16", 1, "°", description="Dirección del viento"),
            Point("wind_speed", i, 53, "u16", 100, "m/s", description="Velocidad del viento (0,01 m/s)"),
        ], fill=[("ir", 0, 53)]))  # "can be read individually or in blocks"

    def values(self, rt: StationRuntime, now: datetime) -> dict:
        rd = rt.reading
        return {"irradiance": rt.poa_reported, "cell_temperature": rd.body_c,
                "ext_temperature_1": rd.ambient_c, "ext_temperature_2": rd.module_c,
                "humidity": rd.rh_pct, "wind_direction": rd.wind_dir_deg,
                "wind_speed": rd.wind_ms}


class RenkePyranometerProfile(DeviceProfile):
    """Renke RS-RA-N01 photoelectric pyranometer. Same data on FC03 and FC04."""

    key = "renke_ra"
    label = "Renke RS-RA-N01 Modbus (FC03/FC04)"

    def __init__(self, device_id: str, unit_id: int) -> None:
        pts = []
        for t in ("hr", "ir"):
            pts.append(Point(f"radiation_{t}", t, 0x0000, "u16", 1, "W/m²",
                             description="Radiación solar"))
        pts += [
            Point("deviation", "hr", 0x0052, "i16", 1, "W/m²", access=_RW,
                  description="Desviación (offset) de radiación, R/W"),
            Point("device_address", "hr", 0x07D0, "u16", access=_RW,
                  description="Dirección del equipo 1-254 (cambiarla en Configurar Modbus)"),
            Point("baud_code", "hr", 0x07D1, "u16", access=_RW,
                  description="Baudios: 0=2400, 1=4800, 2=9600"),
        ]
        super().__init__(RegisterMap(pts))
        self._unit_id = unit_id

    def values(self, rt: StationRuntime, now: datetime) -> dict:
        g = rt.poa_reported
        return {"radiation_hr": g, "radiation_ir": g, "deviation": rt.offset_wm2,
                "device_address": self._unit_id, "baud_code": 1}

    def on_write(self, point: Point, value: Any, rt: StationRuntime, now: datetime) -> None:
        if point.name == "deviation":
            if not -1800 <= value <= 1800:
                raise WriteRejected("desviación fuera de rango")
            rt.offset_wm2 = float(value)
        elif point.name in ("device_address", "baud_code"):
            raise WriteRejected("cambia unit id / baudios en la configuración Modbus del simulador")


class RenkeTempHumidityProfile(DeviceProfile):
    """Renke RS-WS-N01 temperature + humidity transmitter. Same data on FC03 and FC04."""

    key = "renke_ws"
    label = "Renke RS-WS-N01 Modbus (FC03/FC04)"

    def __init__(self, device_id: str) -> None:
        pts = []
        for t in ("hr", "ir"):
            pts += [Point(f"humidity_{t}", t, 0, "u16", 10, "%", description="Humedad relativa",
                          verify=True),
                    Point(f"temperature_{t}", t, 1, "i16", 10, "°C",
                          description="Temperatura ambiente (complemento a 2)", verify=True)]
        super().__init__(RegisterMap(pts))

    def values(self, rt: StationRuntime, now: datetime) -> dict:
        rd = rt.reading
        return {"humidity_hr": rd.rh_pct, "humidity_ir": rd.rh_pct,
                "temperature_hr": rd.ambient_c, "temperature_ir": rd.ambient_c}


class HuaweiEmiProfile(DeviceProfile):
    """Huawei SmartLogger: environmental monitor instrument registers (Modbus TCP,
    logical device ID = RS-485 address of the EMI). Holding registers FC03."""

    key = "huawei_emi"
    label = "Huawei SmartLogger — Environmental Monitor Instrument (holding FC03)"

    def __init__(self, device_id: str) -> None:
        h = "hr"
        super().__init__(RegisterMap([
            Point("wind_speed", h, 40031, "i16", 10, "m/s", description="Wind speed (WSP)"),
            Point("wind_direction", h, 40032, "i16", 1, "°", description="Wind direction (WD)"),
            Point("pv_module_temperature", h, 40033, "i16", 10, "°C",
                  description="PV module temperature"),
            Point("ambient_temperature", h, 40034, "i16", 10, "°C",
                  description="Ambient temperature"),
            Point("total_irradiance", h, 40035, "i16", 10, "W/m²",
                  description="Total irradiance (plano del arreglo)"),
            Point("daily_irradiation_mj", h, 40036, "u32", 1000, "MJ/m²",
                  description="Daily irradiation amount"),
            Point("total_irradiance_2", h, 40038, "i16", 10, "W/m²",
                  description="Total irradiance 2 (sensor horizontal)"),
            Point("daily_irradiation_2_mj", h, 40039, "u32", 1000, "MJ/m²",
                  description="Daily irradiation amount 2"),
            Point("custom_1", h, 40041, "i16", 10, description="Custom 1 (sin uso)"),
            Point("custom_2", h, 40042, "i16", 10, description="Custom 2 (sin uso)"),
            Point("daily_irradiation_kwh", h, 40043, "u32", 1000, "kWh/m²",
                  description="Daily irradiation amount"),
            Point("daily_irradiation_2_kwh", h, 40045, "u32", 1000, "kWh/m²",
                  description="Daily irradiation amount 2"),
        ]))

    def values(self, rt: StationRuntime, now: datetime) -> dict:
        rd = rt.reading
        return {"wind_speed": rd.wind_ms, "wind_direction": rd.wind_dir_deg,
                "pv_module_temperature": rd.module_c, "ambient_temperature": rd.ambient_c,
                "total_irradiance": rt.poa_reported,
                "daily_irradiation_mj": rd.daily_kwh_m2 * 3.6,
                "total_irradiance_2": rd.ghi_wm2,
                "daily_irradiation_2_mj": rd.daily_ghi_kwh_m2 * 3.6,
                "custom_1": 0, "custom_2": 0,
                "daily_irradiation_kwh": rd.daily_kwh_m2,
                "daily_irradiation_2_kwh": rd.daily_ghi_kwh_m2}


_KIPP_TYPE = {"kipp_smp10": 610, "kipp_smp3": 603}


def sensor_profile(spec_key: str, profile: str, device_id: str, unit_id: int) -> DeviceProfile:
    match profile:
        case "kipp_smp":
            return KippSmpProfile(device_id, _KIPP_TYPE.get(spec_key, 600))
        case "seven_3s":
            return SevenSensorProfile(device_id)
        case "renke_ra":
            return RenkePyranometerProfile(device_id, unit_id)
        case "renke_ws":
            return RenkeTempHumidityProfile(device_id)
        case "huawei_emi":
            return HuaweiEmiProfile(device_id)
    raise ValueError(f"Perfil de sensor desconocido: {profile}")

