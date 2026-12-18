"""MV/LV distribution transformer between two busbars (no communication of its own).

References (simuladores/docs/INVESTIGACION_MANIOBRA_TRAFOS.md):
  - Siemens Colombia, oil, ≤15 kV series, NTC 819: Dyn5, 60 Hz, 13 200 / 11 400 V primary,
    secondaries 214/124, 226/130, 228/132, 456/263, 460/266 V; off-load taps +1/−3 × 2.5 %
    (15–225 kVA pole) and ±2 × 2.5 % (630–2500 kVA).
  - Eaton Envirotran Solar (PV step-up, bidirectional): 45–12 000 kVA, 2.4–46 kV MV.
Short-circuit impedance: the datasheets refer to NTC 819 (not public). Used: IEC 60076-5
minimum values (≤630 kVA 4 %, ≤1250 kVA 5 %, ≤2500 kVA 6 %) — VERIFICAR against the
nameplate. Load/no-load losses are not published in the datasheets: not modelled.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, Field

from .thermal_monitor import Nt935Config

TAP_STEP = 0.025
X_OVER_R = 5.0  # typical distribution transformer (VERIFICAR per nameplate)


class TransformerSpec(BaseModel):
    key: str
    brand: str
    model: str
    kind: str
    ratings_kva: list[float]
    hv_options_v: list[float]
    lv_options_v: list[float]          # line-to-line
    vector_group: str
    taps_min: int                      # positions of 2.5 % on the HV winding
    taps_max: int
    notes: str = ""
    source: str = ""


def iec_min_impedance_pct(kva: float) -> float:
    """IEC 60076-5 table 1, minimum short-circuit impedance."""
    if kva <= 630:
        return 4.0
    if kva <= 1250:
        return 5.0
    return 6.0


_TRANSFORMERS = [
    TransformerSpec(
        key="siemens_co_ntc819_pole", brand="Siemens (Colombia)",
        model="Trafo trifásico de poste 15–225 kVA, serie ≤15 kV", kind="Aceite, ONAN",
        ratings_kva=[15, 30, 45, 75, 112.5, 150, 225], hv_options_v=[13200, 11400],
        lv_options_v=[214, 226, 228, 456], vector_group="Dyn5", taps_min=-3, taps_max=1,
        notes="NTC 819, eficiencia columna D. Taps +1/−3 × 2,5 % en AT, sin carga.",
        source="Siemens ptf-sdt-co-3f-poste-15kva-225kva-s-15kv"),
    TransformerSpec(
        key="siemens_co_ntc819_pad", brand="Siemens (Colombia)",
        model="Trafo trifásico pedestal / subestación 630–2500 kVA, serie ≤15 kV",
        kind="Aceite, ONAN", ratings_kva=[630, 800, 1000, 1250, 1600, 2000, 2500],
        hv_options_v=[13200, 11400], lv_options_v=[214, 228, 460], vector_group="Dyn5",
        taps_min=-2, taps_max=2,
        notes="NTC 819, eficiencia columna D. Taps ±2 × 2,5 % en AT, sin carga.",
        source="Siemens ptf-mdt-co-3f-630kva-2000kva-s15kv"),
    TransformerSpec(
        key="eaton_envirotran_solar", brand="Eaton", model="Envirotran Solar (elevador FV)",
        kind="Pedestal, aceite vegetal, bidireccional",
        ratings_kva=[500, 750, 1000, 1500, 2000, 2500, 3000, 3750, 4000, 5000],
        hv_options_v=[13200, 13800, 34500], lv_options_v=[480, 600, 630, 660, 690, 800],
        vector_group="Dyn1 (VERIFICAR)", taps_min=-2, taps_max=2,
        notes="Para inversores de 480–800 V CA. Rango de catálogo 45–12 000 kVA, MT 2,4–46 kV; "
              "tensiones exactas se especifican por pedido (VERIFICAR).",
        source="Eaton Envirotran Solar three-phase pad-mounted transformer"),
]
TRANSFORMERS: dict[str, TransformerSpec] = {t.key: t for t in _TRANSFORMERS}


class TransformerConfig(BaseModel):
    id: str
    in_service: bool = True   # False = out of service: kept in the plant, not simulated
    name: str
    spec_key: str
    kva: float = Field(gt=0, le=12000)
    hv_bus_id: str
    lv_bus_id: str
    tap: int = Field(default=0, ge=-4, le=4)
    z_pct: float | None = Field(default=None, gt=0, le=20)   # None = IEC 60076-5 minimum
    monitor: Nt935Config | None = None                       # Tecsystem NT935 AD (Modbus RTU)

    @property
    def impedance_pct(self) -> float:
        return self.z_pct if self.z_pct is not None else iec_min_impedance_pct(self.kva)


def lv_voltage_pu(cfg: TransformerConfig, hv_pu: float, p_kw: float, q_kvar: float) -> float:
    """LV voltage (pu of LV nominal) seen through the transformer.

    p/q: power drawn by the LV bus from the transformer (negative = PV export).
    A + tap adds turns on the HV winding: the LV voltage goes down 2.5 % per step.
    Drop ≈ r·P + x·Q (pu on the rating) with z split by X/R.
    """
    z = cfg.impedance_pct / 100
    r = z / math.sqrt(1 + X_OVER_R ** 2)
    x = r * X_OVER_R
    drop = (r * p_kw + x * q_kvar) / cfg.kva
    return hv_pu / (1 + cfg.tap * TAP_STEP) - drop


def loading_pct(cfg: TransformerConfig, p_kw: float, q_kvar: float) -> float:
    return math.hypot(p_kw, q_kvar) / cfg.kva * 100
