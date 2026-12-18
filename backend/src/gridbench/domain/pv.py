"""PV modules (datasheet STC values) and string/MPPT electrical model."""

from __future__ import annotations

import math
from dataclasses import dataclass

from pydantic import BaseModel, Field

from .solar import cell_temperature


class PvModuleSpec(BaseModel):
    key: str
    brand: str
    model: str
    pmax_w: float
    vmp_v: float
    imp_a: float
    voc_v: float
    isc_a: float
    gamma_pmax_pct: float = Field(description="%/°C")
    beta_voc_pct: float = Field(description="%/°C")
    alpha_isc_pct: float = Field(description="%/°C")
    noct_c: float = 45.0


# STC datasheet values of common modules in LATAM projects (aproximados — VERIFICAR
# contra la ficha de la revisión exacta del módulo).
PV_MODULES: dict[str, PvModuleSpec] = {
    m.key: m
    for m in [
        PvModuleSpec(key="jinko_580", brand="Jinko", model="Tiger Neo JKM580N-72HL4-V",
                     pmax_w=580, vmp_v=43.11, imp_a=13.45, voc_v=51.92, isc_a=14.20,
                     gamma_pmax_pct=-0.29, beta_voc_pct=-0.25, alpha_isc_pct=0.045, noct_c=45),
        PvModuleSpec(key="longi_580", brand="LONGi", model="Hi-MO 6 LR5-72HTH-580M",
                     pmax_w=580, vmp_v=42.95, imp_a=13.51, voc_v=51.65, isc_a=14.31,
                     gamma_pmax_pct=-0.29, beta_voc_pct=-0.23, alpha_isc_pct=0.05, noct_c=45),
        PvModuleSpec(key="trina_670", brand="Trina", model="Vertex TSM-670DE21",
                     pmax_w=670, vmp_v=38.2, imp_a=17.54, voc_v=46.1, isc_a=18.62,
                     gamma_pmax_pct=-0.34, beta_voc_pct=-0.25, alpha_isc_pct=0.04, noct_c=43),
        PvModuleSpec(key="canadian_665", brand="Canadian Solar", model="HiKu7 CS7N-665MS",
                     pmax_w=665, vmp_v=38.5, imp_a=17.28, voc_v=45.6, isc_a=18.51,
                     gamma_pmax_pct=-0.34, beta_voc_pct=-0.26, alpha_isc_pct=0.05, noct_c=41),
        PvModuleSpec(key="ja_550", brand="JA Solar", model="JAM72S30-550/MR",
                     pmax_w=550, vmp_v=41.96, imp_a=13.11, voc_v=49.90, isc_a=14.00,
                     gamma_pmax_pct=-0.35, beta_voc_pct=-0.275, alpha_isc_pct=0.045, noct_c=45),
        PvModuleSpec(key="canadian_410", brand="Canadian Solar", model="HiKu6 CS6R-410MS",
                     pmax_w=410, vmp_v=31.0, imp_a=13.23, voc_v=37.0, isc_a=13.91,
                     gamma_pmax_pct=-0.34, beta_voc_pct=-0.26, alpha_isc_pct=0.05, noct_c=42),
    ]
}


class MpptConfig(BaseModel):
    """One MPPT input: `strings` in parallel, each of `modules_per_string` in series."""

    modules_per_string: int = Field(ge=1, le=40)
    strings: int = Field(ge=0, le=400)
    module_key: str = "jinko_580"
    tilt_deg: float = Field(default=10, ge=0, le=90)
    azimuth_deg: float = Field(default=180, ge=0, lt=360)
    loss_pct: float = Field(default=3.0, ge=0, le=30, description="Soiling + mismatch + DC wiring")


@dataclass(frozen=True)
class StringOperatingPoint:
    vmp: float
    imp: float
    voc: float
    isc: float
    cell_temp_c: float

    @property
    def pmp(self) -> float:
        return self.vmp * self.imp


def operating_point(cfg: MpptConfig, module: PvModuleSpec, poa: float,
                    ambient_c: float) -> StringOperatingPoint:
    """Maximum power point of one MPPT array at irradiance `poa` (W/m²)."""
    tc = cell_temperature(ambient_c, poa, module.noct_c)
    dt = tc - 25.0
    if poa <= 1.0 or cfg.strings == 0:
        # Night: open-circuit voltage decays to near zero.
        voc_dark = module.voc_v * cfg.modules_per_string * min(1.0, poa / 5.0) * 0.9
        return StringOperatingPoint(0.0, 0.0, voc_dark, 0.0, tc)
    g = poa / 1000.0
    # Voltage falls logarithmically at low light (thermal voltage of the series cells).
    log_term = 1 + 0.035 * math.log(max(g, 0.02))
    voc = module.voc_v * (1 + module.beta_voc_pct / 100 * dt) * log_term
    vmp = module.vmp_v * (1 + module.beta_voc_pct / 100 * dt) * log_term
    isc = module.isc_a * g * (1 + module.alpha_isc_pct / 100 * dt)
    imp = module.imp_a * g * (1 + module.alpha_isc_pct / 100 * dt)
    derate = 1 - cfg.loss_pct / 100
    n = cfg.modules_per_string
    return StringOperatingPoint(
        vmp=max(0.0, vmp * n),
        imp=max(0.0, imp * cfg.strings * derate),
        voc=max(0.0, voc * n),
        isc=max(0.0, isc * cfg.strings),
        cell_temp_c=tc,
    )


def array_stc_power_w(mppts: list[MpptConfig]) -> float:
    total = 0.0
    for cfg in mppts:
        module = PV_MODULES.get(cfg.module_key)
        if module:
            total += module.pmax_w * cfg.modules_per_string * cfg.strings
    return total
