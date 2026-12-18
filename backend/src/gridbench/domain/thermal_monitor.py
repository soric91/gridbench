"""Tecsystem NT935 AD temperature monitor (4 × Pt100) on a transformer, and the thermal model
that feeds it.

Reference: Tecsystem "NT935 Instruction manual" 1MN0102 (NT935 BASIC / NT935 AD).
  - 4 Pt100 inputs: CH1–CH3 windings, CH4 optional (core / ambient), disabled by default.
  - Relays ALARM, TRIP (SPDT), FAULT (SPST), FAN1 (CH1–3), FAN2 (CH4).
  - Factory settings: CH1–3 alarm 90 °C / trip 119 °C, CH4 120 / 140 °C, FAN1 on 70 / off 60 °C,
    FAN2 on 45 / off 35 °C, fail-safe ALARM NO, TRIP NO, FAULT YES, 4–20 mA SCAN,
    Modbus address 1, 19 200 bit/s, parity EVEN.
  - Only the AD version has RS-485 Modbus RTU: one control method → Modbus RTU only.
The NT935 is for dry-type (cast resin) transformers; the thermal model below is the dry-type
one (IEC 60076-12 style). Using it on an oil transformer of the catalogue is a test setup.
"""

from __future__ import annotations

import math
import random

from typing import Literal

from pydantic import BaseModel, Field

from .transport import TransportConfig

# Thermal model (dry type, class F). VERIFICAR against the transformer test report.
RATED_WINDING_RISE_K = 100.0   # average winding rise at rated load (class F 155 °C)
LOAD_EXPONENT = 1.6            # winding rise ∝ K^1.6 (IEC 60076-12)
CORE_RISE_K = 55.0             # core rise when energized (no-load losses), roughly load-independent
WINDING_TAU_S = 1800.0         # winding thermal time constant
FAN_RATING_GAIN = 1.4          # AF cooling: +40 % rating with fans running
SAFE_MARGIN_K = 10.0           # "safe" mode: model held this far below each alarm threshold
SENSOR_HYST_K = 2.0            # relay release hysteresis (VERIFICAR: not stated in the manual)
FAULTS = ("", "foc", "fcc")    # sensor open circuit / short circuit


class Nt935Settings(BaseModel):
    """Programmable data (manual steps 1–45 / Modbus RW registers)."""

    alarm_c: int = Field(default=90, ge=1, le=240)
    trip_c: int = Field(default=119, ge=1, le=240)
    ch4_enabled: bool = False
    ch4_alarm_c: int = Field(default=120, ge=1, le=240)
    ch4_trip_c: int = Field(default=140, ge=1, le=240)
    fan1_enabled: bool = True     # FAN1 driven by CH1–3
    fan2_enabled: bool = True     # FAN2 driven by CH4
    fan_int: bool = False
    fan1_on_c: int = Field(default=70, ge=1, le=240)
    fan1_off_c: int = Field(default=60, ge=1, le=240)
    fan2_on_c: int = Field(default=45, ge=1, le=240)
    fan2_off_c: int = Field(default=35, ge=1, le=240)
    hfn_h: int = Field(default=0, ge=0, le=200)     # periodic fan test, 0 = no
    fcd: int = Field(default=0, ge=0, le=30)        # fast temperature increase, 0 = no
    voting: bool = False
    failsafe_alarm: bool = False
    failsafe_trip: bool = False
    failsafe_fault: bool = True
    out_420: int = Field(default=5, ge=0, le=5)     # 0 hot, 1–4 channel, 5 scan


class Nt935Config(BaseModel):
    transport: TransportConfig
    # safe (default): thermal model capped below the alarm thresholds, fans still work;
    # model: free physics (overload can alarm/trip). Manual per-channel forcing overrides both.
    mode: Literal["safe", "model"] = "safe"
    settings: Nt935Settings = Field(default_factory=Nt935Settings)


def check_settings(s: Nt935Settings) -> int:
    """ILLEGAL_DATA code of register 7 (0 = valid)."""
    if s.trip_c <= s.alarm_c:
        return 1
    if s.ch4_enabled and s.ch4_trip_c <= s.ch4_alarm_c:
        return 4
    if s.fan1_on_c <= s.fan1_off_c:
        return 17
    if s.fan2_on_c <= s.fan2_off_c:
        return 18
    return 0


