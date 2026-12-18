"""Sun position, clear-sky irradiance, plane-of-array transposition and temperatures.

Models (standard engineering approximations, accurate to a few %):
- Declination/equation of time: Spencer (1971).
- Air mass: Kasten & Young (1989).
- Clear-sky beam: Meinel with altitude correction (Laue 1970), scaled by Linke turbidity.
- Transposition: isotropic sky (Liu & Jordan) + ground reflection.
- Cell temperature: NOCT model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from .site import SiteProfile

SOLAR_CONSTANT = 1361.0
_DEG = math.pi / 180.0


@dataclass(frozen=True)
class SunPosition:
    zenith_deg: float
    azimuth_deg: float  # 0 = north, 90 = east, 180 = south

    @property
    def elevation_deg(self) -> float:
        return 90.0 - self.zenith_deg


@dataclass(frozen=True)
class ClearSky:
    ghi: float
    dni: float
    dhi: float


def sun_position(site: SiteProfile, local_time: datetime) -> SunPosition:
    doy = local_time.timetuple().tm_yday
    gamma = 2 * math.pi / 365 * (doy - 1 + (local_time.hour - 12) / 24)
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    eot_min = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                        - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    minutes = local_time.hour * 60 + local_time.minute + local_time.second / 60
    true_solar = minutes + eot_min + 4 * site.longitude - 60 * site.utc_offset_h
    hour_angle = (true_solar / 4 - 180) * _DEG
    lat = site.latitude * _DEG
    cos_z = (math.sin(lat) * math.sin(decl)
             + math.cos(lat) * math.cos(decl) * math.cos(hour_angle))
    cos_z = max(-1.0, min(1.0, cos_z))
    zenith = math.acos(cos_z)
    sin_z = math.sin(zenith) or 1e-9
    cos_az = (math.sin(decl) - math.sin(lat) * cos_z) / (math.cos(lat) * sin_z or 1e-9)
    azimuth = math.degrees(math.acos(max(-1.0, min(1.0, cos_az))))
    if hour_angle > 0:
        azimuth = 360.0 - azimuth
    return SunPosition(math.degrees(zenith), azimuth)


def extraterrestrial(doy: int) -> float:
    return SOLAR_CONSTANT * (1 + 0.033 * math.cos(2 * math.pi * doy / 365))


def air_mass(zenith_deg: float) -> float:
    if zenith_deg >= 90:
        return float("inf")
    return 1.0 / (math.cos(zenith_deg * _DEG) + 0.50572 * (96.07995 - zenith_deg) ** -1.6364)


def clear_sky(site: SiteProfile, sun: SunPosition, doy: int) -> ClearSky:
    if sun.zenith_deg >= 90:
        return ClearSky(0.0, 0.0, 0.0)
    am = air_mass(sun.zenith_deg)
    h_km = site.altitude_m / 1000.0
    # Turbidity 3.5 reproduces the classic 0.7 transmittance; hazier sites lose more.
    tau = 0.7 - 0.03 * (site.turbidity - 3.5)
    g0 = extraterrestrial(doy)
    dni = g0 * ((1 - 0.14 * h_km) * tau ** (am ** 0.678) + 0.14 * h_km)
    cos_z = math.cos(sun.zenith_deg * _DEG)
    dhi = dni * cos_z * (0.08 + 0.02 * (site.turbidity - 2))
    ghi = dni * cos_z + dhi
    return ClearSky(max(0.0, ghi), max(0.0, dni), max(0.0, dhi))


def plane_of_array(sky: ClearSky, sun: SunPosition, tilt_deg: float, azimuth_deg: float,
                   albedo: float) -> float:
    """Irradiance on a tilted plane (W/m²). `azimuth_deg`: 180 faces south."""
    if sky.ghi <= 0:
        return 0.0
    z = sun.zenith_deg * _DEG
    b = tilt_deg * _DEG
    cos_aoi = (math.cos(z) * math.cos(b)
               + math.sin(z) * math.sin(b) * math.cos((sun.azimuth_deg - azimuth_deg) * _DEG))
    beam = sky.dni * max(0.0, cos_aoi)
    diffuse = sky.dhi * (1 + math.cos(b)) / 2
    ground = sky.ghi * albedo * (1 - math.cos(b)) / 2
    return beam + diffuse + ground


def ambient_temperature(site: SiteProfile, local_time: datetime, cloud_factor: float) -> float:
    """Diurnal cycle: minimum near sunrise (~6 h), maximum mid-afternoon (~14.5 h).

    Clouds damp the daytime rise (cloud_factor 1 = clear, 0 = fully covered).
    """
    hour = local_time.hour + local_time.minute / 60 + local_time.second / 3600
    span = site.temp_max_c - site.temp_min_c
    if 6.0 <= hour <= 14.5:
        frac = (1 - math.cos(math.pi * (hour - 6.0) / 8.5)) / 2
    else:
        since_peak = (hour - 14.5) % 24
        frac = (1 + math.cos(math.pi * since_peak / 15.5)) / 2
    damping = 0.65 + 0.35 * max(0.0, min(1.0, cloud_factor))
    return site.temp_min_c + span * frac * damping


def cell_temperature(ambient_c: float, poa: float, noct_c: float) -> float:
    return ambient_c + (noct_c - 20.0) / 800.0 * poa
