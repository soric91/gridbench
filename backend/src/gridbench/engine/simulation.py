"""Simulation engine: owns runtimes, runs the tick loop, keeps Modbus images fresh."""

from __future__ import annotations

import asyncio
import logging
import random
import math
import time
from collections import deque
from dataclasses import dataclass, field

from ..devices.catalog import (BESS, INVERTERS, METERS, SENSORS, BessSpec, InverterSpec, MeterSpec,
                               SensorSpec)
from ..devices.factory import battery_profile, inverter_profile, meter_profile
from ..devices.profiles.breaker import BreakerProfile
from ..devices.profiles.schneider_bscm import SchneiderBscmProfile
from ..devices.profiles.abb_ref615 import AbbRef615Profile
from ..devices.switchgear import SWITCHGEAR
from ..devices.profiles.ex1130 import Ex1130Profile
from ..domain.remote_io import RemoteIoConfig, RemoteIoRuntime
from ..domain.transformer import (TRANSFORMERS, TransformerConfig, TransformerSpec, loading_pct,
                                  lv_voltage_pu)
from ..domain.thermal_monitor import Nt935Runtime
from ..devices.profiles.tecsystem_nt935 import TecsystemNt935Profile
from ..devices.profiles.sensors import sensor_profile
from ..devices.profiles.base import DeviceProfile
from ..domain.battery import BatteryConfig, BatteryRuntime, BusFlow
from ..domain.breaker import (OVERCURRENT_PICKUP, BreakerConfig, BreakerRejected, BreakerRole,
                              BreakerRuntime)
from ..domain.station import StationConfig, StationRuntime, relative_humidity
from ..domain.clock import SimClock
from ..domain.consumer import ConsumerConfig, ConsumerRuntime
from ..domain.connection import Connection, evaluate
from ..domain.grid import (BusConfig, BusDynamics, GridState, build_grid_state, grid_state_at, load_power_kw,
                           phase_count)
from ..domain.inverter import InverterConfig, InverterRuntime
from ..domain.meter import MeterConfig, MeterRuntime
from ..domain.solar import ambient_temperature, clear_sky, plane_of_array, sun_position
from ..domain.weather import CloudModel
from ..modbus.endpoint import DeviceEndpoint
from ..domain.transport import TransportConfig
from .balance import EnergyBalance
from ..modbus.manager import ModbusManager
from .link import EnergyLink, Injection
from .scenario import Scenario, save_scenario

log = logging.getLogger(__name__)

TICK_S = 0.5
BESS_SAVE_S = 30.0  # persist live SOC / counters this often (real seconds)
HISTORY_LEN = 720


@dataclass
class BusSlot:
    cfg: BusConfig
    dyn: BusDynamics
    weights: list[float]
    grid: GridState | None = None
    load_kw: float = 0.0
    load_kvar: float = 0.0
    gen_kw: float = 0.0
    gen_kvar: float = 0.0
    p_phase: list[float] = field(default_factory=lambda: [0.0] * 3)
    q_phase: list[float] = field(default_factory=lambda: [0.0] * 3)
    trafo_kw: float = 0.0     # power taken by transformers fed from this bus (− = export)
    trafo_kvar: float = 0.0
    cons_p: list[float] = field(default_factory=lambda: [0.0] * 3)   # consumers, W per phase
    cons_q: list[float] = field(default_factory=lambda: [0.0] * 3)
    pv_share: float = 0.0     # fraction of this bus's demand met by plant generation


@dataclass
class TransformerSlot:
    cfg: TransformerConfig
    spec: TransformerSpec
    p_kw: float = 0.0         # LV bus import through the transformer (− = PV export to MV)
    q_kvar: float = 0.0
    monitor: Nt935Runtime | None = None
    monitor_profile: DeviceProfile | None = None
    monitor_endpoint: DeviceEndpoint | None = None


@dataclass
class InverterSlot:
    cfg: InverterConfig
    spec: InverterSpec
    runtime: InverterRuntime
    profile: DeviceProfile
    endpoint: DeviceEndpoint
    conn: Connection | None = None
    poa: list[float] = field(default_factory=list)


@dataclass
class MeterSlot:
    cfg: MeterConfig
    spec: MeterSpec
    runtime: MeterRuntime
    profile: DeviceProfile
    endpoint: DeviceEndpoint


@dataclass
class BreakerSlot:
    cfg: BreakerConfig
    runtime: BreakerRuntime
    profile: DeviceProfile | None      # None: hard-wired reference (no Modbus)
    endpoint: DeviceEndpoint | None
    io_prev: tuple[bool, bool] | None = None  # last (close_do, open_do) seen


