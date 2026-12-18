"""Plant service: add / change / remove busbars, meters and inverters at runtime."""

from __future__ import annotations

import random
import time
import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from ..devices.catalog import INVERTERS, METERS, SENSORS, preferred_transport
from ..devices.switchgear import DEFAULT_SWITCHGEAR, SWITCHGEAR
from ..domain.breaker import (LV_ROLES, MV_ROLES, ROLE_LABELS, BreakerConfig, BreakerIoLink,
                              BreakerRejected, BreakerRole)
from ..domain.design import suggest_mppts
from ..domain.grid import BusConfig, ElectricalSystem, SiteLoadConfig, phase_to_neutral
from ..domain.inverter import InverterConfig
from ..domain.meter import MeterConfig
from ..domain.pv import MpptConfig
from ..domain.site import SiteProfile
from ..domain.station import StationConfig
from ..domain.transport import TransportConfig
from ..modbus.manager import next_free_port
from .errors import PlantError
from .plant_bess import BatteryPlantMixin
from .plant_remote_io import RemoteIoPlantMixin
from .plant_transformer import TransformerPlantMixin
from .plant_comm import CommPlantMixin
from .plant_consumer import ConsumerPlantMixin
from .plant_outage import OutagePlantMixin
from .scenario import WeatherConfig
from .simulation import Simulation


class BusCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    nominal_v: float = Field(gt=0, le=36000)
    system: ElectricalSystem
    frequency_hz: float | None = None
    short_circuit_mva: float | None = None
    load: SiteLoadConfig = Field(default_factory=SiteLoadConfig)


class MeterCreate(BaseModel):
    name: str = Field(default="Medidor frontera", min_length=1, max_length=60)
    spec_key: str
    transport: TransportConfig | None = None
    ct_primary_a: float = 5
    ct_secondary_a: float = 5
    pt_primary_v: float = 1
    pt_secondary_v: float = 1


class InverterCreate(BaseModel):
    spec_key: str
    bus_id: str
    count: int = Field(default=1, ge=1, le=50)
    name: str | None = None
    mppts: list[MpptConfig] | None = None
    module_key: str | None = None
    transport: TransportConfig | None = None
    # count > 1: True = all on the same TCP port (gateway) with consecutive unit ids;
    # False = one TCP port each (consecutive ports) and consecutive unit ids
    share_port: bool = False


class InverterCommand(BaseModel):
    on: bool | None = None
    limit_pct: float | None = Field(default=None, ge=0, le=100)
    pf_setpoint: float | None = Field(default=None, ge=-1, le=1)


class StationCreate(BaseModel):
    spec_key: str
    name: str | None = Field(default=None, max_length=60)
    # plane of the irradiance sensor; None = same as the first PV array (tilt 0 = GHI)
    tilt_deg: float | None = Field(default=None, ge=0, le=90)
    azimuth_deg: float | None = Field(default=None, ge=0, lt=360)
    transport: TransportConfig | None = None


class BreakerCreate(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    role: BreakerRole
    spec_key: str = DEFAULT_SWITCHGEAR
    rated_a: float = Field(default=250, gt=0, le=6300)
    transport: TransportConfig | None = None
    io: BreakerIoLink | None = None   # hard-wired orders/contacts through an EX-1130


class BreakerCommand(BaseModel):
    action: str = Field(pattern="^(close|open|reset|trip)$")


BREAKER_DEFAULT_NAMES = {BreakerRole.INCOMING: "Interruptor de entrada",
                         BreakerRole.PV_TOTALIZER: "Totalizador FV",
                         BreakerRole.BESS_FEEDER: "Alimentador BESS",
                         BreakerRole.TRAFO_FEEDER: "Alimentador transformador"}


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6]}"


