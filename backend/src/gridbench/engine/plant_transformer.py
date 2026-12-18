"""Plant service part for MV/LV transformers (create / update / delete, datasheet checks)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from ..domain.grid import ElectricalSystem
from ..domain.thermal_monitor import FAULTS, Nt935Config, Nt935Settings
from ..domain.transformer import TRANSFORMERS, TransformerConfig
from ..domain.transport import TransportConfig
from .errors import PlantError

if TYPE_CHECKING:
    from .simulation import Simulation

VOLTAGE_TOLERANCE = 0.01  # bus nominal vs datasheet voltage
_THREE_PHASE = (ElectricalSystem.TRI_TRIFILAR, ElectricalSystem.TRI_TETRAFILAR)


class TransformerCreate(BaseModel):
    spec_key: str
    name: str | None = Field(default=None, max_length=60)
    kva: float = Field(gt=0, le=12000)
    hv_bus_id: str
    lv_bus_id: str
    tap: int = Field(default=0, ge=-4, le=4)
    z_pct: float | None = Field(default=None, gt=0, le=20)
    # Tecsystem NT935 AD: Modbus RTU only (RS-485). None = no thermal monitor.
    monitor_transport: TransportConfig | None = None
    monitor_settings: Nt935Settings | None = None
    monitor_mode: str = Field(default="safe", pattern="^(safe|model)$")


class TransformerFromMv(BaseModel):
    """Add a transformer below an MV busbar: the LV busbar is created with the chosen voltage."""

    spec_key: str
    name: str | None = Field(default=None, max_length=60)
    kva: float = Field(gt=0, le=12000)
    lv_v: float = Field(gt=0, le=1000)
    lv_system: ElectricalSystem = ElectricalSystem.TRI_TETRAFILAR
    lv_name: str | None = Field(default=None, max_length=60)
    tap: int = Field(default=0, ge=-4, le=4)
    z_pct: float | None = Field(default=None, gt=0, le=20)
    monitor_transport: TransportConfig | None = None
    monitor_mode: str = Field(default="safe", pattern="^(safe|model)$")


class MonitorChannel(BaseModel):
    channel: int = Field(ge=1, le=4)
    fault: str = ""                      # "" | "foc" (open) | "fcc" (short)
    override_c: float | None = Field(default=None, ge=-48, le=240)


class MonitorMode(BaseModel):
    mode: str = Field(pattern="^(safe|model)$")
    clear_overrides: bool = False


NT935_TRANSPORTS = ["rtu"]
NT935_DEFAULTS = {"unit_id": 1, "baudrate": 19200, "parity": "E"}


def _near(v: float, options: list[float]) -> bool:
    return any(abs(v - o) <= o * VOLTAGE_TOLERANCE for o in options)


class TransformerPlantMixin:
    sim: Simulation

    async def add_transformer(self, data: TransformerCreate, tid: str | None = None,
                              keep: object | None = None) -> TransformerConfig:
        spec = TRANSFORMERS.get(data.spec_key)
        if spec is None:
            raise PlantError(f"Transformador {data.spec_key} no está en el catálogo", 404)
        if data.kva not in spec.ratings_kva:
            raise PlantError(f"{spec.model}: potencias de ficha "
                             f"{', '.join(f'{k:g}' for k in spec.ratings_kva)} kVA")
        hv, lv = self._bus(data.hv_bus_id), self._bus(data.lv_bus_id)  # type: ignore[attr-defined]
        if hv.id == lv.id:
            raise PlantError("AT y BT deben ser barrajes distintos")
        for bus, side, options in ((hv, "AT", spec.hv_options_v), (lv, "BT", spec.lv_options_v)):
            if bus.system not in _THREE_PHASE:
                raise PlantError(f"{side}: {bus.name} no es trifásico ({spec.vector_group})")
            if not _near(bus.nominal_v, options):
                raise PlantError(f"{side}: {bus.name} a {bus.nominal_v:g} V no coincide con la ficha "
                                 f"({', '.join(f'{v:g}' for v in options)} V)")
        if not spec.taps_min <= data.tap <= spec.taps_max:
            raise PlantError(f"Tap {data.tap}: la ficha permite {spec.taps_min}…+{spec.taps_max} × 2,5 %")
        for t in self.sim.scenario.transformers:
            if t.id == tid:
                continue
            if t.lv_bus_id == lv.id:
                raise PlantError(f"{lv.name} ya está alimentado por {t.name}")
            if t.lv_bus_id == hv.id and t.hv_bus_id == lv.id:
                raise PlantError("Conexión circular entre barrajes")
        monitor = None
        if data.monitor_transport is not None or data.monitor_settings is not None:
            t = data.monitor_transport or TransportConfig(mode="rtu", **NT935_DEFAULTS)
            t = self._resolve_transport(t, NT935_TRANSPORTS, 1, self._used_ports())  # type: ignore[attr-defined]
            monitor = Nt935Config(transport=t, settings=data.monitor_settings or Nt935Settings(),
                                  mode=data.monitor_mode)
        cfg = TransformerConfig(id=tid or f"tr-{uuid.uuid4().hex[:6]}",
                                name=data.name or f"Trafo {data.kva:g} kVA", spec_key=spec.key,
                                kva=data.kva, hv_bus_id=hv.id, lv_bus_id=lv.id, tap=data.tap,
                                z_pct=data.z_pct, monitor=monitor)
        self.sim.scenario.transformers.append(cfg)
        slot = await self.sim.mount_transformer(cfg)
        if keep is not None and slot.monitor is not None:      # thermal state survives an edit
            slot.monitor.winding, slot.monitor.core = keep.winding, keep.core  # type: ignore[attr-defined]
            slot.monitor.tmax, slot.monitor.story = keep.tmax, keep.story      # type: ignore[attr-defined]
        self.sim.save()
        return cfg

    async def add_transformer_below(self, mv_id: str, data: TransformerFromMv) -> TransformerConfig:
        """MV busbar → transformer → new LV busbar at the voltage picked from the datasheet."""
        from .plant import BusCreate
        mv = self._bus(mv_id)  # type: ignore[attr-defined]
        if not mv.is_mv:
            raise PlantError(f"{mv.name} no es de media tensión: el transformador va debajo de un barraje de MT")
        spec = TRANSFORMERS.get(data.spec_key)
        if spec is None:
            raise PlantError(f"Transformador {data.spec_key} no está en el catálogo", 404)
        if not _near(data.lv_v, spec.lv_options_v):
            raise PlantError(f"{spec.model}: BT de ficha {', '.join(f'{v:g}' for v in spec.lv_options_v)} V")
        lv = self.create_bus(BusCreate(  # type: ignore[attr-defined]
            name=data.lv_name or f"BT {data.lv_v:g} V ({data.name or f'{data.kva:g} kVA'})",
            nominal_v=data.lv_v, system=data.lv_system))
        try:
            return await self.add_transformer(TransformerCreate(
                spec_key=data.spec_key, name=data.name, kva=data.kva, hv_bus_id=mv.id, lv_bus_id=lv.id,
                tap=data.tap, z_pct=data.z_pct, monitor_transport=data.monitor_transport,
                monitor_mode=data.monitor_mode))
        except PlantError:
            await self.delete_bus(lv.id)  # type: ignore[attr-defined]
            raise

    async def update_transformer(self, tid: str, data: TransformerCreate) -> TransformerConfig:
        old = self._transformer_cfg(tid)
        keep = self.sim.transformers[tid].monitor
        await self.delete_transformer(tid, save=False)
        try:
            return await self.add_transformer(data, tid=tid, keep=keep)
        except PlantError:
            self.sim.scenario.transformers.append(old)
            await self.sim.mount_transformer(old)
            raise

    async def delete_transformer(self, tid: str, save: bool = True) -> None:
        self._transformer_cfg(tid)
        self.sim.scenario.transformers = [t for t in self.sim.scenario.transformers if t.id != tid]
        await self.sim.unmount_transformer(tid)
        if save:
            self.sim.save()

    def set_monitor_channel(self, tid: str, data: MonitorChannel) -> None:
        """Inject a Pt100 fault or force a temperature on one NT935 channel (tests)."""
        self._transformer_cfg(tid)
        mon = self.sim.transformers[tid].monitor
        if mon is None:
            raise PlantError("El transformador no tiene monitor NT935", 404)
        if data.fault not in FAULTS:
            raise PlantError("Falla de sonda: '', 'foc' (abierta) o 'fcc' (en corto)")
        i = data.channel - 1
        mon.fault[i] = data.fault
        mon.override[i] = data.override_c

    def set_monitor_mode(self, tid: str, data: MonitorMode) -> None:
        self._transformer_cfg(tid)
        mon = self.sim.transformers[tid].monitor
        if mon is None:
            raise PlantError("El transformador no tiene monitor NT935", 404)
        mon.cfg.mode = data.mode  # type: ignore[assignment]
        if data.clear_overrides:
            mon.override = [None] * 4
            mon.fault = [""] * 4
        self.sim.save()

    def _transformer_cfg(self, tid: str) -> TransformerConfig:
        slot = self.sim.transformers.get(tid)
        if not slot:
            raise PlantError(f"Transformador {tid} no existe", 404)
        return slot.cfg
