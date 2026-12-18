"""One simulated Modbus device: register image + pymodbus SimDevice glue."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pymodbus.constants import ExcCodes
from pymodbus.simulator import DataType, SimData, SimDevice

from ..devices.profiles.base import DeviceProfile, WriteRejected
from ..devices.registers import Table

log = logging.getLogger(__name__)

_FC_TABLE: dict[int, Table] = {3: "hr", 6: "hr", 16: "hr", 23: "hr", 4: "ir"}
_WRITE_FCS = {6, 16, 23}
_BIT_FC_TABLE = {1: "co", 5: "co", 15: "co", 2: "di"}
_BIT_WRITE_FCS = {5, 15}


def _pack_bits(bits: list[bool], registers: int) -> list[int]:
    """Bits → 16-bit words, bit 0 first (pymodbus simulator bit-block layout)."""
    words = []
    for r in range(registers):
        chunk = bits[r * 16:(r + 1) * 16]
        words.append(sum(1 << i for i, b in enumerate(chunk) if b))
    return words


@dataclass
class AccessStats:
    reads: int = 0
    writes: int = 0
    errors: int = 0
    last_access: datetime | None = None
    recent: list[str] = field(default_factory=list)

    def note(self, text: str) -> None:
        self.recent = ([text] + self.recent)[:20]


class DeviceEndpoint:
    """Bridges a runtime model and its vendor profile to Modbus requests."""

    def __init__(self, device_id: str, profile: DeviceProfile, runtime: Any,
                 unit_id: int, clock: Callable[[], datetime]) -> None:
        self.device_id = device_id
        self.profile = profile
        self.runtime = runtime
        self.unit_id = unit_id
        self._clock = clock
        self.image: dict[Table, dict[int, int]] = {"hr": {}, "ir": {}}
        self.values: dict[str, Any] = {}
        self.bits: dict[str, list[bool]] = {}
        self.stats = AccessStats()

    # ------------------------------------------------------------------ image
    def refresh(self, now: datetime) -> None:
        self.values = self.profile.values(self.runtime, now)
        self.image = self.profile.map.encode(self.values)
        self.bits = self.profile.bit_values(self.runtime, now)

    def simdevice(self) -> SimDevice:
        hr = self._blocks("hr")
        ir = self._blocks("ir")
        fcs = self.profile.supported_fcs
        if fcs is not None and 4 not in fcs and not self.profile.map.spans("ir"):
            # pymodbus checks addresses before the action: mirror HR so an FC04 at a valid
            # address reaches _action and gets the device's "illegal function" (01)
            ir = self._blocks("hr")
        dummy = [SimData(0, count=16, values=False, datatype=DataType.BITS)]
        co, di = (self._bit_block(t) or list(dummy) for t in ("co", "di"))
        return SimDevice(id=self.unit_id, simdata=(co, di, hr, ir), action=self._action)

    def _bit_block(self, table: str) -> list[SimData] | None:
        points = self.profile.bit_points.get(table)
        if not points:
            return None
        n = max(a for a, _, _ in points) + 1
        # one SimData holding every bit: pymodbus builds `count=` repeats quadratically
        # (count=32768 ≈ 8 GB), a values list of the same length is linear
        bits = (n + 15) // 16 * 16
        return [SimData(0, count=1, values=[False] * bits, datatype=DataType.BITS)]

    def _blocks(self, table: Table) -> list[SimData]:
        spans = self.profile.map.spans(table)
        readonly = self.profile.map.readonly_addresses(table)
        blocks: list[SimData] = []
        for start, count in spans:
            run_start, run_ro = start, start in readonly
            for addr in range(start + 1, start + count + 1):
                ro = (addr in readonly) if addr < start + count else None
                if ro != run_ro:
                    blocks.append(SimData(run_start, count=addr - run_start, values=0,
                                          datatype=DataType.REGISTERS, readonly=bool(run_ro)))
                    run_start, run_ro = addr, ro
        if not blocks:  # pymodbus needs at least one entry per table
            blocks.append(SimData(0xFFF0, count=1, values=0, datatype=DataType.INVALID))
        return blocks

    # ------------------------------------------------------------------ requests
    #: set by the ModbusManager on attach
    traffic: Any = None
    label: str = ""

    async def _action(self, function_code: int, start_address: int, address: int, count: int,
                      current_registers: list[int], set_values: list[int] | list[bool] | None
                      ) -> ExcCodes | None:
        result = await self._dispatch(function_code, start_address, address, count,
                                      current_registers, set_values)
        if self.traffic is not None:
            written = [int(v) for v in set_values] if set_values is not None else None
            if written is not None:
                shown = written
            elif result is None:
                off = address - start_address
                shown = [int(v) for v in current_registers[off:off + count]]
            else:
                shown = []
            self.traffic.record(self.device_id, self.unit_id, self.label,
                                f"{self._clock():%H:%M:%S}", function_code, address, count,
                                shown, written, int(result) if result is not None else None)
        return result

    async def _dispatch(self, function_code: int, start_address: int, address: int, count: int,
                        current_registers: list[int], set_values: list[int] | list[bool] | None
                        ) -> ExcCodes | None:
        now = self._clock()
        self.stats.last_access = now
        touch = getattr(self.runtime, "touch", None)
        if touch:  # devices with a communication watchdog (remote I/O)
            touch(time.monotonic())
        fcs = self.profile.supported_fcs
        if fcs is not None and function_code not in fcs:
            self.stats.errors += 1
            self.stats.note(f"{now:%H:%M:%S} función {function_code} no soportada (excepción 01)")
            return ExcCodes.ILLEGAL_FUNCTION
        if function_code in _BIT_FC_TABLE:
            return self._handle_bits(function_code, address, current_registers, set_values, now)
        table = _FC_TABLE.get(function_code)
        if table is None:
            return None
        if set_values is not None and function_code in _WRITE_FCS:
            return self._handle_write(table, address, [int(v) for v in set_values], now)
        if not self.profile.read_allowed(table, address, count):
            self.stats.errors += 1
            self.stats.note(f"{now:%H:%M:%S} lectura {address}+{count} cruza bloque "
                            f"(excepción 02)")
            return ExcCodes.ILLEGAL_ADDRESS
        self.stats.reads += 1
        image = self.image[table]
        offset = address - start_address
        for k in range(count):
            current_registers[offset + k] = image.get(address + k, 0)
        return None

    def _handle_bits(self, function_code: int, address: int, current_registers: list[int],
                     set_values, now: datetime) -> ExcCodes | None:
        table = _BIT_FC_TABLE[function_code]
        if table not in self.bits:
            return None  # device without bit tables: zeros
        if set_values is not None and function_code in _BIT_WRITE_FCS:
            self.stats.writes += 1
            values = [bool(v) for v in set_values]
            try:
                self.profile.on_bit_write(address, values, self.runtime, now)
            except WriteRejected as exc:
                self.stats.errors += 1
                self.stats.note(f"{now:%H:%M:%S} coil {address} rechazada (excepción 03): {exc}")
                return ExcCodes.ILLEGAL_VALUE
            self.stats.note(f"{now:%H:%M:%S} escritura coil {address} = "
                            f"{','.join(str(int(v)) for v in values)}")
            self.refresh(now)  # coil writes also change register images (e.g. DO words)
            return None
        self.stats.reads += 1
        current_registers[:] = _pack_bits(self.bits[table], len(current_registers))
        return None

    def _handle_write(self, table: Table, address: int, words: list[int],
                      now: datetime) -> ExcCodes | None:
        self.stats.writes += 1
        points = self.profile.map.writable_points_in(table, address, len(words))
        try:
            for p in points:
                off = p.address - address
                value = p.decode(words[off:off + p.size])
                self.profile.on_write(p, value, self.runtime, now)
                shown = f"{value:g}" if isinstance(value, float) else str(value)
                self.stats.note(f"{now:%H:%M:%S} escritura {p.name}@{p.address} = {shown}")
            self.profile.commit_write(self.runtime, now)
        except WriteRejected as exc:
            self.stats.errors += 1
            self.stats.note(f"{now:%H:%M:%S} rechazada (excepción 03): {exc}")
            self.refresh(now)  # error registers (e.g. "wrong datum received") change at once
            return ExcCodes.ILLEGAL_VALUE
        for k, w in enumerate(words):
            self.image[table][address + k] = w & 0xFFFF
        return None