class Nt935Runtime:
    """Monitor state machine plus the transformer thermal model it measures."""

    def __init__(self, cfg: Nt935Config, seed: int, ambient_c: float = 25.0) -> None:
        self.cfg = cfg
        rng = random.Random(seed)
        self.bias = [rng.uniform(-2.0, 2.0) for _ in range(3)]   # hottest leg differs
        self.winding = [ambient_c] * 3       # true temperatures (model)
        self.core = ambient_c
        self.override: list[float | None] = [None] * 4
        self.fault = [""] * 4
        self.temps = [0.0] * 4
        self.tmax = [0.0] * 4
        self.alarm = [False] * 4
        self.trip = [False] * 4
        self.story = [0] * 4                 # latched TRIP/ALARM/FOC/FCC bits
        self.fan1 = self.fan2 = False
        self.reset_flag = True               # "RESET has taken place" (info register bit 0)
        self.cpu_error = 0
        self.last_error = 0                  # register 7
        self.changed = False

    @property
    def settings(self) -> Nt935Settings:
        return self.cfg.settings

    # ------------------------------------------------------------------ physics
    def step(self, dt: float, ambient_c: float, load_pu: float, energized: bool) -> None:
        s = self.settings
        k = load_pu / (FAN_RATING_GAIN if self.fan1 else 1.0)
        a = 1 - math.exp(-dt / WINDING_TAU_S) if dt > 0 else 0.0
        for i in range(3):
            target = ambient_c + (RATED_WINDING_RISE_K * k ** LOAD_EXPONENT + self.bias[i]
                                  + (8.0 if energized else 0.0))
            self.winding[i] += (target - self.winding[i]) * a
        core_target = ambient_c + (CORE_RISE_K if energized else 0.0)
        self.core += (core_target - self.core) * a
        self._measure()
        self._relays(s)

    def _measure(self) -> None:
        true = self.winding + [self.core]
        for i in range(4):
            if i == 3 and not self.settings.ch4_enabled:
                self.temps[3] = 0.0
                continue
            if self.fault[i]:
                self.temps[i] = 0.0          # value during sensor fault: VERIFICAR
                self.story[i] |= 0x02 if self.fault[i] == "foc" else 0x01
                continue
            t = self.override[i] if self.override[i] is not None else self._safe(i, true[i])
            self.temps[i] = max(-48.0, min(240.0, t))
            self.tmax[i] = max(self.tmax[i], self.temps[i])

    def _safe(self, i: int, t: float) -> float:
        if self.cfg.mode != "safe":
            return t
        s = self.settings
        alarm = s.ch4_alarm_c if i == 3 else s.alarm_c
        return min(t, alarm - SAFE_MARGIN_K)

    def _relays(self, s: Nt935Settings) -> None:
        for i in range(4):
            if i == 3 and not s.ch4_enabled or self.fault[i]:
                self.alarm[i] = self.trip[i] = False
                continue
            al, tr = (s.ch4_alarm_c, s.ch4_trip_c) if i == 3 else (s.alarm_c, s.trip_c)
            t = self.temps[i]
            self.alarm[i] = t >= al or (self.alarm[i] and t > al - SENSOR_HYST_K)
            self.trip[i] = t >= tr or (self.trip[i] and t > tr - SENSOR_HYST_K)
            self.story[i] |= (0x20 if self.alarm[i] else 0) | (0x40 if self.trip[i] else 0)
        hot = max(self.temps[:3])
        if s.fan1_enabled:
            self.fan1 = hot >= s.fan1_on_c or (self.fan1 and hot > s.fan1_off_c)
        else:
            self.fan1 = False
        t4 = self.temps[3]
        self.fan2 = s.fan2_enabled and s.ch4_enabled and (
            t4 >= s.fan2_on_c or (self.fan2 and t4 > s.fan2_off_c))

    # ------------------------------------------------------------------ outputs
    @property
    def any_alarm(self) -> bool:
        return any(self.alarm)

    @property
    def any_trip(self) -> bool:
        return any(self.trip)

    @property
    def any_fault(self) -> bool:
        return any(self.fault[:3]) or (self.settings.ch4_enabled and bool(self.fault[3])) \
            or self.cpu_error != 0

    def channel_status(self, i: int) -> int:
        """CHn STATUS: b0 FCC, b1 FOC, b2 FCD, b3 FAN_1, b4 FAN_2, b5 ALARM, b6 TRIP."""
        return ((self.fault[i] == "fcc") | (self.fault[i] == "foc") << 1
                | (self.fan1 and i < 3) << 3 | (self.fan2 and i == 3) << 4
                | self.alarm[i] << 5 | self.trip[i] << 6)

    def relay_status(self) -> int:
        """Coil energizing: b0 FAN1, b1 FAN2, b2 ALARM, b3 TRIP, b4 FAULT (fail-safe inverts)."""
        s = self.settings
        alarm = self.any_alarm != s.failsafe_alarm
        trip = self.any_trip != s.failsafe_trip
        fault = self.any_fault != s.failsafe_fault
        return self.fan1 | self.fan2 << 1 | alarm << 2 | trip << 3 | fault << 4

    def out_ma(self) -> float:
        """4–20 mA, range 0–240 °C: I = T/15 + 4 (SCAN shows the hottest here)."""
        s = self.settings
        active = self.temps if s.ch4_enabled else self.temps[:3]
        t = active[s.out_420 - 1] if 1 <= s.out_420 <= len(active) else max(active)
        return max(4.0, min(20.0, t / 15 + 4))

    # ------------------------------------------------------------------ commands
    def command(self, bits: int) -> None:
        if bits & 0x01:
            self.reset_flag = False
        if bits & 0x02:
            self.cpu_error = 0
        if bits & 0x04:
            self.tmax = [0.0] * 4
            self.story = [0] * 4

    def apply_settings(self, new: Nt935Settings) -> None:
        """Valid write: stored in E2PROM, history cleared and the unit resets."""
        self.cfg.settings = new
        self.tmax = [0.0] * 4
        self.story = [0] * 4
        self.reset_flag = True
        self.changed = True
