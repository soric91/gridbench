"""Energy meter at the busbar connection point.

Sign convention (like most meters): positive active power = import from the grid
(consumption); negative = export (PV surplus). Energy counters accumulate each
direction separately.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, Field

from ..devices.catalog import MeterSpec
from .grid import GridState
from .transport import TransportConfig


class MeterConfig(BaseModel):
    id: str
    in_service: bool = True   # False = out of service: kept in the plant, not simulated
    name: str
    spec_key: str
    bus_id: str
    transport: TransportConfig
    ct_primary_a: float = Field(default=5, gt=0, le=10000)
    ct_secondary_a: float = Field(default=5, gt=0, le=5)
    pt_primary_v: float = Field(default=1, gt=0, le=40000)
    pt_secondary_v: float = Field(default=1, gt=0, le=480)

    @property
    def ct_ratio(self) -> float:
        return self.ct_primary_a / self.ct_secondary_a

    @property
    def pt_ratio(self) -> float:
        return self.pt_primary_v / self.pt_secondary_v


@dataclass
class MeterReading:
    v_ln: list[float] = field(default_factory=lambda: [0.0] * 3)
    v_ll: list[float] = field(default_factory=lambda: [0.0] * 3)
    i: list[float] = field(default_factory=lambda: [0.0] * 3)
    i_n: float = 0.0
    p: list[float] = field(default_factory=lambda: [0.0] * 3)   # W
    q: list[float] = field(default_factory=lambda: [0.0] * 3)   # var
    s: list[float] = field(default_factory=lambda: [0.0] * 3)   # VA
    pf: list[float] = field(default_factory=lambda: [1.0] * 3)
    p_total: float = 0.0
    q_total: float = 0.0
    s_total: float = 0.0
    pf_total: float = 1.0
    frequency_hz: float = 0.0
    import_kwh: float = 0.0
    export_kwh: float = 0.0
    import_kvarh: float = 0.0
    export_kvarh: float = 0.0
    tariff_import_kwh: list[float] = field(default_factory=lambda: [0.0] * 4)
    tariff_export_kwh: list[float] = field(default_factory=lambda: [0.0] * 4)
    phases: int = 3
    warnings: list[str] = field(default_factory=list)


class MeterRuntime:
    def __init__(self, cfg: MeterConfig, spec: MeterSpec, seed: int) -> None:
        self.cfg = cfg
        self.spec = spec
        self._rng = random.Random(seed)
        self.reading = MeterReading()
        base = self._rng.uniform(500, 20000)
        self.reading.import_kwh = base
        self.reading.export_kwh = base * self._rng.uniform(0.05, 0.6)
        self.reading.import_kvarh = base * 0.3
        self.reading.export_kvarh = base * 0.05
        self.reading.tariff_import_kwh = _split(self.reading.import_kwh)
        self.reading.tariff_export_kwh = _split(self.reading.export_kwh)

    def _n(self, value: float, rel: float = 0.001) -> float:
        return value * (1 + self._rng.gauss(0, rel))

    def step(self, now: datetime, dt: float, grid: GridState, p_phase_w: list[float],
             q_phase_var: list[float]) -> None:
        rd = self.reading
        n = len(grid.v_ln)
        rd.phases = n
        v_ln = [self._n(v, 0.0008) for v in grid.v_ln] + [0.0] * (3 - n)
        v_ll = [self._n(v, 0.0008) for v in grid.v_ll] + [0.0] * (3 - len(grid.v_ll))
        p = [p_phase_w[k] if grid.energized else 0.0 for k in range(n)] + [0.0] * (3 - n)
        q = [q_phase_var[k] if grid.energized else 0.0 for k in range(n)] + [0.0] * (3 - n)
        s = [math.hypot(p[k], q[k]) for k in range(3)]
        i = [self._n(s[k] / v_ln[k], 0.002) if v_ln[k] > 1 else 0.0 for k in range(3)]
        pf = [(p[k] / s[k]) if s[k] > 1 else 1.0 for k in range(3)]
        rd.v_ln, rd.v_ll, rd.p, rd.q, rd.s, rd.i, rd.pf = v_ln, v_ll, p, q, s, i, pf
        rd.i_n = _neutral_current(i) if n == 3 else (i[0] if n == 1 else abs(i[0] - i[1]))
        rd.p_total, rd.q_total = sum(p), sum(q)
        rd.s_total = math.hypot(rd.p_total, rd.q_total)
        rd.pf_total = rd.p_total / rd.s_total if rd.s_total > 1 else 1.0
        rd.frequency_hz = self._n(grid.frequency_hz, 0.00003) if grid.energized else 0.0
        self._integrate(now, dt)
        rd.warnings = self._input_warnings()

    def _integrate(self, now: datetime, dt: float) -> None:
        if dt <= 0:
            return
        rd = self.reading
        kwh = rd.p_total / 1000 * dt / 3600
        kvarh = rd.q_total / 1000 * dt / 3600
        band = min(3, now.hour // 6)
        if kwh >= 0:
            rd.import_kwh += kwh
            rd.tariff_import_kwh[band] += kwh
        else:
            rd.export_kwh += -kwh
            rd.tariff_export_kwh[band] += -kwh
        if kvarh >= 0:
            rd.import_kvarh += kvarh
        else:
            rd.export_kvarh += -kvarh

    def _input_warnings(self) -> list[str]:
        """Check measuring-input limits of the real device against the bus."""
        rd, spec, cfg = self.reading, self.spec, self.cfg
        warnings: list[str] = []
        v_sec = max(rd.v_ln) / cfg.pt_ratio
        if v_sec > spec.max_direct_v_ln * 1.1:
            hint = "configure TP" if spec.supports_pt else "medidor no admite TP"
            warnings.append(f"Tensión en entrada {v_sec:.0f} V > {spec.max_direct_v_ln:.0f} V ({hint})")
        i_sec = max(rd.i) / cfg.ct_ratio
        limit_a = spec.max_direct_a if cfg.ct_ratio == 1 else cfg.ct_secondary_a * 1.2
        if i_sec > limit_a:
            hint = "configure TC" if spec.supports_ct else "medidor no admite TC"
            warnings.append(f"Corriente en entrada {i_sec:.1f} A > {limit_a:.1f} A ({hint})")
        return warnings


def _neutral_current(i: list[float]) -> float:
    a, b, c = i
    re = a - 0.5 * b - 0.5 * c
    im = math.sqrt(3) / 2 * (b - c)
    return math.hypot(re, im)


def _split(total: float) -> list[float]:
    shares = [0.15, 0.35, 0.3, 0.2]
    return [total * s for s in shares]
