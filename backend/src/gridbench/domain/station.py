"""Weather station: irradiance (plane of array) and ambient temperature sensors.

What a PV plant typically installs next to the array:
- pyranometer or reference cell in the module plane (POA, W/m²), sometimes a second one
  horizontal (GHI);
- shielded ambient temperature probe (°C);
- optionally back-of-module temperature, relative humidity, wind.

The station samples the same sky the inverters see (sun position + cloud model) at its own
spot (`spatial_offset_s`), and adds the instrument's own behaviour: measurement noise,
a pyranometer's thermal lag (~5 s) and a slow ambient-probe lag (~60 s).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from pydantic import BaseModel, Field

from .solar import cell_temperature
from .transport import TransportConfig

PYRANOMETER_TAU_S = 5.0      # class A thermopile: 95 % response in ~15 s
AMBIENT_TAU_S = 60.0         # shielded PT1000 / RTD probe
MODULE_NOCT_C = 45.0
WIND_MEAN_MS = 2.5


class StationConfig(BaseModel):
    id: str
    in_service: bool = True   # False = out of service: kept in the plant, not simulated
    name: str
    spec_key: str
    tilt_deg: float = Field(default=10, ge=0, le=90)
    azimuth_deg: float = Field(default=180, ge=0, lt=360)
    spatial_offset_s: float = Field(default=0, ge=0, le=120)
    transport: TransportConfig


@dataclass
class StationReading:
    poa_wm2: float = 0.0          # irradiance in the configured plane (tilt 0 = GHI)
    poa_raw_wm2: float = 0.0      # before temperature compensation (thermopile)
    ambient_c: float = 20.0
    module_c: float = 20.0        # back-of-module probe
    body_c: float = 20.0          # instrument body / reference cell temperature
    rh_pct: float = 60.0
    wind_ms: float = 0.0
    wind_dir_deg: float = 0.0
    daily_kwh_m2: float = 0.0     # irradiation integrated since local midnight
    ghi_wm2: float = 0.0          # second, horizontal sensor (stations with two channels)
    daily_ghi_kwh_m2: float = 0.0


class StationRuntime:
    def __init__(self, cfg: StationConfig, seed: int) -> None:
        self.cfg = cfg
        self._rng = random.Random(seed)
        self.reading = StationReading()
        self._started = False
        self._day: int | None = None
        self._probe_bias = self._rng.gauss(0, 0.15)  # calibration offset of this probe, °C
        self.offset_wm2 = 0.0  # zero offset written over Modbus (sensors that allow it)

    def step(self, dt: float, day_of_year: int, poa_true: float, ambient_true: float,
             rh_true: float, ghi_true: float = 0.0) -> None:
        rd, rng = self.reading, self._rng
        if not self._started:  # first sample: no lag from the default values
            rd.poa_wm2, rd.ghi_wm2 = poa_true, ghi_true
            rd.ambient_c, rd.rh_pct = ambient_true + self._probe_bias, rh_true
            self._started = True
        if self._day != day_of_year:
            self._day, rd.daily_kwh_m2, rd.daily_ghi_kwh_m2 = day_of_year, 0.0, 0.0
        a_fast = 1 - math.exp(-dt / PYRANOMETER_TAU_S) if dt > 0 else 1.0
        a_slow = 1 - math.exp(-dt / AMBIENT_TAU_S) if dt > 0 else 1.0
        rd.poa_wm2 = self._lagged(rd.poa_wm2, poa_true, a_fast)
        rd.ghi_wm2 = self._lagged(rd.ghi_wm2, ghi_true, a_fast)
        rd.ambient_c += a_slow * (ambient_true + self._probe_bias - rd.ambient_c)
        rd.ambient_c += rng.gauss(0, 0.02)
        rd.module_c = cell_temperature(rd.ambient_c, rd.poa_wm2, MODULE_NOCT_C) - 2.0 \
            + rng.gauss(0, 0.05)
        # the instrument body heats a few degrees above ambient under sun
        rd.body_c = rd.ambient_c + 0.006 * rd.poa_wm2 + rng.gauss(0, 0.03)
        # thermopile sensitivity drifts ~ -0.1 %/K away from 20 °C; the device compensates
        rd.poa_raw_wm2 = rd.poa_wm2 * (1 - 0.001 * (rd.body_c - 20.0))
        rd.rh_pct = min(100.0, max(5.0, rd.rh_pct + a_slow * (rh_true - rd.rh_pct)
                                   + rng.gauss(0, 0.05)))
        k = min(dt, 5.0)
        rd.wind_ms = max(0.0, rd.wind_ms + 0.05 * (WIND_MEAN_MS - rd.wind_ms) * k
                         + rng.gauss(0, 0.25) * math.sqrt(k))
        rd.wind_dir_deg = (rd.wind_dir_deg + rng.gauss(0, 4) * math.sqrt(k)) % 360
        rd.daily_kwh_m2 += rd.poa_wm2 * dt / 3_600_000
        rd.daily_ghi_kwh_m2 += rd.ghi_wm2 * dt / 3_600_000

    def _lagged(self, shown: float, true: float, alpha: float) -> float:
        """First-order sensor response plus measurement noise (~0.4 % + 0.3 W/m²)."""
        noise = self._rng.gauss(0, 0.004 * true + 0.3) if true > 0 else self._rng.gauss(0, 0.2)
        return max(0.0, shown + alpha * (true - shown) + noise * 0.3)

    @property
    def poa_reported(self) -> float:
        return max(0.0, self.reading.poa_wm2 + self.offset_wm2)


def relative_humidity(ambient_c: float, temp_min_c: float, temp_max_c: float,
                      cloud_factor: float) -> float:
    """Diurnal RH: humid near the daily minimum, dry in the afternoon; clouds keep it up."""
    span = max(1.0, temp_max_c - temp_min_c)
    frac = min(1.0, max(0.0, (ambient_c - temp_min_c) / span))
    return min(98.0, 92.0 - 42.0 * frac + 10.0 * (1 - cloud_factor))
