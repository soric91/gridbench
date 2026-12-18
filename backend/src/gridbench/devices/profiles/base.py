"""Profile contracts: a profile turns a runtime model into a vendor register map."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

from ..registers import Point, RegisterMap


class WriteRejected(Exception):
    """Raised by a profile to answer a write with Modbus exception 03 (illegal value)."""


class DeviceProfile(ABC):
    key: str = ""
    label: str = ""

    def __init__(self, register_map: RegisterMap) -> None:
        self.map = register_map
        # Devices that only answer reads inside one memory block (e.g. DL/T 645-derived
        # meters): {table: [(first, last), ...]} inclusive. None = any defined range.
        self.read_blocks: dict[str, list[tuple[int, int]]] | None = None
        # Settings the real device keeps but the simulator has no physics for (protection
        # thresholds, curves, time zone…): written values are stored and read back.
        self.stored: dict[str, float] = {}

    def remember(self, point: Point, value: float, lo: float | None = None,
                 hi: float | None = None) -> None:
        """Store a setting after an optional range check (exception 03 when out of range)."""
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            raise WriteRejected(f"{lo}..{hi}")
        self.stored[point.name] = value

    # ---- single-bit tables (FC01/05/15 coils "co", FC02 discrete inputs "di") ----
    #: {table: [(address, name, description), ...]}; empty = device has no bit tables
    bit_points: dict[str, list[tuple[int, str, str]]] = {}

    def bit_values(self, runtime: Any, now: datetime) -> dict[str, list[bool]]:
        """Current state of every bit table (index = bit address)."""
        return {}

    def on_bit_write(self, address: int, values: list[bool], runtime: Any, now: datetime) -> None:
        """Coil write (FC05/FC15). Raise WriteRejected to answer exception 03."""
        raise WriteRejected("coils de solo lectura")

    def read_allowed(self, table: str, address: int, count: int) -> bool:
        """True when the read fits entirely inside one declared block (or no blocks)."""
        if self.read_blocks is None:
            return True
        last = address + count - 1
        return any(first <= address and last <= end
                   for first, end in self.read_blocks.get(table, []))

    @abstractmethod
    def values(self, runtime: Any, now: datetime) -> dict[str, float | str | None]:
        """Engineering values for every point, from the runtime model."""

    def on_write(self, point: Point, value: float, runtime: Any, now: datetime) -> None:
        """Apply a write to the runtime (commands). Default: accept, value is not used."""

    #: Modbus function codes the device answers; None = every code the endpoint serves.
    supported_fcs: set[int] | None = None

    def commit_write(self, runtime: Any, now: datetime) -> None:
        """Called once after every point of one write request went through on_write.
        Raise WriteRejected to refuse the whole packet (exception 03)."""


def epoch_local(now: datetime) -> int:
    """Seconds since 1970 treating simulated local time as the device clock."""
    return int((now - datetime(1970, 1, 1)).total_seconds())


def serial_for(prefix: str, device_id: str, length: int = 16) -> str:
    digits = "".join(str(ord(c) % 10) for c in device_id)
    return (prefix + digits + "0" * length)[:length]
