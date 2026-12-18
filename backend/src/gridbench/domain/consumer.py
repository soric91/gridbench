"""Electrical consumers (house, shop, factory): no Modbus — they only draw P and Q from a bus.

Components:
* general load: daily shape between an operating range, refreshed every `variation_s`;
* motor groups: induction motors with duty cycle, starting transient and PF that falls at
  light load (cos φ ≈ 0.17 no-load, 0.55 @25 %, 0.73 @50 %, 0.80 @75 %, 0.85 @100 % —
  Schneider Electrical Installation Guide, "Practical values of power factor");
* capacitor bank: fixed or automatic (steps, target PF, switching delay); Q ∝ V², so it
  over-compensates (capacitive, quadrant IV) when the inductive load drops;
* reactive windows: time slots with an inductive (welders, furnaces) or capacitive (long
  cables, UPS/LED drivers) contribution randomly inside a kvar range.

Sign convention (load / IEC 62053-23 metering, voltage as reference): P > 0 imported;
Q > 0 inductive (lagging) → quadrant I; Q < 0 capacitive (leading) → quadrant IV.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, time
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .grid import _PROFILE_SHAPES

# Induction motor cos φ vs load fraction (Electrical Installation Guide, typical values)
MOTOR_PF_CURVE = [(0.0, 0.17), (0.25, 0.55), (0.5, 0.73), (0.75, 0.80), (1.0, 0.85)]
# Starting: current × In, duration s, cos φ during start (typical, VERIFICAR per motor)
STARTERS = {"dol": (6.0, 3.0, 0.30), "soft": (3.0, 8.0, 0.40), "vfd": (1.0, 5.0, 0.95)}


def _hhmm(v: str) -> time:
    h, m = v.split(":")
    return time(int(h), int(m))


def _in_window(now: datetime, start: str, end: str) -> bool:
    t, a, b = now.time(), _hhmm(start), _hhmm(end)
    if a == b:                                            # same start and end = all day
        return True
    return a <= t < b if a <= b else (t >= a or t < b)   # windows may cross midnight


HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class MotorGroup(BaseModel):
    name: str = Field(default="Motores", max_length=40)
    count: int = Field(default=1, ge=1, le=50)
    kw: float = Field(default=7.5, gt=0, le=5000, description="Shaft rating of each motor")
    pf_full: float = Field(default=0.85, ge=0.6, le=0.95)
    efficiency: float = Field(default=0.92, ge=0.7, le=0.98)
    load_min_pct: float = Field(default=50, ge=0, le=110)
    load_max_pct: float = Field(default=85, ge=0, le=110)
    starter: Literal["dol", "soft", "vfd"] = "dol"
    on_s: float = Field(default=600, ge=5, le=86400)
    off_s: float = Field(default=300, ge=0, le=86400, description="0 = runs continuously")
    start: str = Field(default="06:00", pattern=HHMM)
    end: str = Field(default="22:00", pattern=HHMM)


class CapacitorBank(BaseModel):
    mode: Literal["off", "fixed", "auto"] = "off"
    kvar: float = Field(default=0, ge=0, le=20000)
    steps: int = Field(default=4, ge=1, le=12)
    target_pf: float = Field(default=0.97, ge=0.85, le=1.0)
    step_delay_s: float = Field(default=30, ge=1, le=600)


class ReactiveWindow(BaseModel):
    kind: Literal["inductive", "capacitive"] = "inductive"
    start: str = Field(default="08:00", pattern=HHMM)
    end: str = Field(default="12:00", pattern=HHMM)
    kvar_min: float = Field(default=0, ge=0, le=20000)
    kvar_max: float = Field(default=10, ge=0, le=20000)
    change_s: float = Field(default=60, ge=1, le=3600)

    @model_validator(mode="after")
    def _range(self) -> ReactiveWindow:
        if self.kvar_max < self.kvar_min:
            raise ValueError("kvar máx < kvar mín")
        return self


class ConsumerConfig(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=60)
    bus_id: str
    kind: Literal["residencial", "comercial", "industrial", "constante"] = "residencial"
    phase: Literal["3P", "A", "B", "C"] = "3P"
    min_kw: float = Field(default=0.3, ge=0, le=50000, description="Operating range, low end")
    max_kw: float = Field(default=4.0, ge=0, le=50000, description="Operating range, high end")
    peak_kw: float = Field(default=6.0, gt=0, le=100000, description="Demand cap (tope)")
    pf_general: float = Field(default=0.97, ge=0.7, le=1.0)
    variation_s: float = Field(default=30, ge=1, le=3600, description="How often the load changes")
    variability_pct: float = Field(default=10, ge=0, le=60)
    motors: list[MotorGroup] = Field(default_factory=list, max_length=10)
    capacitors: CapacitorBank = Field(default_factory=CapacitorBank)
    windows: list[ReactiveWindow] = Field(default_factory=list, max_length=10)
    enabled: bool = True

    @model_validator(mode="after")
    def _ranges(self) -> ConsumerConfig:
        if self.max_kw < self.min_kw:
            raise ValueError("Rango de operación: máx < mín")
        for m in self.motors:
            if m.load_max_pct < m.load_min_pct:
                raise ValueError(f"{m.name}: carga máx < mín")
        return self


def motor_pf(load: float, pf_full: float) -> float:
    """Interpolated cos φ at a load fraction, scaled to the motor's full-load PF."""
    load = max(0.0, min(1.1, load))
    pts = MOTOR_PF_CURVE
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if load <= x1:
            pf = y0 + (y1 - y0) * (load - x0) / (x1 - x0)
            break
    else:
        pf = pts[-1][1]
    return min(0.99, pf * pf_full / 0.85)


