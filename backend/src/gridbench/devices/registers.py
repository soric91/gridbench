"""Declarative register maps: points → 16-bit registers and back."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Literal

Table = Literal["hr", "ir"]
DType = Literal["u16", "i16", "u32", "i32", "f32", "f64", "u64", "str"]

_SIZE = {"u16": 1, "i16": 1, "u32": 2, "i32": 2, "f32": 2, "f64": 4, "u64": 4}
SENTINEL = {"u16": 0xFFFF, "i16": 0x8000, "u32": 0xFFFFFFFF, "i32": 0x80000000}


@dataclass(frozen=True)
class Point:
    name: str
    table: Table
    address: int
    dtype: DType
    gain: float = 1.0          # raw = value × gain (Huawei "gain" convention)
    unit: str = ""
    access: Literal["r", "rw", "w"] = "r"
    description: str = ""
    length: int = 0            # registers, only for str
    little_words: bool = False  # CDAB word order (e.g. Sungrow U32)
    verify: bool = False       # address/scale still marked VERIFICAR

    @property
    def size(self) -> int:
        return self.length if self.dtype == "str" else _SIZE[self.dtype]

    def encode(self, value: float | str | None) -> list[int]:
        if self.dtype == "str":
            raw = str(value or "").encode("ascii", "replace")[: self.length * 2]
            raw = raw.ljust(self.length * 2, b"\x00")
            return [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw), 2)]
        if value is None:
            return self._words(SENTINEL.get(self.dtype, 0))
        if self.dtype == "f32":
            word = struct.unpack(">I", struct.pack(">f", float(value) * self.gain))[0]
            return self._words(word)
        if self.dtype == "f64":
            return self._words(struct.unpack(">Q", struct.pack(">d", float(value) * self.gain))[0])
        return self._words(self._to_int(float(value) * self.gain))

    def decode(self, regs: list[int]) -> float | str:
        if self.dtype == "str":
            data = b"".join(r.to_bytes(2, "big") for r in regs)
            return data.rstrip(b"\x00 ").decode("ascii", "replace")
        words = list(reversed(regs)) if self.little_words else list(regs)
        raw = 0
        for w in words:
            raw = (raw << 16) | (w & 0xFFFF)
        if self.dtype == "f32":
            return struct.unpack(">f", struct.pack(">I", raw))[0] / self.gain
        if self.dtype == "f64":
            return struct.unpack(">d", struct.pack(">Q", raw))[0] / self.gain
        if self.dtype in ("i16", "i32"):
            bits = 16 * self.size
            if raw & (1 << (bits - 1)):
                raw -= 1 << bits
        return raw / self.gain

    def _to_int(self, v: float) -> int:
        bits = 16 * self.size
        n = int(round(v))
        if self.dtype.startswith("i"):
            lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
            return max(lo, min(hi, n)) & ((1 << bits) - 1)
        return max(0, min((1 << bits) - 1, n))

    def _words(self, raw: int) -> list[int]:
        words = [(raw >> (16 * k)) & 0xFFFF for k in reversed(range(self.size))]
        return list(reversed(words)) if self.little_words else words


def reserved_fill(points: list[Point], ranges: list[tuple[Table, int, int]]) -> list[Point]:
    """Reserved registers (read as 0) inside ranges the real device answers in one block."""
    taken = {(p.table, p.address + k) for p in points for k in range(p.size)}
    extra = [Point(f"reserved_{t}_{a}", t, a, "u16", description="Reservado")
             for t, start, end in ranges for a in range(start, end + 1) if (t, a) not in taken]
    return points + extra


class RegisterMap:
    def __init__(self, points: list[Point], fill: list[tuple[Table, int, int]] | None = None) -> None:
        points = reserved_fill(points, fill) if fill else points
        self.points = sorted(points, key=lambda p: (p.table, p.address))
        self._by_name = {p.name: p for p in self.points}
        self._check_overlaps()

    def point(self, name: str) -> Point:
        return self._by_name[name]

    def encode(self, values: dict[str, float | str | None]) -> dict[Table, dict[int, int]]:
        image: dict[Table, dict[int, int]] = {"hr": {}, "ir": {}}
        for p in self.points:
            if p.name not in values:
                continue
            for k, word in enumerate(p.encode(values[p.name])):
                image[p.table][p.address + k] = word
        return image

    def spans(self, table: Table) -> list[tuple[int, int]]:
        """Contiguous (start, count) ranges; reads outside them get exception 02."""
        addrs = sorted({p.address + k for p in self.points if p.table == table
                        for k in range(p.size)})
        spans: list[tuple[int, int]] = []
        for a in addrs:
            if spans and spans[-1][0] + spans[-1][1] == a:
                spans[-1] = (spans[-1][0], spans[-1][1] + 1)
            else:
                spans.append((a, 1))
        return spans

    def writable_points_in(self, table: Table, start: int, count: int) -> list[Point]:
        end = start + count
        return [p for p in self.points if p.table == table and p.access != "r"
                and p.address >= start and p.address + p.size <= end]

    def readonly_addresses(self, table: Table) -> set[int]:
        return {p.address + k for p in self.points if p.table == table and p.access == "r"
                for k in range(p.size)}

    def _check_overlaps(self) -> None:
        seen: dict[tuple[str, int], str] = {}
        for p in self.points:
            for k in range(p.size):
                key = (p.table, p.address + k)
                if key in seen:
                    raise ValueError(f"Register overlap {key}: {seen[key]} / {p.name}")
                seen[key] = p.name
