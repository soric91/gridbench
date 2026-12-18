"""How an inverter attaches to a busbar: direct, or through an MV/LV transformer.

Rules (user decision): an MV bus (> 1 kV) feeds each inverter through an automatic
step-up transformer sized for it, so the inverter sees its own nominal voltage scaled
by the bus per-unit value. On LV buses there is no transformer: a wrong voltage level
or a missing phase/neutral shows up as a grid fault in the inverter, like in the field.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..devices.catalog import InverterSpec
from .grid import BusConfig, ElectricalSystem, GridState, phase_to_neutral

TRAFO_NO_LOAD_LOSS = 0.0025   # fraction of kVA
TRAFO_LOAD_LOSS = 0.010       # fraction of kVA at rated load
STANDARD_KVA = [15, 30, 45, 75, 112.5, 150, 225, 300, 400, 500, 630, 800, 1000, 1250, 1600]


@dataclass(frozen=True)
class Connection:
    mode: str                 # "direct" | "transformer"
    terminal: str             # "LL3" three-phase, "LN" or "LL" single-phase
    terminal_nominal_v: float  # what the inverter would see at 1.0 pu
    ratio: float               # bus-side volts per inverter-side volt
    trafo_kva: float
    phase_index: int | None    # single-phase inverters: phase they sit on
    problem: str | None        # wiring incompatibility → permanent grid fault

    def terminal_voltages(self, grid: GridState) -> list[float]:
        if not grid.energized:
            return [0.0] * (3 if self.terminal == "LL3" else 1)
        if self.mode == "transformer":
            return [self.terminal_nominal_v * grid.v_pu] * (3 if self.terminal == "LL3" else 1)
        if self.terminal == "LL3":
            return list(grid.v_ll) if len(grid.v_ll) == 3 else [grid.v_ll[0]] * 3
        idx = self.phase_index or 0
        if self.terminal == "LN":
            return [grid.v_ln[min(idx, len(grid.v_ln) - 1)]]
        return [grid.v_ll[min(idx, len(grid.v_ll) - 1)]]

    def transformer_loss_kw(self, s_kva: float) -> float:
        if self.mode != "transformer":
            return 0.0
        load = s_kva / self.trafo_kva
        return self.trafo_kva * (TRAFO_NO_LOAD_LOSS + TRAFO_LOAD_LOSS * load * load)


def evaluate(spec: InverterSpec, bus: BusConfig, phase_slot: int) -> Connection:
    if bus.is_mv:
        return _via_transformer(spec, bus, phase_slot)
    if spec.ac_phases == 3:
        return _three_phase_direct(spec, bus)
    return _single_phase_direct(spec, bus, phase_slot)


def _via_transformer(spec: InverterSpec, bus: BusConfig, phase_slot: int) -> Connection:
    kva = next((k for k in STANDARD_KVA if k >= spec.max_kva * 1.05), STANDARD_KVA[-1])
    problem = None
    if spec.ac_phases == 3 and bus.system == ElectricalSystem.MONOFILAR:
        problem = "Inversor trifásico en red monofilar MRT: falta de fases"
    terminal = "LL3" if spec.ac_phases == 3 else "LN"
    return Connection("transformer", terminal, spec.ac_nominal_v,
                      bus.nominal_v / spec.ac_nominal_v, kva,
                      None if spec.ac_phases == 3 else phase_slot % _phases(bus), problem)


def _three_phase_direct(spec: InverterSpec, bus: BusConfig) -> Connection:
    problem = None
    if bus.system not in (ElectricalSystem.TRI_TETRAFILAR, ElectricalSystem.TRI_TRIFILAR):
        problem = f"Inversor trifásico en barraje {bus.system.value}: falta de fase"
    elif spec.neutral_required and bus.system == ElectricalSystem.TRI_TRIFILAR:
        problem = "El inversor requiere neutro y el barraje es trifilar"
    return Connection("direct", "LL3", bus.nominal_v, 1.0, 0.0, None, problem)


def _single_phase_direct(spec: InverterSpec, bus: BusConfig, phase_slot: int) -> Connection:
    v_ln = phase_to_neutral(bus.system, bus.nominal_v)
    options: list[tuple[str, float]] = []
    if bus.system != ElectricalSystem.TRI_TRIFILAR:
        options.append(("LN", v_ln))
    if bus.system in (ElectricalSystem.MONO_TRIFILAR, ElectricalSystem.TRI_TETRAFILAR,
                      ElectricalSystem.TRI_TRIFILAR):
        options.append(("LL", bus.nominal_v))
    terminal, v = min(options, key=lambda o: abs(math.log(o[1] / spec.ac_nominal_v)))
    slots = 1 if bus.system == ElectricalSystem.MONO_TRIFILAR and terminal == "LL" else _phases(bus)
    return Connection("direct", terminal, v, 1.0, 0.0, phase_slot % slots, None)


def _phases(bus: BusConfig) -> int:
    return {"1P2W": 1, "1P3W": 2, "SWER": 1}.get(bus.system.value, 3)
