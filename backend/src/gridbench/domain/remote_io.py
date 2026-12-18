"""Decowell EX-1130 Modbus TCP coupler with EX-series I/O modules (remote I/O).

Process image follows the physical slot order (Decowell article "EX-1130 Modbus TCP process
data mapping and fail-safe output planning", 2026-09-04):
  - digital channels packed in slot order: DI bits 0..8191 (FC02), DO bits 32768..40959 (FC01/05/15)
  - words in slot order: inputs 0..511 (FC04), outputs 2048..2559 (FC03/06/16)
  - 8/16-ch digital = 1 word, 32-ch = 2; 4-ch analog = 4 words, 8-ch = 8.
Fail-safe: no Modbus request for the watchdog time (4384 ×10 ms, 0 = off) or the connection
timeout (4401 s) → outputs follow 4405 (0x0000 clear, 0x0002 hold last value).
Channel counts / analog ranges / raw scaling of the modules are not published: VERIFICAR.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .transport import TransportConfig

DI_BIT_BASE, DO_BIT_BASE = 0, 32768
IN_REG_BASE, OUT_REG_BASE = 0, 2048
MAX_MODULES = 32
ANALOG_FULL_SCALE = 32767  # raw value at the top of the range (VERIFICAR)
ACTION_CLEAR, ACTION_HOLD = 0x0000, 0x0002

Kind = Literal["di", "do", "ai", "ao"]


@dataclass(frozen=True)
class IoModuleSpec:
    key: str
    kind: Kind
    channels: int
    label: str
    lo: float = 0.0        # analog range (engineering units)
    hi: float = 0.0
    unit: str = ""

    @property
    def words(self) -> int:
        if self.kind in ("di", "do"):
            return 2 if self.channels > 16 else 1
        return self.channels


IO_MODULES: dict[str, IoModuleSpec] = {m.key: m for m in [
    IoModuleSpec("EX-200H", "di", 16, "16 DI 24 VDC (VERIFICAR canales)"),
    IoModuleSpec("EX-300H", "do", 16, "16 DO 24 VDC 0,5 A (VERIFICAR canales)"),
    IoModuleSpec("EX-4014", "ai", 4, "4 AI 4–20 mA (VERIFICAR rango)", 4.0, 20.0, "mA"),
    IoModuleSpec("EX-5014", "ao", 4, "4 AO 4–20 mA (VERIFICAR rango)", 4.0, 20.0, "mA"),
]}
DEFAULT_RAIL = ["EX-200H", "EX-300H", "EX-4014", "EX-5014"]


class RemoteIoConfig(BaseModel):
    id: str
    in_service: bool = True   # False = out of service: kept in the plant, not simulated
    name: str
    modules: list[str] = Field(default_factory=lambda: list(DEFAULT_RAIL))
    transport: TransportConfig
    watchdog_10ms: int = Field(default=0, ge=0, le=65535)      # 4384, 0 = off (VERIFICAR default)
    timeout_s: int = Field(default=30, ge=0, le=65535)         # 4401
    fail_action: int = ACTION_CLEAR                            # 4405
    inputs: dict[str, float] = Field(default_factory=dict)     # "slot:ch" → DI 0/1, AI eng. value

    @field_validator("modules")
    @classmethod
    def _check_modules(cls, v: list[str]) -> list[str]:
        if not 1 <= len(v) <= MAX_MODULES:
            raise ValueError(f"entre 1 y {MAX_MODULES} módulos")
        bad = [m for m in v if m not in IO_MODULES]
        if bad:
            raise ValueError(f"módulo desconocido: {', '.join(bad)}")
        return v

    @field_validator("fail_action")
    @classmethod
    def _check_action(cls, v: int) -> int:
        if v not in (ACTION_CLEAR, ACTION_HOLD):
            raise ValueError("4405: 0 apagar salidas / 2 mantener último valor")
        return v


@dataclass
class SlotLayout:
    slot: int              # 1-based physical position
    spec: IoModuleSpec
    word: int              # first register (input or output image)
    bit: int | None        # first bit address (digital only)


def build_layout(modules: list[str]) -> list[SlotLayout]:
    """Addresses by physical order — moving a module moves every address after it."""
    out: list[SlotLayout] = []
    in_word, out_word, di_bit, do_bit = IN_REG_BASE, OUT_REG_BASE, DI_BIT_BASE, DO_BIT_BASE
    for k, key in enumerate(modules, start=1):
        spec = IO_MODULES[key]
        if spec.kind in ("di", "ai"):
            word, in_word = in_word, in_word + spec.words
        else:
            word, out_word = out_word, out_word + spec.words
        bit = None
        if spec.kind == "di":
            bit, di_bit = di_bit, di_bit + spec.channels
        elif spec.kind == "do":
            bit, do_bit = do_bit, do_bit + spec.channels
        out.append(SlotLayout(k, spec, word, bit))
    return out


def to_raw(spec: IoModuleSpec, value: float) -> int:
    span = spec.hi - spec.lo
    frac = min(1.0, max(0.0, (value - spec.lo) / span)) if span else 0.0
    return round(frac * ANALOG_FULL_SCALE)


def from_raw(spec: IoModuleSpec, raw: int) -> float:
    return spec.lo + (spec.hi - spec.lo) * min(raw, ANALOG_FULL_SCALE) / ANALOG_FULL_SCALE


@dataclass
class RemoteIoRuntime:
    cfg: RemoteIoConfig
    layout: list[SlotLayout] = field(init=False)
    outputs: dict[int, list[int]] = field(default_factory=dict)  # slot → DO 0/1 or AO raw
    last_request: float | None = None   # monotonic s of the last Modbus request
    started_at: float = 0.0
    tripped: str | None = None          # None, "watchdog" or "timeout"
    driven: dict[str, float] = field(default_factory=dict)  # DI wired to field devices
    counter: int = 0
    changed: bool = False

    def __post_init__(self) -> None:
        self.layout = build_layout(self.cfg.modules)
        for s in self.layout:
            if s.spec.kind in ("do", "ao"):
                self.outputs[s.slot] = [0] * s.spec.channels

    # ---------------------------------------------------------------- inputs
    def input_value(self, s: SlotLayout, ch: int) -> float:
        key = f"{s.slot}:{ch}"
        if key in self.driven:
            return self.driven[key]
        default = s.spec.lo if s.spec.kind == "ai" else 0.0
        return self.cfg.inputs.get(f"{s.slot}:{ch}", default)

    def input_words(self) -> dict[int, int]:
        words: dict[int, int] = {}
        for s in self.layout:
            if s.spec.kind == "di":
                bits = [self.input_value(s, c) >= 0.5 for c in range(s.spec.channels)]
                for w in range(s.spec.words):
                    words[s.word + w] = sum(1 << i for i, b in enumerate(bits[w * 16:(w + 1) * 16]) if b)
            elif s.spec.kind == "ai":
                for c in range(s.spec.channels):
                    words[s.word + c] = to_raw(s.spec, self.input_value(s, c))
        return words

    def di_bits(self) -> list[bool]:
        return [self.input_value(s, c) >= 0.5 for s in self.layout if s.spec.kind == "di"
                for c in range(s.spec.channels)]

    # ---------------------------------------------------------------- outputs
    def output_words(self) -> dict[int, int]:
        words: dict[int, int] = {}
        for s in self.layout:
            vals = self.outputs.get(s.slot)
            if vals is None:
                continue
            if s.spec.kind == "do":
                for w in range(s.spec.words):
                    words[s.word + w] = sum(1 << i for i, v in enumerate(vals[w * 16:(w + 1) * 16]) if v)
            else:
                for c, v in enumerate(vals):
                    words[s.word + c] = v
        return words

    def do_bits(self) -> list[bool]:
        return [bool(v) for s in self.layout if s.spec.kind == "do" for v in self.outputs[s.slot]]

    def output_bit(self, key: str) -> bool:
        """DO channel "slot:ch" state; False when it does not exist."""
        slot, ch = (int(x) for x in key.split(":"))
        vals = self.outputs.get(slot)
        return bool(vals[ch]) if vals is not None and ch < len(vals) else False

    def write_word(self, address: int, raw: int) -> bool:
        """Output image write; False when the address belongs to no output module."""
        for s in self.layout:
            if s.spec.kind not in ("do", "ao") or not s.word <= address < s.word + s.spec.words:
                continue
            off = address - s.word
            if s.spec.kind == "do":
                for i in range(16):
                    ch = off * 16 + i
                    if ch < s.spec.channels:
                        self.outputs[s.slot][ch] = (raw >> i) & 1
            else:
                self.outputs[s.slot][off] = min(raw & 0xFFFF, ANALOG_FULL_SCALE)
            self.tripped = None
            return True
        return False

    def write_do_bit(self, index: int, value: bool) -> bool:
        for s in self.layout:
            if s.spec.kind == "do" and s.bit is not None and \
                    s.bit - DO_BIT_BASE <= index < s.bit - DO_BIT_BASE + s.spec.channels:
                self.outputs[s.slot][index - (s.bit - DO_BIT_BASE)] = int(value)
                self.tripped = None
                return True
        return False

    # ---------------------------------------------------------------- fail-safe
    def step(self, now_s: float) -> None:
        self.counter = (self.counter + 1) & 0xFFFF
        ref = self.last_request if self.last_request is not None else self.started_at
        idle = now_s - ref
        if self.tripped is None:
            if self.cfg.watchdog_10ms and idle > self.cfg.watchdog_10ms / 100:
                self._trip("watchdog")
            elif self.cfg.timeout_s and self.last_request is not None and idle > self.cfg.timeout_s:
                self._trip("timeout")

    def watchdog_now(self, now_s: float) -> int:
        """4144: remaining watchdog time ×10 ms."""
        if not self.cfg.watchdog_10ms:
            return 0
        ref = self.last_request if self.last_request is not None else self.started_at
        left = self.cfg.watchdog_10ms - (now_s - ref) * 100
        return max(0, int(left))

    def touch(self, now_s: float) -> None:
        """Any Modbus request retriggers the watchdog and the connection timeout."""
        self.last_request = now_s

    def restart_watchdog(self, now_s: float) -> None:
        self.last_request = now_s
        self.tripped = None

    def _trip(self, why: str) -> None:
        self.tripped = why
        if self.cfg.fail_action == ACTION_CLEAR:
            for vals in self.outputs.values():
                vals[:] = [0] * len(vals)

    @property
    def status_word(self) -> int:
        """4108: bit0 run, bit1 watchdog expired, bit2 connection timeout (layout VERIFICAR)."""
        return 1 | (2 if self.tripped == "watchdog" else 0) | (4 if self.tripped == "timeout" else 0)
