"""Runs pymodbus servers: one TCP (or RTU-over-TCP) port per device, one server per
serial line shared by every RTU device on it (an RS-485 bus)."""

from __future__ import annotations

import asyncio
import logging
import socket
from dataclasses import dataclass

from pymodbus import FramerType
from pymodbus.server import ModbusSerialServer, ModbusTcpServer

from ..domain.transport import TransportConfig
from .endpoint import DeviceEndpoint
from .traffic import TrafficLog

log = logging.getLogger(__name__)
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

PORT_RANGE_START = 5021


@dataclass
class ServerHandle:
    key: str
    server: ModbusTcpServer | ModbusSerialServer
    task: asyncio.Task
    device_ids: list[str]


class ModbusManager:
    def __init__(self) -> None:
        self._handles: dict[str, ServerHandle] = {}
        self._endpoints: dict[str, tuple[DeviceEndpoint, TransportConfig]] = {}
        self.errors: dict[str, str] = {}
        self.traffic = TrafficLog()

    @staticmethod
    def server_key(t: TransportConfig) -> str:
        if t.mode == "rtu" and t.serial_port:
            return f"serial:{t.serial_port}"
        return f"tcp:{t.host}:{t.tcp_port}"

    def used_tcp_ports(self) -> set[int]:
        return {t.tcp_port for _, t in self._endpoints.values() if t.tcp_port and not
                (t.mode == "rtu" and t.serial_port)}

    async def attach(self, endpoint: DeviceEndpoint, transport: TransportConfig) -> None:
        endpoint.traffic = self.traffic
        endpoint.label = transport.endpoint_label
        self._endpoints[endpoint.device_id] = (endpoint, transport)
        await self._restart(self.server_key(transport))

    async def restart_key(self, key: str) -> None:
        """Rebuild one server after its members' settings changed (e.g. serial line speed)."""
        for e, t in list(self._endpoints.values()):
            if self.server_key(t) == key:
                self._endpoints[e.device_id] = (e, t)
        await self._restart(key)

    async def detach(self, device_id: str) -> None:
        entry = self._endpoints.pop(device_id, None)
        self.errors.pop(device_id, None)
        if entry:
            await self._restart(self.server_key(entry[1]))

    async def stop_all(self) -> None:
        for key in list(self._handles):
            await self._stop(key)

    def endpoints(self) -> list[tuple[DeviceEndpoint, TransportConfig]]:
        return list(self._endpoints.values())

    def status(self, device_id: str) -> str:
        if device_id in self.errors:
            return "error"
        entry = self._endpoints.get(device_id)
        if not entry:
            return "detached"
        handle = self._handles.get(self.server_key(entry[1]))
        return "listening" if handle and not handle.task.done() else "stopped"

    # ------------------------------------------------------------------ internals
    async def _restart(self, key: str) -> None:
        await self._stop(key)
        members = [(e, t) for e, t in self._endpoints.values() if self.server_key(t) == key]
        if not members:
            return
        try:
            server = self._build(key, members)
        except Exception as exc:  # invalid serial settings etc.
            self._mark_error(members, str(exc))
            return
        task = asyncio.create_task(self._serve(key, server, members), name=f"modbus-{key}")
        self._handles[key] = ServerHandle(key, server, task, [e.device_id for e, _ in members])
        await asyncio.sleep(0.05)

    def _build(self, key: str, members: list[tuple[DeviceEndpoint, TransportConfig]]):
        devices = [e.simdevice() for e, _ in members]
        t = members[0][1]
        ids = [e.unit_id for e, _ in members]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Unit id repetido en {key.split(':', 1)[1]}: {ids}")
        if key.startswith("serial:"):
            return ModbusSerialServer(devices, framer=FramerType.RTU, port=t.serial_port,
                                      baudrate=t.baudrate, parity=t.parity, stopbits=t.stopbits,
                                      bytesize=8)
        framer = FramerType.SOCKET if t.mode == "tcp" else FramerType.RTU
        return ModbusTcpServer(devices if len(devices) > 1 else devices[0], framer=framer, address=(t.host, int(t.tcp_port)))

    async def _serve(self, key: str, server, members) -> None:
        for e, _ in members:
            self.errors.pop(e.device_id, None)
        try:
            await server.serve_forever()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Servidor Modbus %s detenido: %s", key, exc)
            self._mark_error(members, str(exc))

    def _mark_error(self, members, message: str) -> None:
        for e, _ in members:
            self.errors[e.device_id] = message

    async def _stop(self, key: str) -> None:
        handle = self._handles.pop(key, None)
        if not handle:
            return
        try:
            await handle.server.shutdown()
        except Exception:  # already closed
            log.debug("shutdown %s", key, exc_info=True)
        handle.task.cancel()
        try:
            await handle.task
        except (asyncio.CancelledError, Exception):
            pass


def next_free_port(used: set[int], start: int = PORT_RANGE_START) -> int:
    """First port not assigned in the scenario and not taken by another process on the host."""
    port = start
    while port in used or not _bindable(port):
        port += 1
    return port


def _bindable(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port))
        except OSError:
            return False
    return True