@dataclass
class BatterySlot:
    cfg: BatteryConfig
    spec: BessSpec
    runtime: BatteryRuntime
    profile: DeviceProfile
    endpoint: DeviceEndpoint


@dataclass
class StationSlot:
    cfg: StationConfig
    spec: SensorSpec
    runtime: StationRuntime
    profile: DeviceProfile
    endpoint: DeviceEndpoint


@dataclass
class RemoteIoSlot:
    cfg: RemoteIoConfig
    runtime: RemoteIoRuntime
    profile: DeviceProfile
    endpoint: DeviceEndpoint


@dataclass
class Environment:
    sun_elevation: float = 0.0
    sun_azimuth: float = 0.0
    ghi_clear: float = 0.0
    ghi: float = 0.0
    csi: float = 1.0
    ambient_c: float = 20.0


class Simulation:
    def __init__(self, scenario: Scenario, persist: bool = True, seed: int | None = None) -> None:
        self.scenario = scenario
        self.persist = persist
        self._rng = random.Random(seed)
        self.clock = SimClock(speed=scenario.speed)
        self.clouds = CloudModel(seed)
        self._apply_weather_cfg()
        self.link = EnergyLink()
        self.modbus = ModbusManager()
        self.buses: dict[str, BusSlot] = {}
        self.inverters: dict[str, InverterSlot] = {}
        self.meters: dict[str, MeterSlot] = {}
        self.breakers: dict[str, BreakerSlot] = {}
        self.stations: dict[str, StationSlot] = {}
        self.remote_io: dict[str, RemoteIoSlot] = {}
        self.transformers: dict[str, TransformerSlot] = {}
        self.batteries: dict[str, BatterySlot] = {}
        self.consumers: dict[str, ConsumerRuntime] = {}
        self._last_bess_save = 0.0
        self.env = Environment()
        self.history: deque[dict] = deque(maxlen=HISTORY_LEN)
        self.balance = EnergyBalance()
        self._task: asyncio.Task | None = None
        self._last_history = 0.0
        self.state_subscribers: set[asyncio.Queue] = set()

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        for bus in self.scenario.buses:
            self.buses[bus.id] = self._bus_slot(bus)
        for t in self.scenario.transformers:
            await self.mount_transformer(t)
        for m in self.scenario.meters:
            await self._mount_meter(m)
        for inv in self.scenario.inverters:
            await self._mount_inverter(inv)
        for bat in self.scenario.batteries:
            await self._mount_battery(bat)
        for c in self.scenario.consumers:
            self.mount_consumer(c)
        for br in self.scenario.breakers:
            await self._mount_breaker(br)
        for st in self.scenario.stations:
            await self._mount_station(st)
        for rio in self.scenario.remote_io:
            await self._mount_remote_io(rio)
        self._reconnect_all()
        for dev_id, *_ in self.out_of_service():
            if self.endpoints_of(dev_id):
                await self.modbus.detach(dev_id)
        self.tick(0.0)
        self._task = asyncio.create_task(self._loop(), name="simulation-loop")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        await self.modbus.stop_all()

    async def _loop(self) -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(TICK_S)
            now = time.monotonic()
            try:
                self.tick(now - last)
            except Exception:  # keep the plant alive; log for diagnosis
                log.exception("Error en tick de simulación")
            last = now

    def save(self) -> None:
        if self.persist:
            save_scenario(self.scenario)

    # ------------------------------------------------------------------ tick
    def tick(self, real_dt: float) -> None:
        dt = self.clock.advance(real_dt)
        now = self.clock.now
        site = self.scenario.site
        self.clouds.step(now, site.cloudiness)
        sun = sun_position(site, now)
        sky = clear_sky(site, sun, now.timetuple().tm_yday)
        if self.scenario.weather.mode == "clear":
            csi_center = 1.0
        else:
            csi_center = self.clouds.clear_sky_index(now)
        self.env = Environment(sun.elevation_deg, sun.azimuth_deg, sky.ghi, sky.ghi * csi_center,
                               csi_center, ambient_temperature(site, now, csi_center))
        for slot in self._bus_order():
            self._step_bus(slot, dt)
        for slot in self.inverters.values():
            self._step_inverter(slot, now, dt, sky, sun)
        self._step_batteries(now, dt)
        for slot in self.buses.values():
            self._balance_bus(slot)
        self._step_transformers()
        self._pv_shares()
        self._step_monitors(dt)
        for m in self.meters.values():
            if not m.cfg.in_service:
                continue
            bus = self.buses.get(m.cfg.bus_id)
            if bus and bus.grid:
                m.runtime.step(now, dt, bus.grid, bus.p_phase, bus.q_phase)
            m.endpoint.refresh(now)
        for slot in self.inverters.values():
            slot.endpoint.refresh(now)
        for bat in self.batteries.values():
            bat.endpoint.refresh(now)
        self._step_breakers()
        self._step_stations(now, dt, sky, sun)
        self._step_remote_io()
        self.balance.step(self, dt)
        self._record_history()

    def _step_bus(self, slot: BusSlot, dt: float) -> None:
        site = self.scenario.site
        slot.dyn.step(dt, site.grid_voltage_band_pct, site.grid_freq_sigma_hz)
        slot.load_kw, slot.load_kvar = load_power_kw(slot.cfg.load, self.clock.now,
                                                     slot.dyn.load_noise)
        live = self.bus_live(slot.cfg.id)
        self._step_consumers(slot, dt, live)
        if not live:
            slot.load_kw = slot.load_kvar = 0.0
        slot.trafo_kw = sum(t.p_kw for t in self.transformers.values()
                            if t.cfg.hv_bus_id == slot.cfg.id) if live else 0.0
        slot.trafo_kvar = sum(t.q_kvar for t in self.transformers.values()
                              if t.cfg.hv_bus_id == slot.cfg.id) if live else 0.0
        feeder = self.feeding_transformer(slot.cfg.id)
        if feeder is not None and live:
            hv = self.buses[feeder.cfg.hv_bus_id].grid
            v_pu = lv_voltage_pu(feeder.cfg, hv.v_pu, feeder.p_kw, feeder.q_kvar)
            slot.grid = grid_state_at(slot.cfg, slot.dyn, v_pu, hv.frequency_hz)
        else:
            net_export = slot.gen_kw - slot.load_kw - slot.trafo_kw
            slot.grid = build_grid_state(slot.cfg, slot.dyn, site.grid_freq_hz, net_export, live)
        self.link.publish_grid(slot.grid)

    # ------------------------------------------------------------------ service state
    def device_cfg(self, device_id: str):
        """(kind, config) of any plant item by id, or (None, None)."""
        sc = self.scenario
        for kind, items in (("bus", sc.buses), ("inverter", sc.inverters), ("meter", sc.meters),
                            ("breaker", sc.breakers), ("transformer", sc.transformers),
                            ("battery", sc.batteries), ("station", sc.stations),
                            ("remote_io", sc.remote_io), ("consumer", sc.consumers)):
            for cfg in items:
                if cfg.id == device_id:
                    return kind, cfg
        return None, None

    def endpoints_of(self, device_id: str) -> list[tuple[DeviceEndpoint, TransportConfig]]:
        """Modbus endpoints owned by an item (a transformer owns its thermal monitor)."""
        for slots in (self.inverters, self.meters, self.batteries, self.stations, self.remote_io):
            slot = slots.get(device_id)
            if slot is not None:
                return [(slot.endpoint, slot.cfg.transport)]
        b = self.breakers.get(device_id)
        if b is not None and b.endpoint is not None and b.cfg.transport is not None:
            return [(b.endpoint, b.cfg.transport)]
        t = self.transformers.get(device_id)
        if t is not None and t.monitor_endpoint is not None and t.cfg.monitor is not None:
            return [(t.monitor_endpoint, t.cfg.monitor.transport)]
        return []

    def out_of_service(self) -> list[tuple[str, str, object]]:
        out = []
        sc = self.scenario
        for kind, items in (("bus", sc.buses), ("inverter", sc.inverters), ("meter", sc.meters),
                            ("breaker", sc.breakers), ("transformer", sc.transformers),
                            ("battery", sc.batteries), ("station", sc.stations),
                            ("remote_io", sc.remote_io)):
            out += [(c.id, kind, c) for c in items if not c.in_service]
        out += [(c.id, "consumer", c) for c in sc.consumers if not c.enabled]
        return out

    # ------------------------------------------------------------------ consumers
    def mount_consumer(self, cfg: ConsumerConfig) -> ConsumerRuntime:
        rt = ConsumerRuntime(cfg)
        self.consumers[cfg.id] = rt
        return rt

    def _step_consumers(self, slot: BusSlot, dt: float, live: bool) -> None:
        """Consumers hang from the bus: their P/Q add to its load (no Modbus)."""
        n = phase_count(slot.cfg.system)
        v_pu = slot.grid.v_pu if slot.grid and slot.grid.energized else 1.0
        slot.cons_p, slot.cons_q = [0.0] * 3, [0.0] * 3
        for c in self.consumers.values():
            if c.cfg.bus_id != slot.cfg.id:
                continue
            c.step(self.clock.now, dt, live, v_pu)
            p, q = c.phase_split(n)
            for k in range(3):
                slot.cons_p[k] += p[k]
                slot.cons_q[k] += q[k]
        slot.load_kw += sum(slot.cons_p) / 1000
        slot.load_kvar += sum(slot.cons_q) / 1000

    def _pv_shares(self) -> None:
        """Nearest source first: a bus's demand is met by generation on that same bus, and
        only the deficit comes from upstream (through its transformer), where it again
        shares in whatever plant generation reaches that bus."""
        for slot in self._bus_order():       # upstream (MV) first
            demand = slot.load_kw + max(0.0, slot.trafo_kw)
            local = slot.gen_kw + sum(-t.p_kw for t in self.transformers.values()
                                      if t.cfg.hv_bus_id == slot.cfg.id and t.p_kw < 0)
            served = min(local, demand)
            feeder = self.feeding_transformer(slot.cfg.id)
            parent = self.buses.get(feeder.cfg.hv_bus_id) if feeder else None
            from_up = (demand - served) * (parent.pv_share if parent else 0.0)
            slot.pv_share = (served + from_up) / demand if demand > 1e-6 else 0.0

    # ------------------------------------------------------------------ transformers
    def feeding_transformer(self, bus_id: str) -> TransformerSlot | None:
        """Transformer whose LV side is this bus (then the bus has no utility of its own)."""
        for t in self.transformers.values():
            if t.cfg.lv_bus_id == bus_id:
                return t
        return None

    async def mount_transformer(self, cfg: TransformerConfig) -> TransformerSlot:
        slot = TransformerSlot(cfg, TRANSFORMERS[cfg.spec_key])
        self.transformers[cfg.id] = slot
        if cfg.monitor is not None:
            t = cfg.monitor.transport
            slot.monitor = Nt935Runtime(cfg.monitor, seed=hash(cfg.id) & 0xFFFF,
                                        ambient_c=self.env.ambient_c)
            slot.monitor_profile = TecsystemNt935Profile(cfg.id, t.baudrate, t.parity)
            slot.monitor_endpoint = DeviceEndpoint(cfg.id, slot.monitor_profile, slot.monitor,
                                                   t.unit_id, lambda: self.clock.now)
            slot.monitor_endpoint.refresh(self.clock.now)
            await self.modbus.attach(slot.monitor_endpoint, t)
        return slot

    async def unmount_transformer(self, tid: str) -> None:
        slot = self.transformers.pop(tid, None)
        if slot is not None and slot.monitor_endpoint is not None:
            await self.modbus.detach(tid)

    def _bus_order(self) -> list[BusSlot]:
        """MV buses first: an LV bus takes its voltage from the MV side this same tick."""
        fed = {t.cfg.lv_bus_id for t in self.transformers.values()}
        return sorted(self.buses.values(), key=lambda b: b.cfg.id in fed)

    def _step_transformers(self) -> None:
        for t in self.transformers.values():
            lv = self.buses.get(t.cfg.lv_bus_id)
            if lv is None or not self.bus_live(lv.cfg.id):
                t.p_kw = t.q_kvar = 0.0
                continue
            t.p_kw = lv.load_kw + lv.trafo_kw - lv.gen_kw
            t.q_kvar = lv.load_kvar + lv.trafo_kvar - lv.gen_kvar

    def _step_monitors(self, dt: float) -> None:
        for t in self.transformers.values():
            if t.monitor is None or not t.cfg.in_service:
                continue
            live = self.bus_live(t.cfg.lv_bus_id)
            load = loading_pct(t.cfg, t.p_kw, t.q_kvar) / 100 if live else 0.0
            t.monitor.step(dt, self.env.ambient_c, load, live)
            t.monitor_endpoint.refresh(self.clock.now)
            if t.monitor.changed:
                t.monitor.changed = False
                self.save()

    def _step_inverter(self, slot: InverterSlot, now, dt: float, sky, sun) -> None:
        if not slot.cfg.in_service:          # switched off: no output, counters kept
            slot.runtime.isolate()
            self.link.publish_injection(Injection(
                source=slot.cfg.id, bus_id=slot.cfg.bus_id, p_kw=0.0, q_kvar=0.0,
                phases=slot.spec.ac_phases, phase_index=None, terminal="LL3"))
            return
        site = self.scenario.site
        if self.scenario.weather.mode == "clear":
            csi = 1.0
        else:
            csi = self.clouds.clear_sky_index(now, slot.cfg.spatial_offset_s)
        slot.poa = [plane_of_array(sky, sun, m.tilt_deg, m.azimuth_deg, site.albedo) * csi
                    for m in slot.cfg.mppts]
        # an open PV totalizer isolates every inverter of the busbar from the grid
        grid = self.link.grid(slot.cfg.bus_id) if self.pv_feeder_closed(slot.cfg.bus_id) else None
        slot.runtime.step(now, dt, slot.poa, self.env.ambient_c, grid, slot.conn)
        conn = slot.conn
        self.link.publish_injection(Injection(
            source=slot.cfg.id, bus_id=slot.cfg.bus_id, p_kw=slot.runtime.injection_kw,
            q_kvar=slot.runtime.injection_kvar, phases=slot.spec.ac_phases,
            phase_index=conn.phase_index if conn else None,
            terminal=conn.terminal if conn else "LL3"))

    def _balance_bus(self, slot: BusSlot) -> None:
        n = phase_count(slot.cfg.system)
        gen_p = [0.0] * 3
        gen_q = [0.0] * 3
        for inj in self.link.injections_for(slot.cfg.id):
            for k, share in _phase_shares(inj, n).items():
                gen_p[k] += inj.p_kw * 1000 * share
                gen_q[k] += inj.q_kvar * 1000 * share
        slot.gen_kw = sum(gen_p) / 1000
        slot.gen_kvar = sum(gen_q) / 1000
        w = slot.weights[:n]
        total_w = sum(w) or 1.0
        base_p = slot.load_kw * 1000 - sum(slot.cons_p)     # aggregate bus load, by weights
        base_q = slot.load_kvar * 1000 - sum(slot.cons_q)
        load_p = [base_p * w[k] / total_w for k in range(n)] + [0.0] * (3 - n)
        load_q = [base_q * w[k] / total_w for k in range(n)] + [0.0] * (3 - n)
        # transformers fed from this bus: balanced three-phase through-power
        tp = [slot.trafo_kw * 1000 / n if k < n else 0.0 for k in range(3)]
        tq = [slot.trafo_kvar * 1000 / n if k < n else 0.0 for k in range(3)]
        slot.p_phase = [load_p[k] + slot.cons_p[k] + tp[k] - gen_p[k] for k in range(3)]
        slot.q_phase = [load_q[k] + slot.cons_q[k] + tq[k] - gen_q[k] for k in range(3)]

    # ------------------------------------------------------------------ breakers
    def _breaker(self, bus_id: str, role: BreakerRole) -> BreakerSlot | None:
        for b in self.breakers.values():
            if b.cfg.bus_id == bus_id and b.cfg.role == role:
                return b
        return None

    def bus_live(self, bus_id: str) -> bool:
        """Utility switch of the busbar AND its incoming breaker (if one is installed)."""
        slot = self.buses.get(bus_id)
        if slot is None or not slot.cfg.in_service:
            return False
        feeder = self.feeding_transformer(bus_id)
        if feeder is not None:
            if not feeder.cfg.in_service or not self.bus_live(feeder.cfg.hv_bus_id):
                return False
            tf = self._breaker(feeder.cfg.hv_bus_id, BreakerRole.TRAFO_FEEDER)
            if tf is not None and not self.closed(tf):
                return False
        elif not slot.cfg.energized:
            return False
        inc = self._breaker(bus_id, BreakerRole.INCOMING)
        return inc is None or self.closed(inc)

    def pv_feeder_closed(self, bus_id: str) -> bool:
        tot = self._breaker(bus_id, BreakerRole.PV_TOTALIZER)
        return tot is None or self.closed(tot)

    def bess_feeder_closed(self, bus_id: str) -> bool:
        feeder = self._breaker(bus_id, BreakerRole.BESS_FEEDER)
        return feeder is None or self.closed(feeder)

    @staticmethod
    def closed(b: BreakerSlot) -> bool:
        """Conducting: closed AND in service (a racked-out breaker is an open circuit)."""
        return b.cfg.in_service and b.runtime.reading.closed

    # ------------------------------------------------------------------ batteries
    def _bus_flow(self, bus_id: str) -> BusFlow:
        """Load and PV (everything but batteries) of a busbar, shared among its auto BESS."""
        bus = self.buses[bus_id]
        pv = sum(i.p_kw for i in self.link.injections_for(bus_id) if i.kind != "battery")
        auto = [b.cfg.power_kw for b in self.batteries.values()
                if b.cfg.bus_id == bus_id and b.cfg.mode == "auto"]
        return BusFlow(load_kw=bus.load_kw, pv_kw=pv, share=1.0 / (sum(auto) or 1.0))

    def _step_batteries(self, now, dt: float) -> None:
        for slot in self.batteries.values():
            cfg, bus_id = slot.cfg, slot.cfg.bus_id
            if not cfg.in_service:
                slot.runtime.reading.p_kw = 0.0
                self.link.publish_injection(Injection(
                    source=cfg.id, bus_id=bus_id, p_kw=0.0, q_kvar=0.0, phases=3,
                    phase_index=None, terminal="LL3", kind="battery"))
                continue
            grid = self.link.grid(bus_id) if self.bess_feeder_closed(bus_id) else None
            ok = grid is not None and grid.energized and 0.85 <= grid.v_pu <= 1.10
            flow = self._bus_flow(bus_id) if bus_id in self.buses else None
            if flow:   # this unit's share of the bus need, proportional to its rated power
                flow.share *= cfg.power_kw
            slot.runtime.step(now, dt, ok, self.env.ambient_c, flow)
            self.link.publish_injection(Injection(
                source=cfg.id, bus_id=bus_id, p_kw=slot.runtime.injection_kw, q_kvar=0.0,
                phases=3, phase_index=None, terminal="LL3", kind="battery"))
        if self.batteries and time.monotonic() - self._last_bess_save > BESS_SAVE_S:
            self._last_bess_save = time.monotonic()
            for slot in self.batteries.values():
                slot.runtime.sync_to_cfg()
            self.save()

    def _step_breakers(self) -> None:
        now_s = time.monotonic()
        changed = False
        for b in self.breakers.values():
            bus = self.buses.get(b.cfg.bus_id)
            live = self.bus_live(b.cfg.bus_id)
            if b.cfg.role == BreakerRole.INCOMING:
                p, q = (bus.load_kw + bus.trafo_kw - bus.gen_kw,
                        bus.load_kvar + bus.trafo_kvar - bus.gen_kvar) if bus else (0, 0)
                downstream = live
            elif b.cfg.role == BreakerRole.TRAFO_FEEDER:
                p, q = (bus.trafo_kw, bus.trafo_kvar) if bus else (0, 0)
                downstream = live and self.closed(b)
            elif b.cfg.role == BreakerRole.BESS_FEEDER:
                p = sum(abs(x.runtime.reading.p_kw) for x in self.batteries.values()
                        if x.cfg.bus_id == b.cfg.bus_id)
                q = 0.0
                downstream = live and self.closed(b)
            else:
                p, q = (bus.gen_kw, bus.gen_kvar) if bus else (0, 0)
                downstream = live and b.runtime.reading.closed
            amps = _line_current(bus, p, q) if bus and live else 0.0
            closed = self.closed(b)
            s = math.hypot(p, q)
            b.runtime.meter = {"p_kw": p if closed and live else 0.0,
                               "q_kvar": q if closed and live else 0.0,
                               "pf": (p / s if s else 1.0) if closed and live else 1.0,
                               "v_pu": bus.grid.v_pu if bus and bus.grid else 0.0}
            b.runtime.step(now_s, amps, downstream)
            if b.endpoint is not None:
                b.endpoint.refresh(self.clock.now)
            changed |= b.runtime.changed
            b.runtime.changed = False
        if changed:
            self.save()

    # ------------------------------------------------------------------ remote I/O
    def _step_remote_io(self) -> None:
        now_s, changed = time.monotonic(), False
        live_io = [r for r in self.remote_io.values() if r.cfg.in_service]
        for r in live_io:
            r.runtime.step(now_s)
        self._apply_io_links(now_s)
        for r in live_io:
            r.endpoint.refresh(self.clock.now)
            changed |= r.runtime.changed
            r.runtime.changed = False
        if changed:
            self.save()

    def _apply_io_links(self, now_s: float) -> None:
        """Breakers wired to remote I/O: DO edges drive the motor, contacts feed DIs."""
        driven: dict[str, dict[str, float]] = {rid: {} for rid in self.remote_io}
        for b in self.breakers.values():
            link = b.cfg.io
            rio = self.remote_io.get(link.rio_id) if link else None
            if link is None or rio is None:
                continue
            if rio.cfg.in_service:
                cur = (rio.runtime.output_bit(link.close_do),
                       rio.runtime.output_bit(link.open_do) if link.open_do else False)
            else:   # unpowered I/O: every output de-energises (a maintained close drops)
                cur = (False, False)
            b.io_prev = self._drive_breaker(b, link.open_do is None, b.io_prev or cur, cur, now_s)
            rd = b.runtime.reading
            if link.closed_di:
                driven[link.rio_id][link.closed_di] = float(rd.closed)
            if link.tripped_di:
                driven[link.rio_id][link.tripped_di] = float(rd.tripped)
        for rid, values in driven.items():
            self.remote_io[rid].runtime.driven = values

    @staticmethod
    def _drive_breaker(b: BreakerSlot, maintained: bool, prev: tuple[bool, bool],
                       cur: tuple[bool, bool], now_s: float) -> tuple[bool, bool]:
        """Returns the DO state to remember. A maintained command refused (spring charging,
        tripped) is kept pending and retried; pulse commands act on rising edges only."""
        if maintained:
            if cur[0] == prev[0]:
                return cur
            try:
                b.runtime.command(cur[0], now_s)
            except BreakerRejected:
                return prev
            return cur
        try:
            if cur[0] and not prev[0]:
                b.runtime.command(True, now_s)
            elif cur[1] and not prev[1]:
                b.runtime.command(False, now_s)
        except BreakerRejected:
            pass
        return cur

    async def _mount_remote_io(self, cfg: RemoteIoConfig) -> RemoteIoSlot:
        runtime = RemoteIoRuntime(cfg)
        runtime.started_at = time.monotonic()
        profile = Ex1130Profile(cfg.modules)
        endpoint = DeviceEndpoint(cfg.id, profile, runtime, cfg.transport.unit_id,
                                  lambda: self.clock.now)
        endpoint.refresh(self.clock.now)
        slot = RemoteIoSlot(cfg, runtime, profile, endpoint)
        self.remote_io[cfg.id] = slot
        await self.modbus.attach(endpoint, cfg.transport)
        return slot

    # ------------------------------------------------------------------ weather stations
    def _step_stations(self, now, dt: float, sky, sun) -> None:
        for st in self.stations.values():
            if st.cfg.in_service:
                self._sample_station(st, now, dt, sky, sun)

    def _sample_station(self, st: StationSlot, now, dt: float, sky, sun) -> None:
        """The station sees the same sky as the array, at its own spot and plane."""
        site, c = self.scenario.site, st.cfg
        csi = 1.0 if self.scenario.weather.mode == "clear" else \
            self.clouds.clear_sky_index(now, c.spatial_offset_s)
        poa = plane_of_array(sky, sun, c.tilt_deg, c.azimuth_deg, site.albedo) * csi
        rh = relative_humidity(self.env.ambient_c, site.temp_min_c, site.temp_max_c, csi)
        st.runtime.step(dt, now.timetuple().tm_yday, poa, self.env.ambient_c, rh, sky.ghi * csi)
        st.endpoint.refresh(now)

    def _record_history(self) -> None:
        stamp = time.monotonic()
        if stamp - self._last_history < 1.0:
            return
        self._last_history = stamp
        gen = sum(s.runtime.reading.ac_power_w for s in self.inverters.values()) / 1000
        load = sum(b.load_kw for b in self.buses.values())
        bess = sum(b.runtime.reading.p_kw for b in self.batteries.values())
        self.history.append({"bess_kw": round(bess, 3),
                             "t": self.clock.now.isoformat(timespec="seconds"),
                             "gen_kw": round(gen, 3), "load_kw": round(load, 3),
                             "net_kw": round(load - sum(b.gen_kw for b in self.buses.values()), 3),
                             "ghi": round(self.env.ghi, 1), "csi": round(self.env.csi, 3)})

    # ------------------------------------------------------------------ mounting
    def _bus_slot(self, cfg: BusConfig) -> BusSlot:
        rng = random.Random(hash(cfg.id) & 0xFFFF)
        spread = cfg.load.imbalance_pct / 100
        weights = [1 + rng.uniform(-spread, spread) for _ in range(3)]
        return BusSlot(cfg, BusDynamics(random.Random(self._rng.random())), weights)

    async def _mount_inverter(self, cfg: InverterConfig) -> InverterSlot:
        spec = INVERTERS[cfg.spec_key]
        runtime = InverterRuntime(cfg, spec, seed=self._rng.randrange(1 << 30))
        profile = inverter_profile(spec, cfg.id, cfg.transport.unit_id)
        endpoint = DeviceEndpoint(cfg.id, profile, runtime, cfg.transport.unit_id,
                                  lambda: self.clock.now)
        endpoint.refresh(self.clock.now)
        slot = InverterSlot(cfg, spec, runtime, profile, endpoint)
        self.inverters[cfg.id] = slot
        await self.modbus.attach(endpoint, cfg.transport)
        return slot

    async def _mount_meter(self, cfg: MeterConfig) -> MeterSlot:
        spec = METERS[cfg.spec_key]
        runtime = MeterRuntime(cfg, spec, seed=self._rng.randrange(1 << 30))
        profile = meter_profile(spec, cfg.id, cfg.transport.unit_id)
        endpoint = DeviceEndpoint(cfg.id, profile, runtime, cfg.transport.unit_id,
                                  lambda: self.clock.now)
        endpoint.refresh(self.clock.now)
        slot = MeterSlot(cfg, spec, runtime, profile, endpoint)
        self.meters[cfg.id] = slot
        await self.modbus.attach(endpoint, cfg.transport)
        return slot

    async def _mount_breaker(self, cfg: BreakerConfig) -> BreakerSlot:
        spec = SWITCHGEAR[cfg.spec_key]
        runtime = BreakerRuntime(cfg, seed=self._rng.randrange(1 << 30), close_s=spec.close_s,
                                 open_s=spec.open_s, can_trip=spec.can_trip,
                                 min_cycle_s=None if spec.legacy else spec.min_cycle_s)
        runtime.step(time.monotonic(), 0.0, False)
        profile, endpoint = None, None
        if spec.control == "modbus" and cfg.transport is not None:
            profile = {"schneider_bscm": SchneiderBscmProfile,
                       "abb_ref615": AbbRef615Profile}.get(spec.profile, BreakerProfile)(cfg.id)
            if spec.profile == "abb_ref615":
                runtime.pickup_a = cfg.rated_a * OVERCURRENT_PICKUP
            endpoint = DeviceEndpoint(cfg.id, profile, runtime, cfg.transport.unit_id,
                                      lambda: self.clock.now)
            endpoint.refresh(self.clock.now)
        slot = BreakerSlot(cfg, runtime, profile, endpoint)
        self.breakers[cfg.id] = slot
        if endpoint is not None:
            await self.modbus.attach(endpoint, cfg.transport)
        return slot

    async def _mount_battery(self, cfg: BatteryConfig) -> BatterySlot:
        spec = BESS[cfg.spec_key]
        runtime = BatteryRuntime(cfg, spec, seed=self._rng.randrange(1 << 30))
        profile = battery_profile(spec, cfg.id, cfg.transport.unit_id)
        endpoint = DeviceEndpoint(cfg.id, profile, runtime, cfg.transport.unit_id,
                                  lambda: self.clock.now)
        endpoint.refresh(self.clock.now)
        slot = BatterySlot(cfg, spec, runtime, profile, endpoint)
        self.batteries[cfg.id] = slot
        await self.modbus.attach(endpoint, cfg.transport)
        return slot

    async def _mount_station(self, cfg: StationConfig) -> StationSlot:
        spec = SENSORS[cfg.spec_key]
        runtime = StationRuntime(cfg, seed=self._rng.randrange(1 << 30))
        profile = sensor_profile(spec.key, spec.profile, cfg.id, cfg.transport.unit_id)
        endpoint = DeviceEndpoint(cfg.id, profile, runtime, cfg.transport.unit_id,
                                  lambda: self.clock.now)
        slot = StationSlot(cfg, spec, runtime, profile, endpoint)
        self.stations[cfg.id] = slot
        now, site = self.clock.now, self.scenario.site
        sun = sun_position(site, now)
        self._sample_station(slot, now, 0.0, clear_sky(site, sun, now.timetuple().tm_yday), sun)
        await self.modbus.attach(endpoint, cfg.transport)
        return slot

    def _reconnect_all(self) -> None:
        """Re-evaluate wiring of every inverter (phase slots depend on siblings)."""
        slots: dict[str, int] = {}
        for slot in self.inverters.values():
            bus = self.buses.get(slot.cfg.bus_id)
            if bus is None:
                slot.conn = None
                continue
            idx = slots.get(bus.cfg.id, 0)
            if slot.spec.ac_phases == 1:
                slots[bus.cfg.id] = idx + 1
            slot.conn = evaluate(slot.spec, bus.cfg, idx)

    def _apply_weather_cfg(self) -> None:
        w = self.scenario.weather
        self.clouds.state.mode = "manual" if w.mode == "manual" else "auto"
        self.clouds.state.manual_cover = w.manual_cover
        self.clouds.state.cloudiness_override = w.cloudiness_override


def _phase_shares(inj: Injection, n: int) -> dict[int, float]:
    if inj.phases == 3 or inj.terminal == "LL3":
        return {k: 1 / n for k in range(n)}
    idx = (inj.phase_index or 0) % n
    if inj.terminal == "LL" and n > 1:
        return {idx: 0.5, (idx + 1) % n: 0.5}
    return {idx: 1.0}



def _line_current(bus: BusSlot, p_kw: float, q_kvar: float) -> float:
    s_va = (p_kw * p_kw + q_kvar * q_kvar) ** 0.5 * 1000
    if phase_count(bus.cfg.system) == 3:
        return s_va / (3 ** 0.5 * bus.cfg.nominal_v)
    return s_va / bus.cfg.nominal_v
