"""Plant service part: RS-485 serial buses (create / update / delete) and transport checks
against the plant's communication resources."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from ..domain.comm import (ANY_HOST, STANDARD_BAUDS, SerialBusConfig, host_ips, hosts_overlap,
                           is_serial_device, is_usable_serial)
from ..domain.transport import TransportConfig
from .errors import PlantError

if TYPE_CHECKING:
    from .simulation import Simulation


class SerialBusCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    device: str = Field(min_length=5, max_length=120)
    baudrate: int = 19200
    parity: Literal["N", "E", "O"] = "E"
    stopbits: int = Field(default=1, ge=1, le=2)
    bytesize: Literal[7, 8] = 8


class CommPlantMixin:
    sim: Simulation

    # ------------------------------------------------------------------ serial buses
    def add_serial_bus(self, data: SerialBusCreate, bus_id: str | None = None) -> SerialBusConfig:
        if data.baudrate not in STANDARD_BAUDS:
            raise PlantError(f"Velocidad {data.baudrate}: usa una estándar "
                             f"({', '.join(map(str, STANDARD_BAUDS))})")
        if not is_serial_device(data.device):
            raise PlantError(f"{data.device} no es un puerto serie en este equipo (¿adaptador "
                             "desconectado? En Docker los nuevos aparecen en /hostdev/...)")
        if not is_usable_serial(data.device):
            raise PlantError(f"{data.device} existe pero no se puede abrir: sin permiso (grupo dialout) "
                             "o tipo de puerto no habilitado en device_cgroup_rules del compose")
        for b in self.sim.scenario.serial_buses:
            if b.id != bus_id and b.device == data.device:
                raise PlantError(f"{data.device} ya está definido como «{b.name}»")
        cfg = SerialBusConfig(id=bus_id or f"sbus-{uuid.uuid4().hex[:6]}", **data.model_dump())
        self.sim.scenario.serial_buses = [b for b in self.sim.scenario.serial_buses if b.id != cfg.id]
        self.sim.scenario.serial_buses.append(cfg)
        self.sim.save()
        return cfg

    async def update_serial_bus(self, bus_id: str, data: SerialBusCreate) -> SerialBusConfig:
        old = self._serial_bus(bus_id)
        users = self._serial_users(old.device)
        if users and data.device != old.device:
            raise PlantError(f"{len(users)} equipo(s) usan {old.device}: quítalos antes de cambiar el puerto")
        cfg = self.add_serial_bus(data, bus_id)
        for t in users:  # every slave follows the line settings
            t.baudrate, t.parity, t.stopbits = cfg.baudrate, cfg.parity, cfg.stopbits
        if users:
            await self.sim.modbus.restart_key(f"serial:{cfg.device}")
            self.sim.save()
        return cfg

    def delete_serial_bus(self, bus_id: str) -> None:
        cfg = self._serial_bus(bus_id)
        if self._serial_users(cfg.device):
            raise PlantError(f"Hay equipos en {cfg.name}: cámbialos de puerto antes de borrarlo")
        self.sim.scenario.serial_buses = [b for b in self.sim.scenario.serial_buses if b.id != bus_id]
        self.sim.save()

    def _serial_bus(self, bus_id: str) -> SerialBusConfig:
        for b in self.sim.scenario.serial_buses:
            if b.id == bus_id:
                return b
        raise PlantError(f"Bus serie {bus_id} no existe", 404)

    def _serial_users(self, device: str) -> list[TransportConfig]:
        return [t for t in self._transports()  # type: ignore[attr-defined]
                if t.mode == "rtu" and t.serial_port == device]

    # ------------------------------------------------------------------ transport checks
    def _apply_comm(self, t: TransportConfig) -> None:
        """RTU on a serial line → must be a defined bus (line settings copied from it).
        TCP / RTU-over-TCP → listen address must be 0.0.0.0 or one of the host's IPs."""
        if t.mode == "rtu" and t.serial_port:
            bus = next((b for b in self.sim.scenario.serial_buses if b.device == t.serial_port), None)
            if bus is None:
                raise PlantError(f"{t.serial_port} no está definido en Comunicaciones: agrega primero "
                                 "el bus serie (puerto, velocidad, paridad)")
            if not is_serial_device(bus.device):
                raise PlantError(f"{bus.device} no existe ahora en el equipo (¿adaptador USB desconectado "
                                 "o no mapeado en Docker?)")
            t.baudrate, t.parity, t.stopbits = bus.baudrate, bus.parity, bus.stopbits
            return
        if t.host != ANY_HOST and t.host not in host_ips():
            raise PlantError(f"La IP {t.host} no está en ninguna interfaz del equipo. Créala primero "
                             "(deploy/net-segment.sh) o usa 0.0.0.0 (todas)")

    def _tcp_conflicts(self, t: TransportConfig) -> list[TransportConfig]:
        """Other TCP-side devices whose listen address overlaps this one on the same port."""
        return [o for o in self._transports()  # type: ignore[attr-defined]
                if o.tcp_port == t.tcp_port and not (o.mode == "rtu" and o.serial_port)
                and hosts_overlap(o.host, t.host)]
