"""Plant service part for batteries (BESS): create / update / delete / command."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, ValidationError

from ..devices.catalog import BESS
from ..domain.battery import BatteryConfig, BessFault, BessMode, BessRejected
from ..domain.transport import TransportConfig
from .errors import PlantError

if TYPE_CHECKING:
    from .simulation import Simulation


class BatteryCreate(BaseModel):
    spec_key: str
    bus_id: str
    name: str | None = Field(default=None, max_length=60)
    energy_kwh: float | None = Field(default=None, gt=0, le=100000)   # None = datasheet
    power_kw: float | None = Field(default=None, gt=0, le=50000)
    soc_pct: float = Field(default=50.0, ge=0, le=100)
    soh_pct: float = Field(default=98.0, ge=50, le=100)
    transport: TransportConfig | None = None


class BatteryCommand(BaseModel):
    mode: BessMode | None = None
    setpoint_kw: float | None = None     # + discharge / − charge; switches to manual
    on: bool | None = None               # start / stop
    maintenance: bool | None = None
    inject_fault: BessFault | None = None
    clear_fault: BessFault | None = None
    clear_all_faults: bool = False


class BatteryPlantMixin:
    sim: Simulation

    async def add_battery(self, data: BatteryCreate, battery_id: str | None = None,
                          keep: BatteryConfig | None = None) -> BatteryConfig:
        if self._bus(data.bus_id).is_mv:  # type: ignore[attr-defined]
            raise PlantError("En media tensión no van baterías: conéctalas en el barraje de BT")
        spec = BESS.get(data.spec_key)
        if not spec:
            raise PlantError(f"BESS {data.spec_key} no está en el catálogo", 404)
        transport = self._resolve_transport(  # type: ignore[attr-defined]
            data.transport, spec.transports, spec.default_unit_id,
            self._used_ports())  # type: ignore[attr-defined]
        existing = sum(1 for b in self.sim.scenario.batteries if b.spec_key == spec.key)
        fields = dict(
            id=battery_id or f"bess-{uuid.uuid4().hex[:6]}",
            name=data.name or f"{spec.model} #{existing + 1}", spec_key=spec.key,
            bus_id=data.bus_id, transport=transport,
            energy_kwh=data.energy_kwh or spec.energy_kwh, power_kw=data.power_kw or spec.power_kw,
            soc_pct=data.soc_pct, soh_pct=data.soh_pct)
        if keep:   # reconfiguration: operating settings and counters survive
            kept = keep.model_dump(exclude=set(fields) | {"transport"})
            fields.update(kept)
        try:
            cfg = BatteryConfig(**fields)
        except ValidationError as exc:
            raise PlantError(str(exc.errors()[0]["msg"])) from exc
        self.sim.scenario.batteries.append(cfg)
        await self.sim._mount_battery(cfg)
        self.sim.save()
        return cfg

    async def update_battery(self, battery_id: str, patch: dict) -> BatteryConfig:
        """Patch any BatteryConfig field; live SOC and counters are kept unless patched."""
        slot = self.sim.batteries.get(battery_id)
        if not slot:
            raise PlantError(f"Batería {battery_id} no existe", 404)
        slot.runtime.sync_to_cfg()
        old = slot.cfg.model_copy(deep=True)
        try:
            cfg = BatteryConfig.model_validate({**old.model_dump(), **patch, "id": battery_id})
        except ValidationError as exc:
            raise PlantError(str(exc.errors()[0]["msg"])) from exc
        if cfg.bus_id not in self.sim.buses:
            raise PlantError(f"Barraje {cfg.bus_id} no existe", 404)
        await self.delete_battery(battery_id, save=False)
        try:
            if "transport" in patch:
                cfg.transport = self._resolve_transport(  # type: ignore[attr-defined]
                    cfg.transport, slot.spec.transports, cfg.transport.unit_id,
                    self._used_ports())  # type: ignore[attr-defined]
        except PlantError:
            self.sim.scenario.batteries.append(old)
            await self.sim._mount_battery(old)
            raise
        self.sim.scenario.batteries.append(cfg)
        await self.sim._mount_battery(cfg)
        self.sim.save()
        return cfg

    async def delete_battery(self, battery_id: str, save: bool = True) -> None:
        if battery_id not in self.sim.batteries:
            raise PlantError(f"Batería {battery_id} no existe", 404)
        self.sim.scenario.batteries = [b for b in self.sim.scenario.batteries
                                       if b.id != battery_id]
        self.sim.batteries.pop(battery_id, None)
        self.sim.link.forget(battery_id)
        await self.sim.modbus.detach(battery_id)
        if save:
            self.sim.save()

    def command_battery(self, battery_id: str, cmd: BatteryCommand) -> None:
        self.require_in_service(battery_id)  # type: ignore[attr-defined]
        slot = self.sim.batteries.get(battery_id)
        if not slot:
            raise PlantError(f"Batería {battery_id} no existe", 404)
        rt = slot.runtime
        try:
            if cmd.setpoint_kw is not None:
                rt.command_setpoint(cmd.setpoint_kw)
            if cmd.mode is not None:
                rt.command_mode(cmd.mode)
            if cmd.on is not None:
                rt.command_run(cmd.on)
            if cmd.maintenance is not None:
                rt.command_maintenance(cmd.maintenance)
        except BessRejected as exc:
            raise PlantError(f"Mando rechazado: {exc}", 409) from exc
        if cmd.inject_fault:
            rt.inject_fault(cmd.inject_fault)
        if cmd.clear_all_faults:
            rt.clear_fault(None)
        elif cmd.clear_fault:
            rt.clear_fault(cmd.clear_fault)
