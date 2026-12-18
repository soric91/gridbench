"""Plant service part for remote I/O couplers (Decowell EX-1130)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, ValidationError

from ..domain.breaker import BreakerIoLink
from ..domain.remote_io import (ACTION_CLEAR, DEFAULT_RAIL, IO_MODULES, RemoteIoConfig,
                                build_layout)
from ..domain.transport import TransportConfig
from .errors import PlantError

if TYPE_CHECKING:
    from .simulation import Simulation

DEFAULT_UNIT_ID = 1


class RemoteIoCreate(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    modules: list[str] = Field(default_factory=lambda: list(DEFAULT_RAIL))
    watchdog_10ms: int = Field(default=0, ge=0, le=65535)
    timeout_s: int = Field(default=30, ge=0, le=65535)
    fail_action: int = ACTION_CLEAR
    transport: TransportConfig | None = None


class RemoteIoInput(BaseModel):
    slot: int = Field(ge=1)
    channel: int = Field(ge=0)
    value: float


class RemoteIoPlantMixin:
    sim: Simulation

    async def add_remote_io(self, data: RemoteIoCreate, rio_id: str | None = None,
                            keep_inputs: dict[str, float] | None = None) -> RemoteIoConfig:
        transport = self._resolve_transport(data.transport, ["tcp"], DEFAULT_UNIT_ID,  # type: ignore[attr-defined]
                                            self._used_ports())  # type: ignore[attr-defined]
        try:
            cfg = RemoteIoConfig(
                id=rio_id or f"rio-{uuid.uuid4().hex[:6]}", name=data.name or "Decowell EX-1130",
                modules=data.modules, transport=transport, watchdog_10ms=data.watchdog_10ms,
                timeout_s=data.timeout_s, fail_action=data.fail_action,
                inputs=dict(keep_inputs or {}))
        except ValidationError as exc:
            raise PlantError(exc.errors()[0]["msg"]) from exc
        self.sim.scenario.remote_io.append(cfg)
        await self.sim._mount_remote_io(cfg)
        self.sim.save()
        return cfg

    async def update_remote_io(self, rio_id: str, data: RemoteIoCreate) -> RemoteIoConfig:
        old = self._rio_cfg(rio_id)
        await self.delete_remote_io(rio_id, save=False)
        try:
            # inputs are kept only while the module in that slot stays the same
            keep = {k: v for k, v in old.inputs.items()
                    if _slot_key(old.modules, k) == _slot_key(data.modules, k)}
            return await self.add_remote_io(data, rio_id=rio_id, keep_inputs=keep)
        except PlantError:
            self.sim.scenario.remote_io.append(old)
            await self.sim._mount_remote_io(old)
            raise

    async def delete_remote_io(self, rio_id: str, save: bool = True) -> None:
        self._rio_cfg(rio_id)
        self.sim.scenario.remote_io = [r for r in self.sim.scenario.remote_io if r.id != rio_id]
        self.sim.remote_io.pop(rio_id, None)
        await self.sim.modbus.detach(rio_id)
        if save:
            self.sim.save()

    def set_remote_io_input(self, rio_id: str, data: RemoteIoInput) -> None:
        """Force a field input: DI 0/1, AI in engineering units (mA)."""
        cfg = self._rio_cfg(rio_id)
        layout = build_layout(cfg.modules)
        if data.slot > len(layout):
            raise PlantError(f"Slot {data.slot} no existe")
        spec = layout[data.slot - 1].spec
        if spec.kind not in ("di", "ai"):
            raise PlantError(f"Slot {data.slot} ({spec.key}) es de salida")
        if data.channel >= spec.channels:
            raise PlantError(f"{spec.key} tiene {spec.channels} canales")
        value = (1.0 if data.value >= 0.5 else 0.0) if spec.kind == "di" else \
            min(spec.hi * 1.1, max(0.0, data.value))
        key = f"{data.slot}:{data.channel}"
        if key in self.sim.remote_io[rio_id].runtime.driven:
            raise PlantError(f"Canal {key} está cableado a un interruptor: lo maneja su contacto")
        cfg.inputs[key] = value
        slot = self.sim.remote_io[rio_id]
        slot.endpoint.refresh(self.sim.clock.now)
        self.sim.save()

    def _check_io_link(self, link: BreakerIoLink, breaker_id: str | None) -> None:
        """Orders on DO channels, contacts on DI channels, no channel wired twice."""
        cfg = self._rio_cfg(link.rio_id)
        layout = build_layout(cfg.modules)
        wanted = [(link.close_do, "do", "orden de cierre"), (link.open_do, "do", "orden de apertura"),
                  (link.closed_di, "di", "contacto OF"), (link.tripped_di, "di", "contacto SD")]
        used = {(b.io.rio_id, ch) for b in self.sim.scenario.breakers
                if b.io and b.id != breaker_id
                for ch in (b.io.close_do, b.io.open_do, b.io.closed_di, b.io.tripped_di) if ch}
        seen: set[str] = set()
        for key, kind, what in wanted:
            if key is None:
                continue
            slot, ch = (int(x) for x in key.split(":"))
            if not 1 <= slot <= len(layout) or layout[slot - 1].spec.kind != kind \
                    or ch >= layout[slot - 1].spec.channels:
                raise PlantError(f"{what}: {key} no es un canal {kind.upper()} del {cfg.name}")
            if key in seen or (link.rio_id, key) in used:
                raise PlantError(f"{what}: canal {key} ya está cableado")
            seen.add(key)

    def _rio_cfg(self, rio_id: str) -> RemoteIoConfig:
        slot = self.sim.remote_io.get(rio_id)
        if not slot:
            raise PlantError(f"E/S remota {rio_id} no existe", 404)
        return slot.cfg


def _slot_key(modules: list[str], key: str) -> str | None:
    slot = int(key.split(":")[0])
    return modules[slot - 1] if slot <= len(modules) and modules[slot - 1] in IO_MODULES else None
