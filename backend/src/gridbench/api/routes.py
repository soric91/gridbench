"""REST + WebSocket API of the simulator."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
from datetime import datetime

from fastapi import Query, APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from serial.tools import list_ports

from ..devices.catalog import BESS, INVERTERS, METERS, SENSORS
from ..domain.design import suggest_mppts
from ..domain.grid import SYSTEM_LABELS, VOLTAGE_PRESETS
from ..domain.pv import PV_MODULES
from ..domain.site import SITE_PRESETS, SiteProfile
from ..engine.link import PROTOCOL
from ..engine.plant import (StationCreate, BreakerCommand, BreakerCreate, BusCreate, InverterCommand, InverterCreate, MeterCreate, PlantError,
                            PlantService)
from ..engine.plant_bess import BatteryCommand, BatteryCreate
from ..domain.consumer_presets import catalog as consumer_presets_catalog
from ..engine import scenario_file
from ..engine.plant_remote_io import RemoteIoCreate, RemoteIoInput
from ..domain.comm import STANDARD_BAUDS, detected_serial_ports, is_serial_device, local_ipv4
from ..engine.plant_comm import SerialBusCreate
from ..engine.plant_transformer import MonitorChannel, MonitorMode, TransformerCreate, TransformerFromMv
from ..domain.transformer import TRANSFORMERS
from ..domain.remote_io import IO_MODULES
from ..devices.switchgear import SWITCHGEAR
from ..engine.scenario import Scenario, WeatherConfig
from ..engine.simulation import Simulation
from ..engine.snapshot import register_table, snapshot

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api")
ws_router = APIRouter()
STATE_PUSH_S = 1.0


def _sim(request: Request) -> Simulation:
    return request.app.state.sim


def _plant(request: Request) -> PlantService:
    return request.app.state.plant


async def _guard(coro):
    try:
        return await coro
    except PlantError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _guard_sync(fn, *args):
    try:
        return fn(*args)
    except PlantError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


# ------------------------------------------------------------------ catalog / state
@router.get("/catalog")
def catalog() -> dict:
    return {
        "inverters": [s.model_dump() for s in INVERTERS.values()],
        "meters": [s.model_dump() for s in METERS.values()],
        "sensors": [s.model_dump() for s in SENSORS.values()],
        "transformers": [t.model_dump() for t in TRANSFORMERS.values()],
        "switchgear": [s.model_dump() for s in SWITCHGEAR.values() if not s.legacy],
        "io_modules": [{"key": m.key, "kind": m.kind, "channels": m.channels, "label": m.label,
                        "lo": m.lo, "hi": m.hi, "unit": m.unit, "words": m.words}
                       for m in IO_MODULES.values()],
        "batteries": [s.model_dump() for s in BESS.values()],
        "modules": [m.model_dump() for m in PV_MODULES.values()],
        "sites": [s.model_dump() for s in SITE_PRESETS.values()],
        "voltage_presets": VOLTAGE_PRESETS,
        "systems": [{"key": k.value, "label": v} for k, v in SYSTEM_LABELS.items()],
        "link_protocol": PROTOCOL,
    }


@router.get("/serial-ports")
def serial_ports() -> list[dict]:
    return [{"device": p.device, "description": p.description} for p in list_ports.comports()]


@router.get("/state")
def state(request: Request) -> dict:
    return snapshot(_sim(request))


@router.get("/history")
def history(request: Request, scope: str = Query("recent", pattern="^(recent|day)$")) -> list[dict]:
    """recent: 1 sample per real second (~12 min); day: 1 per simulated minute (24 h)."""
    sim = _sim(request)
    return list(sim.balance.trend if scope == "day" else sim.history)


@router.get("/devices/{device_id}/registers")
def registers(device_id: str, request: Request) -> dict:
    sim = _sim(request)
    slot = sim.inverters.get(device_id) or sim.meters.get(device_id) \
        or sim.breakers.get(device_id) or sim.stations.get(device_id) \
        or sim.batteries.get(device_id) or sim.remote_io.get(device_id)
    if not slot:
        tr = sim.transformers.get(device_id)
        if tr is not None and tr.monitor_endpoint is not None:   # NT935 on the transformer
            return {"profile": tr.monitor_profile.label, "unit_id": tr.monitor_endpoint.unit_id,
                    "rows": register_table(tr.monitor_endpoint)}
        raise HTTPException(404, "Dispositivo no existe")
    if slot.endpoint is None:
        raise HTTPException(404, "Equipo cableado: no tiene mapa Modbus (ver su ficha)")
    return {"profile": slot.profile.label, "unit_id": slot.endpoint.unit_id,
            "rows": register_table(slot.endpoint)}


# ------------------------------------------------------------------ communications
@router.get("/comm")
def comm(request: Request) -> dict:
    """Serial buses of the plant, serial devices seen by the container, host IPv4 addresses."""
    sim = _sim(request)
    users: dict[str, int] = {}
    for t in _plant(request)._transports():
        if t.mode == "rtu" and t.serial_port:
            users[t.serial_port] = users.get(t.serial_port, 0) + 1
    return {
        "serial_buses": [{**b.model_dump(), "present": is_serial_device(b.device),
                          "devices": users.get(b.device, 0)} for b in sim.scenario.serial_buses],
        "serial_detected": detected_serial_ports(),
        "ips": local_ipv4(),
        "bauds": list(STANDARD_BAUDS),
    }


@router.post("/comm/serial-buses", status_code=201)
def add_serial_bus(body: SerialBusCreate, request: Request) -> dict:
    return _guard_sync(_plant(request).add_serial_bus, body).model_dump()


@router.put("/comm/serial-buses/{bus_id}")
async def update_serial_bus(bus_id: str, body: SerialBusCreate, request: Request) -> dict:
    return (await _guard(_plant(request).update_serial_bus(bus_id, body))).model_dump()


@router.delete("/comm/serial-buses/{bus_id}", status_code=204)
def delete_serial_bus(bus_id: str, request: Request) -> None:
    _guard_sync(_plant(request).delete_serial_bus, bus_id)


# ------------------------------------------------------------------ Modbus traffic
def _device_names(sim) -> dict[str, tuple[str, str]]:
    names: dict[str, tuple[str, str]] = {}
    for kind, slots in (("Inversor", sim.inverters), ("Medidor", sim.meters),
                        ("Interruptor", sim.breakers), ("Estación", sim.stations),
                        ("BESS", sim.batteries), ("E/S remota", sim.remote_io)):
        for did, slot in slots.items():
            names[did] = (slot.cfg.name, kind)
    for tid, t in sim.transformers.items():
        names[tid] = (f"{t.cfg.name} — NT935", "Monitor térmico")
    return names


@router.get("/modbus/traffic")
def modbus_traffic(request: Request, devices: str = "", since: int = 0,
                   limit: int = Query(default=300, ge=1, le=2000), errors_only: bool = False) -> dict:
    """Request log. devices = comma-separated ids ('' = all); since = last seq already seen."""
    sim = _sim(request)
    log = sim.modbus.traffic
    wanted = {d for d in devices.split(",") if d} or None
    names = _device_names(sim)
    rates = log.rates()
    return {
        "last_seq": log.last_seq,
        "devices": [{"id": ep.device_id, "name": names.get(ep.device_id, (ep.device_id, ""))[0],
                     "kind": names.get(ep.device_id, ("", ""))[1], "unit_id": ep.unit_id,
                     "label": t.endpoint_label, **rates.get(ep.device_id, {"rate": 0.0, "total": 0,
                                                                         "errors": 0, "last": 0.0})}
                    for ep, t in sim.modbus.endpoints()],
        "entries": log.query(wanted, since, limit, errors_only),
    }


@router.delete("/modbus/traffic", status_code=204)
def clear_modbus_traffic(request: Request) -> None:
    _sim(request).modbus.traffic.clear()


# ------------------------------------------------------------------ environment
class ClockPatch(BaseModel):
    time: datetime | None = None
    speed: float | None = Field(default=None, ge=0.1, le=3600)
    paused: bool | None = None


class CloudInject(BaseModel):
    opacity: float = Field(default=0.7, ge=0.05, le=0.95)
    duration_s: float = Field(default=180, ge=5, le=7200)


@router.put("/clock")
def set_clock(body: ClockPatch, request: Request) -> dict:
    _plant(request).set_clock(body.time, body.speed, body.paused)
    return {"ok": True}


@router.put("/site")
def set_site(body: SiteProfile, request: Request) -> dict:
    _plant(request).set_site(body)
    return {"ok": True}


@router.put("/weather")
def set_weather(body: WeatherConfig, request: Request) -> dict:
    _plant(request).set_weather(body)
    return {"ok": True}


@router.post("/weather/cloud")
def inject_cloud(body: CloudInject, request: Request) -> dict:
    _plant(request).inject_cloud(body.opacity, body.duration_s)
    return {"ok": True}


# ------------------------------------------------------------------ buses
class EnergizeBody(BaseModel):
    on: bool


@router.post("/buses", status_code=201)
def create_bus(body: BusCreate, request: Request) -> dict:
    return _guard_sync(_plant(request).create_bus, body).model_dump()


@router.patch("/buses/{bus_id}")
def update_bus(bus_id: str, body: dict, request: Request) -> dict:
    return _guard_sync(_plant(request).update_bus, bus_id, body).model_dump()


@router.post("/buses/{bus_id}/energize")
def energize(bus_id: str, body: EnergizeBody, request: Request) -> dict:
    return _guard_sync(_plant(request).set_energized, bus_id, body.on).model_dump()


@router.delete("/buses/{bus_id}", status_code=204)
async def delete_bus(bus_id: str, request: Request) -> None:
    await _guard(_plant(request).delete_bus(bus_id))


# ------------------------------------------------------------------ meters
@router.post("/buses/{bus_id}/meters", status_code=201)
async def add_meter(bus_id: str, body: MeterCreate, request: Request) -> dict:
    return (await _guard(_plant(request).add_meter(bus_id, body))).model_dump()


@router.put("/meters/{meter_id}")
async def update_meter(meter_id: str, body: MeterCreate, request: Request) -> dict:
    return (await _guard(_plant(request).update_meter(meter_id, body))).model_dump()


@router.delete("/meters/{meter_id}", status_code=204)
async def delete_meter(meter_id: str, request: Request) -> None:
    await _guard(_plant(request).delete_meter(meter_id))


# ------------------------------------------------------------------ weather stations
@router.post("/stations", status_code=201)
async def add_station(body: StationCreate, request: Request) -> dict:
    return (await _guard(_plant(request).add_station(body))).model_dump()


@router.put("/stations/{station_id}")
async def update_station(station_id: str, body: StationCreate, request: Request) -> dict:
    return (await _guard(_plant(request).update_station(station_id, body))).model_dump()


@router.delete("/stations/{station_id}", status_code=204)
async def delete_station(station_id: str, request: Request) -> None:
    await _guard(_plant(request).delete_station(station_id))


# ------------------------------------------------------------------ remote I/O (EX-1130)
@router.post("/remote-io", status_code=201)
async def add_remote_io(body: RemoteIoCreate, request: Request) -> dict:
    return (await _guard(_plant(request).add_remote_io(body))).model_dump()


@router.put("/remote-io/{rio_id}")
async def update_remote_io(rio_id: str, body: RemoteIoCreate, request: Request) -> dict:
    return (await _guard(_plant(request).update_remote_io(rio_id, body))).model_dump()


@router.delete("/remote-io/{rio_id}", status_code=204)
async def delete_remote_io(rio_id: str, request: Request) -> None:
    await _guard(_plant(request).delete_remote_io(rio_id))


@router.put("/remote-io/{rio_id}/input", status_code=204)
def set_remote_io_input(rio_id: str, body: RemoteIoInput, request: Request) -> None:
    _guard_sync(_plant(request).set_remote_io_input, rio_id, body)


# ------------------------------------------------------------------ transformers
@router.post("/transformers", status_code=201)
async def add_transformer(body: TransformerCreate, request: Request) -> dict:
    return (await _guard(_plant(request).add_transformer(body))).model_dump()


@router.post("/buses/{bus_id}/transformers", status_code=201)
async def add_transformer_below(bus_id: str, body: TransformerFromMv, request: Request) -> dict:
    return (await _guard(_plant(request).add_transformer_below(bus_id, body))).model_dump()


@router.put("/transformers/{tid}")
async def update_transformer(tid: str, body: TransformerCreate, request: Request) -> dict:
    return (await _guard(_plant(request).update_transformer(tid, body))).model_dump()


@router.delete("/transformers/{tid}", status_code=204)
async def delete_transformer(tid: str, request: Request) -> None:
    await _guard(_plant(request).delete_transformer(tid))


@router.put("/transformers/{tid}/monitor/mode", status_code=204)
def set_monitor_mode(tid: str, body: MonitorMode, request: Request) -> None:
    _guard_sync(_plant(request).set_monitor_mode, tid, body)


@router.put("/transformers/{tid}/monitor/channel", status_code=204)
def set_monitor_channel(tid: str, body: MonitorChannel, request: Request) -> None:
    _guard_sync(_plant(request).set_monitor_channel, tid, body)


# ------------------------------------------------------------------ breakers
@router.post("/buses/{bus_id}/breakers", status_code=201)
async def add_breaker(bus_id: str, body: BreakerCreate, request: Request) -> dict:
    return (await _guard(_plant(request).add_breaker(bus_id, body))).model_dump()


@router.put("/breakers/{breaker_id}")
async def update_breaker(breaker_id: str, body: BreakerCreate, request: Request) -> dict:
    return (await _guard(_plant(request).update_breaker(breaker_id, body))).model_dump()


@router.post("/breakers/{breaker_id}/command")
def command_breaker(breaker_id: str, body: BreakerCommand, request: Request) -> dict:
    _guard_sync(_plant(request).command_breaker, breaker_id, body)
    return {"ok": True}


@router.delete("/breakers/{breaker_id}", status_code=204)
async def delete_breaker(breaker_id: str, request: Request) -> None:
    await _guard(_plant(request).delete_breaker(breaker_id))


# ------------------------------------------------------------------ inverters
@router.get("/design/{spec_key}")
def design(spec_key: str, request: Request, module_key: str | None = None) -> list[dict]:
    spec = INVERTERS.get(spec_key)
    if not spec:
        raise HTTPException(404, "Inversor no existe")
    if module_key and module_key not in PV_MODULES:
        raise HTTPException(404, "Módulo no existe")
    return [m.model_dump() for m in suggest_mppts(spec, _sim(request).scenario.site, module_key)]


@router.post("/inverters", status_code=201)
async def add_inverters(body: InverterCreate, request: Request) -> list[dict]:
    return [c.model_dump() for c in await _guard(_plant(request).add_inverters(body))]


@router.patch("/inverters/{inv_id}")
async def update_inverter(inv_id: str, body: dict, request: Request) -> dict:
    return (await _guard(_plant(request).update_inverter(inv_id, body))).model_dump()


@router.post("/inverters/{inv_id}/command")
def command(inv_id: str, body: InverterCommand, request: Request) -> dict:
    _guard_sync(_plant(request).command_inverter, inv_id, body)
    return {"ok": True}


@router.delete("/inverters/{inv_id}", status_code=204)
async def delete_inverter(inv_id: str, request: Request) -> None:
    await _guard(_plant(request).delete_inverter(inv_id))


# ------------------------------------------------------------------ batteries (BESS)
@router.post("/batteries", status_code=201)
async def add_battery(body: BatteryCreate, request: Request) -> dict:
    return (await _guard(_plant(request).add_battery(body))).model_dump()


@router.get("/batteries")
def list_batteries(request: Request) -> list[dict]:
    return [b for b in snapshot(_sim(request))["batteries"]]


@router.patch("/batteries/{battery_id}")
async def update_battery(battery_id: str, body: dict, request: Request) -> dict:
    return (await _guard(_plant(request).update_battery(battery_id, body))).model_dump()


@router.post("/batteries/{battery_id}/command")
def command_battery(battery_id: str, body: BatteryCommand, request: Request) -> dict:
    _guard_sync(_plant(request).command_battery, battery_id, body)
    return {"ok": True}


@router.delete("/batteries/{battery_id}", status_code=204)
async def delete_battery(battery_id: str, request: Request) -> None:
    await _guard(_plant(request).delete_battery(battery_id))


# ------------------------------------------------------------------ consumers (no Modbus)
@router.get("/consumers/presets")
def consumer_presets() -> dict:
    return consumer_presets_catalog()


@router.get("/consumers")
def list_consumers(request: Request) -> list[dict]:
    return snapshot(_sim(request))["consumers"]


@router.post("/consumers", status_code=201)
def add_consumer(body: dict, request: Request) -> dict:
    return _guard_sync(_plant(request).add_consumer, body).model_dump()


@router.patch("/consumers/{consumer_id}")
def update_consumer(consumer_id: str, body: dict, request: Request) -> dict:
    return _guard_sync(_plant(request).update_consumer, consumer_id, body).model_dump()


@router.delete("/consumers/{consumer_id}", status_code=204)
def delete_consumer(consumer_id: str, request: Request) -> None:
    _guard_sync(_plant(request).delete_consumer, consumer_id)


# ------------------------------------------------------------------ in / out of service
class ServiceBody(BaseModel):
    in_service: bool


@router.post("/devices/{device_id}/service")
async def set_service(device_id: str, body: ServiceBody, request: Request) -> dict:
    """Take any plant item out of service (kept, not simulated, Modbus silent) or back."""
    return await _guard(_plant(request).set_in_service(device_id, body.in_service))


# ------------------------------------------------------------------ save / load / share (.gbsim)
class ExportBody(BaseModel):
    password: str = Field(min_length=scenario_file.MIN_PASSWORD, max_length=256)
    name: str = Field(default="", max_length=80)
    include_clock: bool = True


class ImportBody(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    data: str = Field(max_length=scenario_file.MAX_FILE * 4 // 3 + 8)   # base64 of the file


def _file_name(name: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in name.strip())[:40].strip("-")
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return f"gridbench-{safe or 'planta'}-{stamp}{scenario_file.EXTENSION}"


@router.post("/scenario/export")
async def export_scenario(body: ExportBody, request: Request) -> Response:
    sim = _sim(request)
    for bat in sim.batteries.values():          # live SOC / counters into the config
        bat.runtime.sync_to_cfg()
    scenario = sim.scenario.model_copy(deep=True)
    clock = sim.clock.now if body.include_clock else None
    try:
        blob = await asyncio.to_thread(scenario_file.encode, scenario, body.password, body.name, clock)
    except scenario_file.ScenarioFileError as exc:
        raise HTTPException(400, str(exc)) from exc
    return Response(blob, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{_file_name(body.name)}"',
        "X-Content-Type-Options": "nosniff"})


@router.post("/scenario/import")
async def import_scenario(body: ImportBody, request: Request) -> dict:
    try:
        blob = base64.b64decode(body.data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(400, "Archivo ilegible") from exc
    try:
        loaded = await asyncio.to_thread(scenario_file.decode, blob, body.password)
    except scenario_file.ScenarioFileError as exc:
        raise HTTPException(400, str(exc)) from exc
    await _swap_simulation(request.app, loaded.scenario, loaded.clock)
    return {"name": loaded.name, "saved_at": loaded.saved_at,
            "summary": scenario_file.summary(loaded.scenario)}


class ResetBody(BaseModel):
    keep_site: bool = True       # keep location, weather and speed; drop every device


@router.post("/scenario/reset")
async def reset_scenario(body: ResetBody, request: Request) -> dict:
    """Clean slate: an empty plant (no buses, devices, consumers or serial buses)."""
    old = _sim(request).scenario
    fresh = (Scenario(site=old.site, weather=old.weather, speed=old.speed)
             if body.keep_site else Scenario())
    await _swap_simulation(request.app, fresh, None)
    return {"summary": scenario_file.summary(fresh)}


async def _swap_simulation(app, scenario: Scenario, clock: datetime | None) -> None:
    """Stop the running plant (frees every Modbus port), start the loaded one. If it cannot
    start, the previous plant is restored and the error is reported."""
    old: Simulation = app.state.sim
    previous = old.scenario.model_copy(deep=True)
    await old.stop()
    new = Simulation(scenario, persist=old.persist)
    if clock:
        new.clock.set_time(clock)
    try:
        await new.start()
    except Exception as exc:
        log.exception("No se pudo iniciar la planta cargada")
        await new.stop()
        back = Simulation(previous, persist=old.persist)
        back.clock.set_time(old.clock.now)
        await back.start()
        app.state.sim, app.state.plant = back, PlantService(back)
        raise HTTPException(409, f"No se pudo iniciar la planta cargada: {exc}") from exc
    app.state.sim, app.state.plant = new, PlantService(new)
    new.save()


# ------------------------------------------------------------------ websockets
@ws_router.websocket("/ws/state")
async def ws_state(ws: WebSocket) -> None:
    await ws.accept()
    try:
        while True:
            await ws.send_json(snapshot(ws.app.state.sim))
            await asyncio.sleep(STATE_PUSH_S)
    except (WebSocketDisconnect, RuntimeError):
        return


@ws_router.websocket("/ws/link")
async def ws_link(ws: WebSocket) -> None:
    """Energy link stream (gridbench.link.v1). Clients may publish inverter.output."""
    await ws.accept()
    sim: Simulation = ws.app.state.sim
    queue = sim.link.subscribe()

    async def sender() -> None:
        while True:
            try:
                msg = await asyncio.wait_for(queue.get(), timeout=2.0)
            except TimeoutError:
                if ws.app.state.sim is not sim:      # plant replaced: client must reconnect
                    await ws.close(code=1012)
                    return
                continue
            await ws.send_json(msg)

    task = asyncio.create_task(sender())
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send_json({"type": "error", "error": "JSON inválido"})
                continue
            error = sim.link.publish_external(msg) if isinstance(msg, dict) else "objeto requerido"
            if error:
                await ws.send_json({"type": "error", "error": error})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        task.cancel()
        sim.link.unsubscribe(queue)
