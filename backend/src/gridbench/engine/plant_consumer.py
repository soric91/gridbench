"""Plant service part for consumers (house / shop / factory loads): no Modbus endpoint."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from pydantic import ValidationError

from ..domain.consumer import ConsumerConfig
from ..domain.consumer_presets import PRESETS, scaled_preset
from ..domain.grid import phase_count
from .errors import PlantError

if TYPE_CHECKING:
    from .simulation import Simulation



class ConsumerPlantMixin:
    sim: Simulation

    def _consumer_cfg(self, data: dict, consumer_id: str) -> ConsumerConfig:
        try:
            cfg = ConsumerConfig.model_validate({**data, "id": consumer_id})
        except ValidationError as exc:
            err = exc.errors()[0]
            where = ".".join(str(x) for x in err["loc"])
            msg = str(err["msg"]).removeprefix("Value error, ")
            raise PlantError(f"{where}: {msg}" if where else msg) from exc
        bus = self._bus(cfg.bus_id)  # type: ignore[attr-defined]
        if cfg.phase != "3P" and "ABC".index(cfg.phase) >= phase_count(bus.system):
            raise PlantError(f"El barraje {bus.name} no tiene fase {cfg.phase}")
        return cfg

    def add_consumer(self, data: dict) -> ConsumerConfig:
        """`preset` + `power_kw` builds a ready-made consumer scaled to that maximum demand;
        any other field given overrides the template (manual mode sends everything)."""
        data = dict(data)
        key, power = data.pop("preset", None), data.pop("power_kw", None)
        base: dict = {}
        if key:
            if key not in PRESETS:
                raise PlantError(f"Plantilla {key} no existe", 404)
            if power is not None and not (0 < float(power) <= 50000):
                raise PlantError("Potencia de la plantilla fuera de rango (0–50 000 kW)")
            base = scaled_preset(key, power)
            data.setdefault("name", PRESETS[key]["label"])
        cfg = self._consumer_cfg({**base, **data}, f"load-{uuid.uuid4().hex[:6]}")
        self.sim.scenario.consumers.append(cfg)
        self.sim.mount_consumer(cfg)
        self.sim.save()
        return cfg

    def update_consumer(self, consumer_id: str, patch: dict) -> ConsumerConfig:
        old = self._consumer(consumer_id)
        cfg = self._consumer_cfg({**old.model_dump(), **patch}, consumer_id)
        self.sim.scenario.consumers = [cfg if c.id == consumer_id else c
                                       for c in self.sim.scenario.consumers]
        self.sim.mount_consumer(cfg)       # fresh runtime: motors and steps restart
        self.sim.save()
        return cfg

    def delete_consumer(self, consumer_id: str, save: bool = True) -> None:
        self._consumer(consumer_id)
        self.sim.scenario.consumers = [c for c in self.sim.scenario.consumers
                                       if c.id != consumer_id]
        self.sim.consumers.pop(consumer_id, None)
        if save:
            self.sim.save()

    def _consumer(self, consumer_id: str) -> ConsumerConfig:
        for c in self.sim.scenario.consumers:
            if c.id == consumer_id:
                return c
        raise PlantError(f"Consumo {consumer_id} no existe", 404)
