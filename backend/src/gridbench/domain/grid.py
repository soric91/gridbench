"""Busbar (barraje) model: voltage level, wiring system, grid quality, site load.

Voltage and frequency are never constant: they follow mean-reverting random walks
inside the site's grid-quality band, rise with exported power (source impedance) and
can be forced by the operator to test protections (over/under voltage, frequency).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

SQRT3 = math.sqrt(3)
MV_THRESHOLD_V = 1000.0


class ElectricalSystem(StrEnum):
    MONO_BIFILAR = "1P2W"      # fase + neutro (120 V, 240 V)
    MONO_TRIFILAR = "1P3W"     # 2 fases + neutro, 120/240 V (split-phase)
    TRI_TRIFILAR = "3P3W"      # 3 fases sin neutro (delta / MT)
    TRI_TETRAFILAR = "3P4W"    # 3 fases + neutro (estrella)
    MONOFILAR = "SWER"         # 1 conductor MT con retorno por tierra


SYSTEM_LABELS = {
    ElectricalSystem.MONO_BIFILAR: "Monofásico bifilar (F+N)",
    ElectricalSystem.MONO_TRIFILAR: "Monofásico trifilar (2F+N, split-phase)",
    ElectricalSystem.TRI_TRIFILAR: "Trifásico trifilar (3F)",
    ElectricalSystem.TRI_TETRAFILAR: "Trifásico tetrafilar (3F+N)",
    ElectricalSystem.MONOFILAR: "Monofilar MRT/SWER (MT)",
}

# Presets offered in the UI (any value is accepted). `v` = system voltage:
# L-L for 3P, 1P3W and SWER (system it derives from); L-N for 1P2W.
VOLTAGE_PRESETS = [
    {"v": 13200, "systems": ["3P3W", "3P4W", "SWER"], "label": "13,2 kV MT"},
    {"v": 800, "systems": ["3P3W"], "label": "800 V (planta utility)"},
    {"v": 480, "systems": ["3P4W", "3P3W"], "label": "480/277 V"},
    {"v": 240, "systems": ["1P3W", "1P2W", "3P3W"], "label": "240 V / 120-240 V"},
    {"v": 208, "systems": ["3P4W"], "label": "208/120 V"},
    {"v": 120, "systems": ["1P2W"], "label": "120 V"},
    {"v": 110, "systems": ["1P2W"], "label": "110 V"},
]


def phase_count(system: ElectricalSystem) -> int:
    return {"1P2W": 1, "1P3W": 2, "SWER": 1}.get(system.value, 3)


def phase_to_neutral(system: ElectricalSystem, nominal_v: float) -> float:
    if system == ElectricalSystem.MONO_BIFILAR:
        return nominal_v
    if system == ElectricalSystem.MONO_TRIFILAR:
        return nominal_v / 2
    return nominal_v / SQRT3


class LoadProfile(StrEnum):
    RESIDENTIAL = "residencial"
    COMMERCIAL = "comercial"
    INDUSTRIAL = "industrial"
    CONSTANT = "constante"


_PROFILE_SHAPES: dict[str, list[float]] = {
    "residencial": [0.35, 0.3, 0.28, 0.28, 0.3, 0.4, 0.6, 0.65, 0.5, 0.45, 0.45, 0.5,
                    0.55, 0.5, 0.45, 0.45, 0.55, 0.75, 0.95, 1.0, 0.95, 0.8, 0.6, 0.45],
    "comercial": [0.25, 0.22, 0.22, 0.22, 0.25, 0.3, 0.5, 0.75, 0.92, 1.0, 1.0, 1.0,
                  0.95, 1.0, 1.0, 0.98, 0.92, 0.8, 0.6, 0.45, 0.38, 0.32, 0.28, 0.26],
    "industrial": [0.7, 0.68, 0.68, 0.68, 0.7, 0.75, 0.9, 1.0, 1.0, 1.0, 0.98, 0.95,
                   0.85, 0.95, 1.0, 1.0, 0.98, 0.95, 0.85, 0.8, 0.78, 0.75, 0.72, 0.7],
    "constante": [1.0] * 24,
}


class SiteLoadConfig(BaseModel):
    peak_kw: float = Field(default=0.0, ge=0)
    power_factor: float = Field(default=0.92, ge=0.5, le=1.0)
    profile: LoadProfile = LoadProfile.COMMERCIAL
    imbalance_pct: float = Field(default=4.0, ge=0, le=30)


class BusConfig(BaseModel):
    id: str
    in_service: bool = True   # False = out of service: kept in the plant, not simulated
    name: str
    nominal_v: float = Field(gt=0, le=36000)
    system: ElectricalSystem
    frequency_hz: float | None = Field(default=None, description="None = frecuencia del sitio")
    short_circuit_mva: float | None = Field(default=None, gt=0)
    load: SiteLoadConfig = Field(default_factory=SiteLoadConfig)
    energized: bool = False
    voltage_override_pct: float | None = Field(default=None, ge=0, le=150)
    frequency_offset_hz: float = Field(default=0.0, ge=-5, le=5)

    @property
    def is_mv(self) -> bool:
        return self.nominal_v > MV_THRESHOLD_V

    def default_short_circuit_mva(self) -> float:
        if self.short_circuit_mva:
            return self.short_circuit_mva
        return 250.0 if self.is_mv else max(0.5, self.nominal_v / 480 * 8.0)


@dataclass(frozen=True)
class GridState:
    """What the busbar publishes on the energy link every tick."""

    bus_id: str
    energized: bool
    system: ElectricalSystem
    nominal_v: float
    v_ln: tuple[float, ...]
    v_ll: tuple[float, ...]
    frequency_hz: float
    v_pu: float

    def to_message(self) -> dict:
        return {
            "type": "grid.state", "bus": self.bus_id, "energized": self.energized,
            "system": self.system.value, "nominal_v": self.nominal_v,
            "v_ln": [round(v, 2) for v in self.v_ln], "v_ll": [round(v, 2) for v in self.v_ll],
            "frequency_hz": round(self.frequency_hz, 3), "v_pu": round(self.v_pu, 4),
        }


@dataclass
class BusDynamics:
    """Mean-reverting wander of voltage, frequency and phase imbalance."""

    rng: random.Random
    v_dev: float = 0.0
    f_dev: float = 0.0
    phase_bias: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    load_noise: float = 0.0

    def step(self, dt: float, band_pct: float, f_sigma: float) -> None:
        if dt <= 0:
            return
        self.v_dev = _ou(self.rng, self.v_dev, dt, tau=240.0, sigma=band_pct / 100 / 2)
        self.f_dev = _ou(self.rng, self.f_dev, dt, tau=20.0, sigma=f_sigma)
        self.load_noise = _ou(self.rng, self.load_noise, dt, tau=90.0, sigma=0.04)
        self.phase_bias = [_ou(self.rng, b, dt, tau=600.0, sigma=0.004) for b in self.phase_bias]


def _ou(rng: random.Random, x: float, dt: float, tau: float, sigma: float) -> float:
    """Exact Ornstein-Uhlenbeck update: stationary std = sigma, any dt."""
    a = math.exp(-dt / tau)
    return x * a + sigma * math.sqrt(1 - a * a) * rng.gauss(0, 1)


def load_power_kw(cfg: SiteLoadConfig, now: datetime, noise: float) -> tuple[float, float]:
    if cfg.peak_kw <= 0:
        return 0.0, 0.0
    shape = _PROFILE_SHAPES[cfg.profile.value]
    h = now.hour + now.minute / 60
    i0 = int(h) % 24
    frac = h - int(h)
    factor = shape[i0] * (1 - frac) + shape[(i0 + 1) % 24] * frac
    p = max(0.0, cfg.peak_kw * factor * (1 + noise))
    q = p * math.tan(math.acos(cfg.power_factor))
    return p, q


def build_grid_state(cfg: BusConfig, dyn: BusDynamics, site_freq: float,
                     net_export_kw: float, energized: bool | None = None) -> GridState:
    n = phase_count(cfg.system)
    if not (cfg.energized if energized is None else energized):
        zeros = tuple(0.0 for _ in range(n))
        return GridState(cfg.id, False, cfg.system, cfg.nominal_v, zeros, zeros, 0.0, 0.0)
    rise_pu = net_export_kw / 1000.0 / cfg.default_short_circuit_mva() * (0.2 if cfg.is_mv else 0.55)
    if cfg.voltage_override_pct is not None:
        v_pu = cfg.voltage_override_pct / 100 + rise_pu
    else:
        v_pu = 1.0 + dyn.v_dev + rise_pu
    freq = (cfg.frequency_hz or site_freq) + dyn.f_dev + cfg.frequency_offset_hz
    return grid_state_at(cfg, dyn, v_pu, freq)


def grid_state_at(cfg: BusConfig, dyn: BusDynamics, v_pu: float, freq: float) -> GridState:
    """Energized busbar at a given voltage (pu) and frequency — e.g. fed by a transformer."""
    n = phase_count(cfg.system)
    v_ln_nom = phase_to_neutral(cfg.system, cfg.nominal_v)
    v_ln = tuple(v_ln_nom * v_pu * (1 + dyn.phase_bias[i]) for i in range(n))
    v_ll = _line_voltages(cfg.system, v_ln, cfg.nominal_v * v_pu)
    return GridState(cfg.id, True, cfg.system, cfg.nominal_v, v_ln, v_ll, freq, v_pu)


def _line_voltages(system: ElectricalSystem, v_ln: tuple[float, ...], v_sys: float) -> tuple[float, ...]:
    if system in (ElectricalSystem.TRI_TETRAFILAR, ElectricalSystem.TRI_TRIFILAR):
        a, b, c = v_ln
        # Phasors 120° apart: |Va - Vb| = sqrt(a² + b² + ab)
        return (math.sqrt(a * a + b * b + a * b), math.sqrt(b * b + c * c + b * c),
                math.sqrt(c * c + a * a + c * a))
    if system == ElectricalSystem.MONO_TRIFILAR:
        return (v_ln[0] + v_ln[1],)
    if system == ElectricalSystem.MONOFILAR:
        return (v_sys,)
    return (v_ln[0],)
