"""What taking an item out of service does to the rest of the plant (read model for the UI).

Each out-of-service item gets a level:
* "alarm"   — it de-energises or isolates other equipment (buses, inverters, consumers…);
* "warning" — the plant keeps running but something is lost (Modbus answers, measurement,
              generation, storage, remote control);
* "ok"      — no side effect (e.g. a consumer withdrawn).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..domain.breaker import BreakerRole

if TYPE_CHECKING:
    from .simulation import Simulation

KIND_LABELS = {
    "bus": "Barraje", "inverter": "Inversor", "meter": "Medidor", "breaker": "Interruptor",
    "transformer": "Transformador", "battery": "BESS", "station": "Estación meteorológica",
    "remote_io": "E/S remota", "consumer": "Consumo",
}
NO_MODBUS = "Modbus sin respuesta: el SCADA verá timeout / sin comunicación"


def _dead_bus_effects(sim: Simulation, bus_id: str, seen: set[str]) -> list[str]:
    """Everything that hangs from a de-energised bus, following transformers downstream."""
    if bus_id in seen or bus_id not in sim.buses:
        return []
    seen.add(bus_id)
    bus = sim.buses[bus_id].cfg
    out = [f"Barraje {bus.name} sin tensión"]
    invs = [i for i in sim.inverters.values() if i.cfg.bus_id == bus_id and i.cfg.in_service]
    if invs:
        out.append(f"{len(invs)} inversor(es) en {bus.name} disparan por pérdida de red")
    bats = [b for b in sim.batteries.values() if b.cfg.bus_id == bus_id and b.cfg.in_service]
    if bats:
        out.append(f"{len(bats)} BESS en {bus.name} quedan sin red")
    cons = [c for c in sim.consumers.values() if c.cfg.bus_id == bus_id and c.cfg.enabled]
    if cons:
        out.append(f"{len(cons)} consumo(s) en {bus.name} sin servicio")
    meters = [m for m in sim.meters.values() if m.cfg.bus_id == bus_id and m.cfg.in_service]
    if meters:
        out.append(f"{len(meters)} medidor(es) en {bus.name} miden 0 V / 0 A")
    for t in sim.transformers.values():
        if t.cfg.hv_bus_id == bus_id:
            out += _dead_bus_effects(sim, t.cfg.lv_bus_id, seen)
    return out


def _breaker_effects(sim: Simulation, b) -> tuple[str, list[str]]:
    cfg = b.cfg
    if cfg.role == BreakerRole.INCOMING:
        return "alarm", ["Extraído = circuito abierto"] + _dead_bus_effects(sim, cfg.bus_id, set())
    if cfg.role == BreakerRole.TRAFO_FEEDER:
        eff = ["Extraído = circuito abierto"]
        for t in sim.transformers.values():
            if t.cfg.hv_bus_id == cfg.bus_id:
                eff += _dead_bus_effects(sim, t.cfg.lv_bus_id, set())
        return "alarm", eff
    if cfg.role == BreakerRole.PV_TOTALIZER:
        n = sum(1 for i in sim.inverters.values() if i.cfg.bus_id == cfg.bus_id and i.cfg.in_service)
        return ("alarm" if n else "warning"), ["Extraído = circuito abierto",
                                               f"{n} inversor(es) aislados de la red (falla de red)"]
    n = sum(1 for x in sim.batteries.values() if x.cfg.bus_id == cfg.bus_id and x.cfg.in_service)
    return "warning", ["Extraído = circuito abierto", f"{n} BESS aislados del barraje"]


def _remote_io_effects(sim: Simulation, rio_id: str) -> list[str]:
    eff = [NO_MODBUS, "Salidas desenergizadas, entradas sin leer"]
    for b in sim.breakers.values():
        link = b.cfg.io
        if link is None or link.rio_id != rio_id:
            continue
        if link.open_do is None:
            eff.append(f"{b.cfg.name}: mando mantenido cae → el interruptor abre")
        else:
            eff.append(f"{b.cfg.name}: sin mando remoto de apertura/cierre")
    return eff


def _item(sim: Simulation, item_id: str, kind: str, cfg) -> dict:
    level, effects = "warning", []
    if kind == "bus":
        level, effects = "alarm", _dead_bus_effects(sim, item_id, set())
    elif kind == "transformer":
        level = "alarm"
        effects = [f"Transformador {cfg.name} desconectado"] + _dead_bus_effects(sim, cfg.lv_bus_id, set())
        if cfg.monitor is not None:
            effects.append(f"Monitor térmico: {NO_MODBUS}")
    elif kind == "breaker":
        level, effects = _breaker_effects(sim, sim.breakers[item_id])
        if cfg.transport is not None:
            effects.append(NO_MODBUS)
    elif kind == "inverter":
        others = sum(1 for i in sim.inverters.values()
                     if i.cfg.bus_id == cfg.bus_id and i.cfg.in_service)
        effects = ["Sin generación", NO_MODBUS,
                   f"La simulación sigue con {others} inversor(es) en el barraje" if others
                   else "El barraje queda sin generación FV: la carga se toma de la red"]
    elif kind == "meter":
        effects = [NO_MODBUS, "La energía sigue fluyendo, pero sin medirse"]
    elif kind == "battery":
        effects = ["Sin carga/descarga: autoconsumo y recorte de picos inactivos", NO_MODBUS]
    elif kind == "station":
        effects = [NO_MODBUS, "Los inversores siguen generando (el cielo no depende de la estación)"]
    elif kind == "remote_io":
        effects = _remote_io_effects(sim, item_id)
    elif kind == "consumer":
        level, effects = "ok", ["Carga retirada del barraje; el resto sigue igual"]
    return {"id": item_id, "kind": kind, "kind_label": KIND_LABELS[kind], "name": cfg.name,
            "level": level, "effects": effects}


def outages(sim: Simulation) -> list[dict]:
    return [_item(sim, i, k, c) for i, k, c in sim.out_of_service()]
