"""EmsiTech (Emsi Technologies Colombia) P2000-D / P2000-T — "MODBUS B2000 OBIS" map.

Source: vendor document "MODBUS B2000 OBIS.doc" (Tables A1-A7, 2010) supplied by the user.
B2000 is the OEM model (Microstar / Bluestar group) sold in Colombia as P2000-D.
The document gives register addresses in hex (DL/T 645-style "ID code" DI1 DI0), the OBIS
code of each quantity and the data type (float / integer). It does NOT state the function
code, word order, units or serial defaults. Assumed here (every point flagged VERIFICAR):
  - holding registers, FC03; address = ID code read as hex (0x8010 = 32784)
  - float32 IEEE-754, high word first (ABCD)
  - energy kWh / kvarh; demand kW / kvar; V, A, kW, kvar, kVA (DL/T 645 convention)
  - max/min table (A7): one u16 per value, scaled ×0.1 V, ×0.01 A, ×0.001 kW, ×0.01 Hz
The real-time table (A3) has no frequency register; frequency only appears in A7.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ...domain.meter import MeterReading, MeterRuntime
from ..registers import Point, RegisterMap
from .base import DeviceProfile

DEMAND_PERIOD_S = 15 * 60
H = "hr"
TIME_LABELS = ("yyyy", "mm", "dd", "hh", "min", "ss")


def _f(addr: int, name: str, unit: str, desc: str, obis: str = "") -> Point:
    text = f"{desc} [{obis}]" if obis else desc
    return Point(name, H, addr, "f32", 1, unit, "r", text, 0, False, True)


def _u(addr: int, name: str, desc: str, gain: float = 1, unit: str = "") -> Point:
    return Point(name, H, addr, "u16", gain, unit, "r", desc, 0, False, True)


# (name, unit, OBIS C, offset from period base)
_ENERGY_KINDS = (("imp_p", "kWh", 1, 0x0000), ("exp_p", "kWh", 2, 0x0010),
                 ("imp_q", "kvarh", 3, 0x0100), ("exp_q", "kvarh", 4, 0x0110))
# (name suffix, label, OBIS F, base address)
_PERIODS = (("", "(current)", "", 0x8010), ("_m1", "(last month)", "*1", 0x8410),
            ("_m2", "(two months ago)", "*2", 0x8810))
_DEMANDS = (("dem_imp_p", "kW", 1, 0x0000), ("dem_exp_p", "kW", 2, 0x0010),
            ("dem_imp_q", "kvar", 3, 0x0100), ("dem_exp_q", "kvar", 4, 0x0110))
# max/min quantities in document order: (key, gain, unit)
_EXTREMES = (("va", 10, "V"), ("vb", 10, "V"), ("vc", 10, "V"), ("ia", 100, "A"),
             ("ib", 100, "A"), ("ic", 100, "A"), ("p", 1000, "kW"), ("q", 1000, "kvar"),
             ("s", 1000, "kVA"), ("pf", 1000, ""), ("f", 100, "Hz"))


def _energy_points() -> list[Point]:
    pts: list[Point] = []
    for suffix, period, obis_f, base in _PERIODS:
        for kind, unit, c, off in _ENERGY_KINDS:
            pts.append(_f(base + off, f"{kind}{suffix}_total", unit, f"{period} total {kind}",
                          f"1-1:{c}.8.0{obis_f}"))
            pts += [_f(base + off + 2 * r, f"{kind}{suffix}_t{r}", unit,
                       f"{period} rate-{r} {kind}", f"1-1:{c}.8.{r}{obis_f}") for r in range(1, 5)]
    return pts


def _demand_points() -> list[Point]:
    pts: list[Point] = []
    for kind, unit, c, off in _DEMANDS:
        pts.append(_f(0x9010 + off, f"{kind}_total", unit, f"Max demand total {kind}",
                      f"1-1:{c}.6.0"))
        pts += [_f(0x9010 + off + 2 * r, f"{kind}_t{r}", unit, f"Max demand rate-{r} {kind}",
                   f"1-1:{c}.6.{r}") for r in range(1, 5)]
    for base, name in ((0xA000, "dem_imp_p_total"), (0xA005, "dem_imp_p_t1")):
        pts += [_u(base + k, f"{name}_{lab}", f"{name} time ({lab.upper()})")
                for k, lab in enumerate(TIME_LABELS[:5])]
    return pts


def _realtime_points() -> list[Point]:
    pts: list[Point] = []
    for k, ph in enumerate("abc"):
        up = ph.upper()
        pts += [_f(0xA612 + 2 * k, f"v{ph}", "V", f"Phase {up} voltage", f"1-1:{32 + 20 * k}.7.0"),
                _f(0xA622 + 2 * k, f"i{ph}", "A", f"Phase {up} current", f"1-1:{31 + 20 * k}.7.0"),
                _f(0xA632 + 2 * k, f"p{ph}", "kW", f"Phase {up} active power",
                   f"1-1:{21 + 20 * k}.7.0"),
                _f(0xA642 + 2 * k, f"q{ph}", "kvar", f"Phase {up} reactive power",
                   f"1-1:{23 + 20 * k}.7.0"),
                _f(0xA652 + 2 * k, f"pf{ph}", "", f"Phase {up} power factor",
                   f"1-1:{33 + 20 * k}.7.0")]
    pts += [_f(0xA630, "p_total", "kW", "Total active power (− = export)", "1-1:1.7.0"),
            _f(0xA640, "q_total", "kvar", "Total reactive power", "1-1:3.7.0"),
            _f(0xA650, "pf_total", "", "Total power factor", "1-1:13.7.0"),
            _f(0xA660, "s_total", "kVA", "Total apparent power", "1-1:9.7.0")]
    return pts


def _clock_and_extreme_points() -> list[Point]:
    pts = [_u(0x1040 + k, f"clock_{lab}", f"Clock ({lab.upper()})")
           for k, lab in enumerate(TIME_LABELS)]
    for prefix, base in (("max", 0x1115), ("min", 0x11C4)):
        for k, (q, gain, unit) in enumerate(_EXTREMES):
            addr = base + 7 * k
            pts.append(_u(addr, f"{prefix}_{q}", f"{prefix.title()} {q.upper()}", gain, unit))
            pts += [_u(addr + 1 + j, f"{prefix}_{q}_{lab}", f"{prefix} {q} time ({lab.upper()})")
                    for j, lab in enumerate(TIME_LABELS)]
    return pts


def read_blocks() -> list[tuple[int, int]]:
    """Memory blocks of the B2000: a read must stay inside one of them (no cross-block
    reads, at most the block length). One block per document "Num" group."""
    blocks: list[tuple[int, int]] = []
    for _, _, _, base in _PERIODS:  # A1: 10 registers (total + rates 1-4) per quantity
        blocks += [(base + off, base + off + 9) for _, _, _, off in _ENERGY_KINDS]
    blocks += [(0x9010 + off, 0x9010 + off + 9) for _, _, _, off in _DEMANDS]  # A2
    blocks += [(0xA000, 0xA004), (0xA005, 0xA009)]  # A4 demand time
    blocks += [(0xA612, 0xA617), (0xA622, 0xA627), (0xA630, 0xA637), (0xA640, 0xA647),
               (0xA650, 0xA657), (0xA660, 0xA661)]  # A3 real time
    blocks.append((0x1040, 0x1045))  # A6 clock
    for base in (0x1115, 0x11C4):  # A7: value + 6 time registers per quantity
        blocks += [(base + 7 * k, base + 7 * k + 6) for k in range(len(_EXTREMES))]
    return blocks


def build_map() -> RegisterMap:
    pts = _energy_points() + _demand_points() + _realtime_points() + _clock_and_extreme_points()
    fill = [(H, 0x1040, 0x1045), (H, 0x1115, 0x1210), (H, 0x9010, 0x9029), (H, 0x9110, 0x9129),
            (H, 0xA000, 0xA009), (H, 0xA612, 0xA661)]
    for _, _, _, base in _PERIODS:
        fill += [(H, base, base + 0x19), (H, base + 0x100, base + 0x119)]
    return RegisterMap(pts, fill=fill)


@dataclass
class _Extreme:
    value: float
    at: datetime


@dataclass
class _History:
    """Month-end snapshots, max demand and max/min trackers kept by the meter."""

    month: tuple[int, int] | None = None
    snapshots: list[dict[str, float]] = field(default_factory=list)
    block_start: datetime | None = None
    block_energy: dict[str, float] = field(default_factory=dict)
    demand: dict[str, _Extreme] = field(default_factory=dict)
    extremes: dict[str, tuple[_Extreme, _Extreme]] = field(default_factory=dict)


def _time_values(prefix: str, at: datetime | None, labels=TIME_LABELS) -> dict[str, int]:
    parts = (at.year, at.month, at.day, at.hour, at.minute, at.second) if at else (0,) * 6
    return {f"{prefix}_{lab}": parts[k] for k, lab in enumerate(labels)}


class EmsiTechB2000Profile(DeviceProfile):
    key = "emsitech_b2000"
    label = "EmsiTech P2000 / B2000 Modbus (holding float32, OBIS) — VERIFICAR"

    def __init__(self, device_id: str, unit_id: int) -> None:
        super().__init__(build_map())
        self.read_blocks = {H: read_blocks()}
        self.unit_id = unit_id
        self._h = _History()

    def values(self, rt: MeterRuntime, now: datetime) -> dict:
        rd = rt.reading
        energy = self._energy(rd)
        self._roll_month(energy, now)
        self._track_demand(energy, now)
        self._track_extremes(rd, now)
        v: dict = {}
        for suffix, snap in (("", energy), ("_m1", self._h.snapshots[0]),
                             ("_m2", self._h.snapshots[1])):
            v.update({k.replace("@", suffix): val for k, val in snap.items()})
        v.update(self._demand_values())
        v.update(self._instant(rd))
        v.update(_time_values("clock", now))
        v.update(self._extreme_values())
        return v

    # ------------------------------------------------------------------ energy
    @staticmethod
    def _energy(rd: MeterReading) -> dict[str, float]:
        """Current registers; '@' is replaced by the period suffix ('' / _m1 / _m2)."""
        imp_share = [t / rd.import_kwh if rd.import_kwh > 0 else 0.25 for t in rd.tariff_import_kwh]
        exp_share = [t / rd.export_kwh if rd.export_kwh > 0 else 0.25 for t in rd.tariff_export_kwh]
        e = {"imp_p@_total": rd.import_kwh, "exp_p@_total": rd.export_kwh,
             "imp_q@_total": rd.import_kvarh, "exp_q@_total": rd.export_kvarh}
        for r in range(4):
            e[f"imp_p@_t{r + 1}"] = rd.tariff_import_kwh[r]
            e[f"exp_p@_t{r + 1}"] = rd.tariff_export_kwh[r]
            e[f"imp_q@_t{r + 1}"] = rd.import_kvarh * imp_share[r]
            e[f"exp_q@_t{r + 1}"] = rd.export_kvarh * exp_share[r]
        return e

    def _roll_month(self, energy: dict[str, float], now: datetime) -> None:
        h, month = self._h, (now.year, now.month)
        if h.month is None:
            # Plausible history: previous month-ends ~6 % and ~12 % below the live register.
            h.snapshots = [{k: x * 0.94 for k, x in energy.items()},
                           {k: x * 0.88 for k, x in energy.items()}]
        elif month != h.month:
            h.snapshots = [dict(energy), h.snapshots[0]]
            h.demand.clear()
            h.extremes.clear()
        h.month = month

    # ------------------------------------------------------------------ demand
    def _track_demand(self, energy: dict[str, float], now: datetime) -> None:
        """Block demand: energy in each 15-min block / block hours; keep the monthly max."""
        h = self._h
        if h.block_start is None or now < h.block_start:
            h.block_start, h.block_energy = now, dict(energy)
            return
        elapsed = (now - h.block_start).total_seconds()
        if elapsed < DEMAND_PERIOD_S:
            return
        band = min(3, h.block_start.hour // 6) + 1
        for dem, _, _, _ in _DEMANDS:
            src = dem.removeprefix("dem_") + "@_total"
            kw = (energy[src] - h.block_energy[src]) / (elapsed / 3600)
            for name in (f"{dem}_total", f"{dem}_t{band}"):
                if name not in h.demand or kw > h.demand[name].value:
                    h.demand[name] = _Extreme(kw, h.block_start)
        h.block_start, h.block_energy = now, dict(energy)

    def _demand_values(self) -> dict[str, float]:
        v: dict[str, float] = {}
        for dem, _, _, _ in _DEMANDS:
            for scope in ("total", "t1", "t2", "t3", "t4"):
                ex = self._h.demand.get(f"{dem}_{scope}")
                v[f"{dem}_{scope}"] = ex.value if ex else 0.0
        for name in ("dem_imp_p_total", "dem_imp_p_t1"):
            ex = self._h.demand.get(name)
            v.update(_time_values(name, ex.at if ex else None, TIME_LABELS[:5]))
        return v

    # ------------------------------------------------------------------ instant + extremes
    @staticmethod
    def _instant(rd: MeterReading) -> dict[str, float]:
        v = {"p_total": rd.p_total / 1000, "q_total": rd.q_total / 1000,
             "s_total": rd.s_total / 1000, "pf_total": rd.pf_total}
        for k, ph in enumerate("abc"):
            v.update({f"v{ph}": rd.v_ln[k], f"i{ph}": rd.i[k], f"p{ph}": rd.p[k] / 1000,
                      f"q{ph}": rd.q[k] / 1000, f"pf{ph}": rd.pf[k]})
        return v

    def _track_extremes(self, rd: MeterReading, now: datetime) -> None:
        if rd.frequency_hz <= 0:  # de-energized: the meter keeps its last extremes
            return
        # u16 registers cannot carry sign: powers tracked as magnitude
        sample = {"va": rd.v_ln[0], "vb": rd.v_ln[1], "vc": rd.v_ln[2], "ia": rd.i[0],
                  "ib": rd.i[1], "ic": rd.i[2], "p": abs(rd.p_total) / 1000,
                  "q": abs(rd.q_total) / 1000, "s": rd.s_total / 1000, "pf": abs(rd.pf_total),
                  "f": rd.frequency_hz}
        for q, x in sample.items():
            hi, lo = self._h.extremes.get(q, (_Extreme(x, now), _Extreme(x, now)))
            self._h.extremes[q] = (_Extreme(x, now) if x > hi.value else hi,
                                   _Extreme(x, now) if x < lo.value else lo)

    def _extreme_values(self) -> dict[str, float]:
        v: dict[str, float] = {}
        for q, _, _ in _EXTREMES:
            hi, lo = self._h.extremes.get(q, (None, None))
            for prefix, ex in (("max", hi), ("min", lo)):
                v[f"{prefix}_{q}"] = ex.value if ex else 0.0
                v.update(_time_values(f"{prefix}_{q}", ex.at if ex else None))
        return v
