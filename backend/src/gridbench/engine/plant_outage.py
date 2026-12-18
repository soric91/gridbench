"""Plant service part: take any item out of service and back, without deleting it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .errors import PlantError
from .outages import _item

if TYPE_CHECKING:
    from .simulation import Simulation


class OutagePlantMixin:
    sim: Simulation

    async def set_in_service(self, device_id: str, in_service: bool) -> dict:
        """Switch an item off (kept in the plant, not simulated, Modbus silent) or back on.
        Returns the cascade the change causes (empty effects when back in service)."""
        kind, cfg = self.sim.device_cfg(device_id)
        if cfg is None:
            raise PlantError(f"Equipo {device_id} no existe", 404)
        if kind == "consumer":
            cfg.enabled = in_service
        else:
            cfg.in_service = in_service
        for endpoint, transport in self.sim.endpoints_of(device_id):
            if in_service:
                endpoint.refresh(self.sim.clock.now)
                await self.sim.modbus.attach(endpoint, transport)
            else:
                await self.sim.modbus.detach(device_id)
        if kind == "consumer":
            rt = self.sim.consumers.get(device_id)
            if rt is not None:
                rt.cfg = cfg
        self.sim.save()
        if in_service:
            return {"id": device_id, "kind": kind, "in_service": True, "effects": []}
        return {**_item(self.sim, device_id, kind, cfg), "in_service": False}

    def require_in_service(self, device_id: str) -> None:
        _, cfg = self.sim.device_cfg(device_id)
        if cfg is not None and not getattr(cfg, "in_service", True):
            raise PlantError(f"{cfg.name} está fuera de servicio: ponlo en servicio para operarlo", 409)