class PlantService(BatteryPlantMixin, RemoteIoPlantMixin, TransformerPlantMixin, CommPlantMixin,
                   ConsumerPlantMixin, OutagePlantMixin):
    def __init__(self, sim: Simulation) -> None:
        self.sim = sim

    # ------------------------------------------------------------------ helpers
    def _used_ports(self) -> set[int]:
        cfgs = self._transports()
        return {t.tcp_port for t in cfgs if t.tcp_port and not (t.mode == "rtu" and t.serial_port)}

    def _transports(self) -> list[TransportConfig]:
        sc = self.sim.scenario
        return ([m.transport for m in sc.meters] + [i.transport for i in sc.inverters]
                + [b.transport for b in sc.breakers if b.transport] + [s.transport for s in sc.stations]
                + [b.transport for b in sc.batteries] + [r.transport for r in sc.remote_io]
                + [t.monitor.transport for t in sc.transformers if t.monitor])

    def _resolve_transport(self, t: TransportConfig | None, offered: list[str], unit_id: int,
                           used: set[int]) -> TransportConfig:
        t = t.model_copy() if t else TransportConfig(mode=preferred_transport(offered), unit_id=unit_id)
        if t.mode not in offered:
            raise PlantError(f"La ficha del equipo no ofrece Modbus {t.mode.upper()} "
                             f"(disponible: {', '.join(offered).upper()})")
        self._apply_comm(t)
        if t.mode == "rtu" and t.serial_port:
            self._check_serial_unit(t)
            return t
        if t.tcp_port is not None and self._tcp_conflicts(t):
            self._check_shared_port(t)  # several unit ids behind one TCP port (gateway)
            return t
        if t.tcp_port is None:
            t.tcp_port = next_free_port(used)
        used.add(t.tcp_port)
        return t

    def _port_members(self, t: TransportConfig) -> list[TransportConfig]:
        return self._tcp_conflicts(t)

    def _check_shared_port(self, t: TransportConfig) -> None:
        """A TCP port already in use can host more devices only as a gateway: same framing,
        distinct unit ids (like a datalogger / RS-485 gateway in front of several inverters)."""
        members = self._port_members(t)
        if any(o.host != t.host for o in members):
            raise PlantError(f"Puerto {t.tcp_port} ya escucha en "
                             f"{members[0].host if members[0].host != '0.0.0.0' else 'todas las IPs'}: "
                             "elige otra IP específica en ambos o cambia el puerto")
        if any(o.mode != t.mode for o in members):
            raise PlantError(f"Puerto TCP {t.tcp_port} ya usa Modbus {members[0].mode.upper()}")
        taken = {o.unit_id for o in members}
        if t.unit_id in taken:
            free = next((u for u in range(1, 248) if u not in taken), None)
            raise PlantError(f"Unit id {t.unit_id} ya existe en el puerto TCP {t.tcp_port} "
                             f"(ocupados: {sorted(taken)}; libre: {free})")

    def _check_serial_unit(self, t: TransportConfig) -> None:
        for other in self._transports():
            if other.serial_port == t.serial_port and other.mode == "rtu":
                if other.unit_id == t.unit_id:
                    taken = self._serial_ids(t.serial_port)
                    free = next((u for u in range(1, 248) if u not in taken), None)
                    raise PlantError(f"Unit id {t.unit_id} ya existe en el bus {t.serial_port} "
                                     f"(ocupados: {sorted(taken)}; libre: {free})")
                if (other.baudrate, other.parity) != (t.baudrate, t.parity):
                    raise PlantError(f"El bus {t.serial_port} ya opera a {other.baudrate} 8"
                                     f"{other.parity}{other.stopbits}")

    def _serial_ids(self, serial_port: str) -> set[int]:
        return {t.unit_id for t in self._transports()
                if t.mode == "rtu" and t.serial_port == serial_port}

    def _bus(self, bus_id: str) -> BusConfig:
        slot = self.sim.buses.get(bus_id)
        if not slot:
            raise PlantError(f"Barraje {bus_id} no existe", 404)
        return slot.cfg

    # ------------------------------------------------------------------ buses
    def create_bus(self, data: BusCreate) -> BusConfig:
        cfg = BusConfig(id=_new_id("bus"), **data.model_dump())
        self.sim.scenario.buses.append(cfg)
        self.sim.buses[cfg.id] = self.sim._bus_slot(cfg)
        self.sim.save()
        return cfg

    def update_bus(self, bus_id: str, patch: dict) -> BusConfig:
        cfg = self._bus(bus_id)
        updated = BusConfig.model_validate({**cfg.model_dump(), **patch, "id": bus_id})
        self._replace(self.sim.scenario.buses, bus_id, updated)
        self.sim.buses[bus_id].cfg = updated
        self.sim._reconnect_all()
        self.sim.save()
        return updated

    def set_energized(self, bus_id: str, on: bool) -> BusConfig:
        return self.update_bus(bus_id, {"energized": on})

    async def delete_bus(self, bus_id: str) -> None:
        self._bus(bus_id)
        for m in [m for m in self.sim.scenario.meters if m.bus_id == bus_id]:
            await self.delete_meter(m.id)
        for i in [i for i in self.sim.scenario.inverters if i.bus_id == bus_id]:
            await self.delete_inverter(i.id)
        for b in [b for b in self.sim.scenario.batteries if b.bus_id == bus_id]:
            await self.delete_battery(b.id)
        for b in [b for b in self.sim.scenario.breakers if b.bus_id == bus_id]:
            await self.delete_breaker(b.id)
        for c in [c for c in self.sim.scenario.consumers if c.bus_id == bus_id]:
            self.delete_consumer(c.id, save=False)
        for t in [t for t in self.sim.scenario.transformers if bus_id in (t.hv_bus_id, t.lv_bus_id)]:
            await self.delete_transformer(t.id)
        self.sim.scenario.buses = [b for b in self.sim.scenario.buses if b.id != bus_id]
        self.sim.buses.pop(bus_id, None)
        self.sim.link.forget_bus(bus_id)
        self.sim.save()

    # ------------------------------------------------------------------ meters
    async def add_meter(self, bus_id: str, data: MeterCreate,
                        meter_id: str | None = None) -> MeterConfig:
        bus = self._bus(bus_id)
        spec = METERS.get(data.spec_key)
        if not spec:
            raise PlantError(f"Medidor {data.spec_key} no está en el catálogo", 404)
        if bus.system.value not in spec.systems:
            raise PlantError(f"{spec.brand} {spec.model} no mide sistemas {bus.system.value} "
                             f"(admite {', '.join(spec.systems)})")
        pt_primary, pt_secondary = data.pt_primary_v, data.pt_secondary_v
        v_ln = phase_to_neutral(bus.system, bus.nominal_v)
        if v_ln / (pt_primary / pt_secondary) > spec.max_direct_v_ln * 1.1:
            if not spec.supports_pt:
                raise PlantError(f"{spec.model} no admite TP y el barraje tiene {v_ln:.0f} V F-N")
            pt_primary, pt_secondary = bus.nominal_v, 120.0
        transport = self._resolve_transport(data.transport, spec.transports,
                                            spec.default_unit_id, self._used_ports())
        cfg = MeterConfig(id=meter_id or _new_id("mtr"), name=data.name, spec_key=spec.key, bus_id=bus_id,
                          transport=transport, ct_primary_a=data.ct_primary_a,
                          ct_secondary_a=data.ct_secondary_a, pt_primary_v=pt_primary,
                          pt_secondary_v=pt_secondary)
        self.sim.scenario.meters.append(cfg)
        await self.sim._mount_meter(cfg)
        self.sim.save()
        return cfg

    async def update_meter(self, meter_id: str, data: MeterCreate) -> MeterConfig:
        """Reconfigure in place: same id, accumulated energy registers are kept."""
        old = self._meter(meter_id)
        counters = self._meter_counters(meter_id)
        await self.delete_meter(meter_id, save=False)
        try:
            cfg = await self.add_meter(old.bus_id, data, meter_id=meter_id)
        except PlantError:
            self.sim.scenario.meters.append(old)
            await self.sim._mount_meter(old)
            self._restore_counters(meter_id, counters)
            raise
        self._restore_counters(meter_id, counters)
        return cfg

    _COUNTERS = ("import_kwh", "export_kwh", "import_kvarh", "export_kvarh",
                 "tariff_import_kwh", "tariff_export_kwh")

    def _meter_counters(self, meter_id: str) -> dict:
        rd = self.sim.meters[meter_id].runtime.reading
        return {k: list(v) if isinstance(v, list) else v
                for k in self._COUNTERS if (v := getattr(rd, k)) is not None}

    def _restore_counters(self, meter_id: str, counters: dict) -> None:
        slot = self.sim.meters.get(meter_id)
        if slot:
            for k, v in counters.items():
                setattr(slot.runtime.reading, k, list(v) if isinstance(v, list) else v)

    async def delete_meter(self, meter_id: str, save: bool = True) -> None:
        self._meter(meter_id)
        self.sim.scenario.meters = [m for m in self.sim.scenario.meters if m.id != meter_id]
        self.sim.meters.pop(meter_id, None)
        await self.sim.modbus.detach(meter_id)
        if save:
            self.sim.save()

    def _meter(self, meter_id: str) -> MeterConfig:
        for m in self.sim.scenario.meters:
            if m.id == meter_id:
                return m
        raise PlantError(f"Medidor {meter_id} no existe", 404)

    # ------------------------------------------------------------------ inverters
    async def add_inverters(self, data: InverterCreate) -> list[InverterConfig]:
        if self._bus(data.bus_id).is_mv:
            raise PlantError("En media tensión no van inversores: agrega un transformador y conéctalos "
                             "en el barraje de baja tensión")
        spec = INVERTERS.get(data.spec_key)
        if not spec:
            raise PlantError(f"Inversor {data.spec_key} no está en el catálogo", 404)
        mppts = data.mppts or suggest_mppts(spec, self.sim.scenario.site, data.module_key)
        if len(mppts) > spec.mppt_count:
            raise PlantError(f"{spec.model} tiene {spec.mppt_count} MPPT")
        for m in mppts:
            if m.strings > spec.strings_per_mppt:
                raise PlantError(f"Máximo {spec.strings_per_mppt} strings por MPPT en {spec.model}")
        used = self._used_ports()
        base = data.transport
        existing = sum(1 for i in self.sim.scenario.inverters if i.spec_key == spec.key)
        created: list[InverterConfig] = []
        for k in range(data.count):
            t = base.model_copy() if base else None
            if t and k > 0:
                t = self._next_in_batch(t, created[-1].transport, data.share_port, used)
            transport = self._resolve_transport(t, spec.transports, spec.default_unit_id, used)
            name = data.name if data.name and data.count == 1 else \
                f"{data.name or spec.model} #{existing + k + 1}"
            cfg = InverterConfig(id=_new_id("inv"), name=name, spec_key=spec.key,
                                 bus_id=data.bus_id, mppts=[m.model_copy() for m in mppts],
                                 transport=transport,
                                 spatial_offset_s=round(random.uniform(0, 45), 1))
            self.sim.scenario.inverters.append(cfg)
            await self.sim._mount_inverter(cfg)
            created.append(cfg)
        self.sim._reconnect_all()
        self.sim.save()
        return created

    def _next_in_batch(self, t: TransportConfig, prev: TransportConfig, share_port: bool,
                       used: set[int]) -> TransportConfig:
        """Transport of the k-th inverter of a batch: consecutive unit id (skipping taken
        ones) and, over TCP, the same port (gateway) or the next free port."""
        serial = t.mode == "rtu" and bool(t.serial_port)
        if serial:
            taken = self._serial_ids(t.serial_port)
        elif share_port:
            t.tcp_port = prev.tcp_port
            taken = {o.unit_id for o in self._port_members(t)}
        else:
            taken = set()
            t.tcp_port = next_free_port(used, prev.tcp_port + 1)
        t.unit_id = next((u for u in range(prev.unit_id + 1, 248) if u not in taken), 0)
        if not t.unit_id:
            where = t.serial_port if serial else f"puerto TCP {t.tcp_port}"
            raise PlantError(f"No quedan unit id libres en {where}")
        return t

    async def update_inverter(self, inv_id: str, patch: dict) -> InverterConfig:
        slot = self.sim.inverters.get(inv_id)
        if not slot:
            raise PlantError(f"Inversor {inv_id} no existe", 404)
        old = slot.cfg.model_copy(update={"initial_total_kwh": slot.runtime.reading.total_kwh})
        merged = {**old.model_dump(), **patch, "id": inv_id}
        cfg = InverterConfig.model_validate(merged)
        if cfg.bus_id not in self.sim.buses:
            raise PlantError(f"Barraje {cfg.bus_id} no existe", 404)
        # take it off the plant first so it does not collide with its own port / unit id
        await self.delete_inverter(inv_id, save=False)
        if "transport" in patch:
            try:
                cfg.transport = self._resolve_transport(cfg.transport, slot.spec.transports,
                                                        cfg.transport.unit_id,
                                                        self._used_ports())
            except PlantError:
                self.sim.scenario.inverters.append(old)
                await self.sim._mount_inverter(old)
                self.sim._reconnect_all()
                raise
        self.sim.scenario.inverters.append(cfg)
        await self.sim._mount_inverter(cfg)
        self.sim._reconnect_all()
        self.sim.save()
        return cfg

    async def delete_inverter(self, inv_id: str, save: bool = True) -> None:
        if inv_id not in self.sim.inverters:
            raise PlantError(f"Inversor {inv_id} no existe", 404)
        self.sim.scenario.inverters = [i for i in self.sim.scenario.inverters if i.id != inv_id]
        self.sim.inverters.pop(inv_id, None)
        self.sim.link.forget(inv_id)
        await self.sim.modbus.detach(inv_id)
        if save:
            self.sim._reconnect_all()
            self.sim.save()

    def command_inverter(self, inv_id: str, cmd: InverterCommand) -> None:
        self.require_in_service(inv_id)
        slot = self.sim.inverters.get(inv_id)
        if not slot:
            raise PlantError(f"Inversor {inv_id} no existe", 404)
        c = slot.runtime.cmd
        if cmd.on is not None:
            c.on = cmd.on
        if cmd.limit_pct is not None:
            c.limit_pct = cmd.limit_pct
            c.limit_revert_at = None
        if cmd.pf_setpoint is not None:
            if abs(cmd.pf_setpoint) < 0.8:
                raise PlantError("|PF| debe estar entre 0.8 y 1")
            c.pf_setpoint = cmd.pf_setpoint

    # ------------------------------------------------------------------ breakers
    async def add_breaker(self, bus_id: str, data: BreakerCreate,
                          breaker_id: str | None = None) -> BreakerConfig:
        self._bus(bus_id)
        for b in self.sim.scenario.breakers:
            if b.bus_id == bus_id and b.role == data.role and b.id != breaker_id:
                raise PlantError(f"El barraje ya tiene interruptor de {ROLE_LABELS[data.role]}")
        bus = self._bus(bus_id)
        allowed = MV_ROLES if bus.is_mv else LV_ROLES
        if data.role.value not in allowed:
            raise PlantError(f"{ROLE_LABELS[data.role]} no va en un barraje de "
                             f"{'media' if bus.is_mv else 'baja'} tensión")
        spec = SWITCHGEAR.get(data.spec_key)
        if spec is None:
            raise PlantError(f"Equipo {data.spec_key} no está en el catálogo", 404)
        if not spec.legacy and (spec.voltage_class == "mv") != self._bus(bus_id).is_mv:
            raise PlantError(f"{spec.model} es de {'media' if spec.voltage_class == 'mv' else 'baja'} "
                             f"tensión: no va en {self._bus(bus_id).name}")
        transport = None
        if spec.control == "modbus":
            # the reference has a communication module: orders only through its register map
            if data.io:
                raise PlantError(f"{spec.model} se maneja por Modbus (ficha): no lleva órdenes "
                                 "cableadas a E/S remota")
            transport = self._resolve_transport(data.transport, spec.transports,
                                                spec.default_unit_id, self._used_ports())
        elif data.io:
            # hard-wired reference: no Modbus of its own, transport is ignored
            if spec.maintained_only and data.io.open_do:
                raise PlantError(f"{spec.model}: bobina mantenida, una sola salida (sin pulsos)")
            if not spec.can_trip and data.io.tripped_di:
                raise PlantError(f"{spec.model} no tiene contacto de disparo")
            self._check_io_link(data.io, breaker_id)
        default = BREAKER_DEFAULT_NAMES[data.role]
        cfg = BreakerConfig(id=breaker_id or _new_id("brk"), name=data.name or default,
                            bus_id=bus_id, role=data.role, spec_key=spec.key, rated_a=data.rated_a,
                            transport=transport, io=data.io if spec.control == "hardwired" else None)
        self.sim.scenario.breakers.append(cfg)
        await self.sim._mount_breaker(cfg)
        self.sim.save()
        return cfg

    async def update_breaker(self, breaker_id: str, data: BreakerCreate) -> BreakerConfig:
        """Reconfigure (name, In, Modbus); position, trip latch and counter are kept."""
        old = self._breaker_cfg(breaker_id)
        state = old.model_copy()
        await self.delete_breaker(breaker_id, save=False)
        try:
            cfg = await self.add_breaker(old.bus_id, data, breaker_id=breaker_id)
        except PlantError:
            self.sim.scenario.breakers.append(state)
            await self.sim._mount_breaker(state)
            raise
        slot = self.sim.breakers[breaker_id]
        rd = slot.runtime.reading
        rd.closed, rd.tripped, rd.operations = state.closed, state.tripped, state.operations
        cfg.closed, cfg.tripped, cfg.operations = state.closed, state.tripped, state.operations
        self.sim.save()
        return cfg

    async def delete_breaker(self, breaker_id: str, save: bool = True) -> None:
        self._breaker_cfg(breaker_id)
        self.sim.scenario.breakers = [b for b in self.sim.scenario.breakers if b.id != breaker_id]
        self.sim.breakers.pop(breaker_id, None)
        await self.sim.modbus.detach(breaker_id)
        if save:
            self.sim.save()

    def command_breaker(self, breaker_id: str, cmd: BreakerCommand) -> None:
        self.require_in_service(breaker_id)
        self._breaker_cfg(breaker_id)
        rt = self.sim.breakers[breaker_id].runtime
        try:
            if cmd.action in ("close", "open"):
                rt.command(cmd.action == "close", time.monotonic())
            elif cmd.action == "reset":
                rt.reset()  # local reset at the device (SDE: manual reset, per datasheet)
            else:
                rt.trip()
        except BreakerRejected as exc:
            raise PlantError(f"Mando rechazado: {exc}", 409) from exc

    def _breaker_cfg(self, breaker_id: str) -> BreakerConfig:
        for b in self.sim.scenario.breakers:
            if b.id == breaker_id:
                return b
        raise PlantError(f"Interruptor {breaker_id} no existe", 404)

    # ------------------------------------------------------------------ environment
    def set_site(self, site: SiteProfile) -> None:
        self.sim.scenario.site = site
        self.sim.save()

    def set_clock(self, time_value: datetime | None, speed: float | None,
                  paused: bool | None) -> None:
        clock = self.sim.clock
        if time_value is not None:
            clock.set_time(time_value)
        if speed is not None:
            clock.set_speed(speed)
            self.sim.scenario.speed = clock.speed
        if paused is not None:
            clock.set_paused(paused)
        self.sim.save()

    def set_weather(self, cfg: WeatherConfig) -> None:
        self.sim.scenario.weather = cfg
        self.sim._apply_weather_cfg()
        if cfg.mode == "clear":
            self.sim.clouds.clear()
        self.sim.save()

    def inject_cloud(self, opacity: float, duration_s: float) -> None:
        if self.sim.scenario.weather.mode != "auto":
            self.set_weather(WeatherConfig(mode="auto",
                                           cloudiness_override=self.sim.scenario.weather.cloudiness_override))
        self.sim.clouds.inject(self.sim.clock.now, opacity, duration_s)

    @staticmethod
    def _replace(items: list, item_id: str, new) -> None:
        for k, it in enumerate(items):
            if it.id == item_id:
                items[k] = new
                return

    # ------------------------------------------------------------------ weather stations
    def _array_plane(self) -> tuple[float, float]:
        for inv in self.sim.scenario.inverters:
            if inv.mppts:
                return inv.mppts[0].tilt_deg, inv.mppts[0].azimuth_deg
        return 10.0, 180.0

    async def add_station(self, data: StationCreate, station_id: str | None = None,
                          keep_plane: StationConfig | None = None) -> StationConfig:
        spec = SENSORS.get(data.spec_key)
        if not spec:
            raise PlantError(f"Sensor {data.spec_key} no está en el catálogo", 404)
        transport = self._resolve_transport(data.transport, spec.transports,
                                            spec.default_unit_id, self._used_ports())
        tilt, azimuth = self._array_plane()
        cfg = StationConfig(
            id=station_id or _new_id("met"), name=data.name or f"{spec.brand.split(' (')[0]} {spec.model}",
            spec_key=spec.key,
            tilt_deg=data.tilt_deg if data.tilt_deg is not None else tilt,
            azimuth_deg=data.azimuth_deg if data.azimuth_deg is not None else azimuth,
            spatial_offset_s=keep_plane.spatial_offset_s if keep_plane else
            round(random.uniform(0, 30), 1),
            transport=transport)
        self.sim.scenario.stations.append(cfg)
        await self.sim._mount_station(cfg)
        self.sim.save()
        return cfg

    async def update_station(self, station_id: str, data: StationCreate) -> StationConfig:
        old = self._station_cfg(station_id)
        await self.delete_station(station_id, save=False)
        try:
            return await self.add_station(data, station_id=station_id, keep_plane=old)
        except PlantError:
            self.sim.scenario.stations.append(old)
            await self.sim._mount_station(old)
            raise

    async def delete_station(self, station_id: str, save: bool = True) -> None:
        self._station_cfg(station_id)
        self.sim.scenario.stations = [s for s in self.sim.scenario.stations if s.id != station_id]
        self.sim.stations.pop(station_id, None)
        await self.sim.modbus.detach(station_id)
        if save:
            self.sim.save()

    def _station_cfg(self, station_id: str) -> StationConfig:
        slot = self.sim.stations.get(station_id)
        if not slot:
            raise PlantError(f"Estación {station_id} no existe", 404)
        return slot.cfg