def quadrant(p: float, q: float) -> int:
    """IEC metering quadrant: I +P+Q, II −P+Q, III −P−Q, IV +P−Q (0 = no flow)."""
    if abs(p) < 1e-6 and abs(q) < 1e-6:
        return 0
    if p >= 0:
        return 1 if q >= 0 else 4
    return 2 if q >= 0 else 3


class _Motor:
    def __init__(self, rng: random.Random) -> None:
        self.on = False
        self.timer = rng.uniform(0, 30)       # stagger the first start
        self.start_left = 0.0
        self.load = 0.0


class ConsumerRuntime:
    def __init__(self, cfg: ConsumerConfig) -> None:
        self.cfg = cfg
        self.rng = random.Random(cfg.id)
        self.p_kw = self.q_kvar = 0.0
        self.parts: dict[str, tuple[float, float]] = {}
        self.limited = False
        self.motors_running = 0
        self._noise = 0.0
        self._noise_t = 0.0
        self._general = 0.0
        self._motors = [[_Motor(self.rng) for _ in range(g.count)] for g in cfg.motors]
        self._caps_on = 0
        self._cap_t = 0.0
        self._win_val = [0.0] * len(cfg.windows)
        self._win_t = [0.0] * len(cfg.windows)

    # ------------------------------------------------------------------ step
    def step(self, now: datetime, dt: float, live: bool, v_pu: float) -> None:
        if not live or not self.cfg.enabled:
            self.p_kw = self.q_kvar = 0.0
            self.parts = {}
            self.motors_running = 0
            for group in self._motors:          # supply lost: motors stop, restart later
                for m in group:
                    m.on, m.start_left = False, 0.0
            self._caps_on = 0
            return
        gp, gq = self._general_load(now, dt)
        mp, mq = self._motor_load(now, dt)
        wq = self._window_q(now, dt)
        cq = self._capacitors(dt, gp + mp, gq + mq + wq, v_pu)
        p = gp + mp
        self.limited = p > self.cfg.peak_kw
        if self.limited:                      # demand cap: shed the general load first
            cut = min(gp, p - self.cfg.peak_kw)
            ratio = (gp - cut) / gp if gp > 0 else 0.0
            gp, gq = gp * ratio, gq * ratio
            p = gp + mp
        self.p_kw, self.q_kvar = p, gq + mq + wq + cq
        self.parts = {"general": (gp, gq), "motors": (mp, mq), "windows": (0.0, wq),
                      "capacitors": (0.0, cq)}

    def _general_load(self, now: datetime, dt: float) -> tuple[float, float]:
        c = self.cfg
        self._noise_t -= dt
        if self._noise_t <= 0:
            self._noise_t = c.variation_s
            self._noise = self.rng.uniform(-1, 1) * c.variability_pct / 100
        shape = _PROFILE_SHAPES[c.kind]
        h = now.hour + now.minute / 60
        i0 = int(h) % 24
        factor = shape[i0] + (shape[(i0 + 1) % 24] - shape[i0]) * (h - int(h))
        target = (c.min_kw + (c.max_kw - c.min_kw) * factor) * (1 + self._noise)
        target = max(c.min_kw * 0.5, target)
        tau = max(1.0, c.variation_s / 4)    # appliances switch, not jump: first-order lag
        self._general += (target - self._general) * min(1.0, dt / tau)
        p = max(0.0, self._general)
        return p, p * math.tan(math.acos(c.pf_general))

    def _motor_load(self, now: datetime, dt: float) -> tuple[float, float]:
        p_tot = q_tot = 0.0
        self.motors_running = 0
        for g, group in zip(self.cfg.motors, self._motors):
            window = _in_window(now, g.start, g.end)
            for m in group:
                p, q = self._motor_step(g, m, window, dt)
                p_tot += p
                q_tot += q
        return p_tot, q_tot

    def _motor_step(self, g: MotorGroup, m: _Motor, window: bool, dt: float) -> tuple[float, float]:
        mult, start_s, pf_start = STARTERS[g.starter]
        m.timer -= dt
        if not window:
            m.on, m.start_left = False, 0.0
        elif m.timer <= 0:
            continuous = g.off_s == 0
            m.on = True if continuous else not m.on
            m.timer = 1e9 if continuous else (g.on_s if m.on else g.off_s) * self.rng.uniform(0.8, 1.2)
            if m.on:
                m.start_left = start_s
                m.load = self.rng.uniform(g.load_min_pct, g.load_max_pct) / 100
        if not m.on:
            return 0.0, 0.0
        self.motors_running += 1
        p_in = g.kw * m.load / g.efficiency
        if m.start_left > 0:
            m.start_left -= dt
            if g.starter == "vfd":                 # ramps up, no inrush
                frac = 1 - max(0.0, m.start_left) / start_s
                return p_in * frac, p_in * frac * math.tan(math.acos(pf_start))
            s = g.kw / (g.efficiency * g.pf_full) * mult
            return s * pf_start, s * math.sin(math.acos(pf_start))
        pf = 0.95 if g.starter == "vfd" else motor_pf(m.load, g.pf_full)
        return p_in, p_in * math.tan(math.acos(pf))

    def _window_q(self, now: datetime, dt: float) -> float:
        q = 0.0
        for k, w in enumerate(self.cfg.windows):
            if not _in_window(now, w.start, w.end):
                self._win_val[k], self._win_t[k] = 0.0, 0.0
                continue
            self._win_t[k] -= dt
            if self._win_t[k] <= 0:
                self._win_t[k] = w.change_s
                self._win_val[k] = self.rng.uniform(w.kvar_min, w.kvar_max)
            q += self._win_val[k] * (1 if w.kind == "inductive" else -1)
        return q

    def _capacitors(self, dt: float, p: float, q_ind: float, v_pu: float) -> float:
        b = self.cfg.capacitors
        if b.mode == "off" or b.kvar <= 0:
            self._caps_on = 0
            return 0.0
        step_kvar = b.kvar / b.steps
        if b.mode == "fixed":
            self._caps_on = b.steps
        else:                                   # automatic controller, one step per delay
            self._cap_t -= dt
            if self._cap_t <= 0:
                self._cap_t = b.step_delay_s
                needed = q_ind - p * math.tan(math.acos(b.target_pf))
                want = max(0, min(b.steps, round(needed / step_kvar)))
                self._caps_on += (want > self._caps_on) - (want < self._caps_on)
        return -self._caps_on * step_kvar * v_pu ** 2

    # ------------------------------------------------------------------ views
    @property
    def pf(self) -> float:
        s = math.hypot(self.p_kw, self.q_kvar)
        return self.p_kw / s if s > 1e-9 else 1.0

    @property
    def caps_on(self) -> int:
        return self._caps_on

    def phase_split(self, n_phases: int) -> tuple[list[float], list[float]]:
        """P, Q (W, var) per phase of the bus."""
        p, q = self.p_kw * 1000, self.q_kvar * 1000
        if self.cfg.phase == "3P":
            return ([p / n_phases if k < n_phases else 0.0 for k in range(3)],
                    [q / n_phases if k < n_phases else 0.0 for k in range(3)])
        k = "ABC".index(self.cfg.phase)
        return ([p if i == k else 0.0 for i in range(3)], [q if i == k else 0.0 for i in range(3)])
