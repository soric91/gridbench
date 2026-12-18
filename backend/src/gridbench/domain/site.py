"""Site profiles: location and climate/grid ranges that drive every simulated value.

Nothing in the simulator is a fixed number: irradiance comes from the sun position
at the site, temperature moves inside the site's daily range, cloudiness follows the
site's climate, and grid voltage/frequency wander inside the site's grid-quality band.
Values are typical climatology (order of magnitude), not certified weather data.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class SiteProfile(BaseModel):
    key: str
    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    altitude_m: float = Field(ge=-100, le=6000)
    utc_offset_h: float = Field(ge=-12, le=14)
    temp_min_c: float = Field(description="Typical daily minimum ambient temperature")
    temp_max_c: float = Field(description="Typical daily maximum ambient temperature")
    cloudiness: float = Field(ge=0, le=1, description="0 = desert sky, 1 = permanently overcast")
    turbidity: float = Field(ge=2, le=7, default=3.5, description="Linke turbidity (haze, dust)")
    albedo: float = Field(ge=0, le=0.9, default=0.2)
    grid_freq_hz: float = Field(default=60.0)
    grid_voltage_band_pct: float = Field(
        ge=0.5, le=12, default=3.0, description="Normal voltage wander (± %) of the local grid"
    )
    grid_freq_sigma_hz: float = Field(ge=0, le=0.5, default=0.02)


SITE_PRESETS: dict[str, SiteProfile] = {
    p.key: p
    for p in [
        SiteProfile(key="bogota", name="Bogotá (CO)", latitude=4.711, longitude=-74.072,
                    altitude_m=2640, utc_offset_h=-5, temp_min_c=7, temp_max_c=19,
                    cloudiness=0.62, turbidity=3.2, grid_voltage_band_pct=3.0),
        SiteProfile(key="medellin", name="Medellín (CO)", latitude=6.244, longitude=-75.581,
                    altitude_m=1495, utc_offset_h=-5, temp_min_c=17, temp_max_c=28,
                    cloudiness=0.52, turbidity=3.6),
        SiteProfile(key="cali", name="Cali (CO)", latitude=3.451, longitude=-76.532,
                    altitude_m=1000, utc_offset_h=-5, temp_min_c=19, temp_max_c=30,
                    cloudiness=0.48, turbidity=3.8),
        SiteProfile(key="barranquilla", name="Barranquilla (CO)", latitude=10.964,
                    longitude=-74.796, altitude_m=18, utc_offset_h=-5, temp_min_c=25,
                    temp_max_c=33, cloudiness=0.32, turbidity=4.2, grid_voltage_band_pct=4.5,
                    grid_freq_sigma_hz=0.03),
        SiteProfile(key="valledupar", name="Valledupar (CO)", latitude=10.463,
                    longitude=-73.253, altitude_m=170, utc_offset_h=-5, temp_min_c=24,
                    temp_max_c=36, cloudiness=0.25, turbidity=4.0, grid_voltage_band_pct=5.5,
                    grid_freq_sigma_hz=0.04),
        SiteProfile(key="la_guajira", name="La Guajira rural (CO)", latitude=11.544,
                    longitude=-72.907, altitude_m=20, utc_offset_h=-5, temp_min_c=25,
                    temp_max_c=35, cloudiness=0.15, turbidity=4.5, albedo=0.3,
                    grid_voltage_band_pct=7.0, grid_freq_sigma_hz=0.06),
        SiteProfile(key="quito", name="Quito (EC)", latitude=-0.180, longitude=-78.468,
                    altitude_m=2850, utc_offset_h=-5, temp_min_c=9, temp_max_c=20,
                    cloudiness=0.58, turbidity=3.0),
        SiteProfile(key="lima", name="Lima (PE)", latitude=-12.046, longitude=-77.043,
                    altitude_m=150, utc_offset_h=-5, temp_min_c=16, temp_max_c=24,
                    cloudiness=0.72, turbidity=4.0),
        SiteProfile(key="panama", name="Ciudad de Panamá (PA)", latitude=8.983,
                    longitude=-79.517, altitude_m=10, utc_offset_h=-5, temp_min_c=24,
                    temp_max_c=31, cloudiness=0.56, turbidity=4.0),
        SiteProfile(key="cdmx", name="Ciudad de México (MX)", latitude=19.433,
                    longitude=-99.133, altitude_m=2240, utc_offset_h=-6, temp_min_c=8,
                    temp_max_c=25, cloudiness=0.40, turbidity=4.5),
        SiteProfile(key="monterrey", name="Monterrey (MX)", latitude=25.686,
                    longitude=-100.316, altitude_m=540, utc_offset_h=-6, temp_min_c=15,
                    temp_max_c=33, cloudiness=0.30, turbidity=4.0),
        SiteProfile(key="calama", name="Calama, Atacama (CL)", latitude=-22.456,
                    longitude=-68.924, altitude_m=2260, utc_offset_h=-4, temp_min_c=3,
                    temp_max_c=24, cloudiness=0.04, turbidity=2.2, albedo=0.3,
                    grid_freq_hz=50.0, grid_voltage_band_pct=2.5),
        SiteProfile(key="santiago", name="Santiago (CL)", latitude=-33.449,
                    longitude=-70.669, altitude_m=570, utc_offset_h=-4, temp_min_c=7,
                    temp_max_c=28, cloudiness=0.22, turbidity=3.8, grid_freq_hz=50.0),
    ]
}

DEFAULT_SITE_KEY = "bogota"
