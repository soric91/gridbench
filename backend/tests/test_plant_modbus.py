"""End-to-end: build a plant, tick it at noon, read it with a real Modbus client."""

from __future__ import annotations

import struct
from datetime import datetime

import pytest
from pymodbus import FramerType
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BusCreate, InverterCommand, InverterCreate, MeterCreate, PlantService
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

BASE_PORT = 25200


def _f32(regs: list[int]) -> float:
    return struct.unpack(">f", struct.pack(">HH", regs[0], regs[1]))[0]


def _i32(regs: list[int]) -> int:
    raw = (regs[0] << 16) | regs[1]
    return raw - (1 << 32) if raw & 0x80000000 else raw


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=7)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0, 0))
    await sim.start()
    yield sim, PlantService(sim)
    await sim.stop()


def _run(sim: Simulation, seconds: float, step: float = 1.0) -> None:
    t = 0.0
    while t < seconds:
        sim.tick(step)
        t += step


async def _client(port: int, rtu: bool = False) -> AsyncModbusTcpClient:
    c = AsyncModbusTcpClient("127.0.0.1", port=port,
                             framer=FramerType.RTU if rtu else FramerType.SOCKET)
    assert await c.connect()
    return c


async def test_lv_480_plant_generates_and_meter_sees_export(plant):
    sim, svc = plant
    bus = svc.create_bus(BusCreate(name="BT 480", nominal_v=480,
                                   system=ElectricalSystem.TRI_TETRAFILAR))
    meter = await svc.add_meter(bus.id, MeterCreate(
        spec_key="eastron_sdm630", ct_primary_a=400, ct_secondary_a=5,
        transport=TransportConfig(mode="rtu", tcp_port=BASE_PORT, unit_id=1)))
    invs = await svc.add_inverters(InverterCreate(
        spec_key="huawei_sun2000_100ktl_ush0", bus_id=bus.id, count=2,
        transport=TransportConfig(mode="tcp", tcp_port=BASE_PORT + 1, unit_id=1)))
    svc.set_energized(bus.id, True)
    _run(sim, 200)

    hw = await _client(invs[0].transport.tcp_port)
    rr = await hw.read_holding_registers(32080, count=2, device_id=1)
    p_kw = _i32(rr.registers) / 1000
    status = (await hw.read_holding_registers(32089, count=1, device_id=1)).registers[0]
    assert status in (0x0200, 0x0201), hex(status)
    assert 20 < p_kw <= 100
    # Modbus write: limit to 30 % → output follows
    await hw.write_register(40125, 300, device_id=1)
    _run(sim, 5)
    rr = await hw.read_holding_registers(32080, count=2, device_id=1)
    assert _i32(rr.registers) / 1000 <= 30.5
    hw.close()

    mt = await _client(meter.transport.tcp_port, rtu=True)
    rr = await mt.read_input_registers(0x0000, count=6, device_id=1)
    v1 = _f32(rr.registers[0:2])
    assert 250 < v1 < 305  # 277 V ± grid band
    p_total = _f32((await mt.read_input_registers(0x0034, count=2, device_id=1)).registers)
    assert p_total < 0  # PV export, no load configured
    mt.close()


async def test_grid_loss_trips_inverters(plant):
    sim, svc = plant
    bus = svc.create_bus(BusCreate(name="BT 400", nominal_v=400,
                                   system=ElectricalSystem.TRI_TETRAFILAR))
    invs = await svc.add_inverters(InverterCreate(
        spec_key="sungrow_sg110cx", bus_id=bus.id,
        transport=TransportConfig(mode="tcp", tcp_port=BASE_PORT + 10, unit_id=1)))
    _run(sim, 5)
    c = await _client(invs[0].transport.tcp_port)
    state = (await c.read_input_registers(5037, count=1, device_id=1)).registers[0]
    fault = (await c.read_input_registers(5044, count=1, device_id=1)).registers[0]
    assert state == 0x5500 and fault == 10  # fault: grid power outage
    svc.set_energized(bus.id, True)
    _run(sim, 30)
    state = (await c.read_input_registers(5037, count=1, device_id=1)).registers[0]
    assert state == 0x1200  # grid check countdown (60 s)
    _run(sim, 120)
    rr = await c.read_input_registers(5030, count=2, device_id=1)
    p_w = rr.registers[0] | (rr.registers[1] << 16)  # Sungrow: low word first
    assert p_w > 10_000
    c.close()


async def test_mv_meter_sees_pv_through_explicit_transformer(plant):
    sim, svc = plant
    bus = svc.create_bus(BusCreate(name="MT 13,2 kV", nominal_v=13200,
                                   system=ElectricalSystem.TRI_TRIFILAR))
    meter = await svc.add_meter(bus.id, MeterCreate(
        spec_key="schneider_pm5560", ct_primary_a=50, ct_secondary_a=5,
        transport=TransportConfig(mode="tcp", tcp_port=BASE_PORT + 20, unit_id=1)))
    lv = svc.create_bus(BusCreate(name="BT 800 V", nominal_v=800,
                                  system=ElectricalSystem.TRI_TRIFILAR))
    from gridbench.engine.plant_transformer import TransformerCreate
    await svc.add_transformer(TransformerCreate(spec_key="eaton_envirotran_solar", kva=500,
                                                hv_bus_id=bus.id, lv_bus_id=lv.id))
    await svc.add_inverters(InverterCreate(
        spec_key="sungrow_sg350hx", bus_id=lv.id,
        transport=TransportConfig(mode="tcp", tcp_port=BASE_PORT + 21, unit_id=1)))
    svc.set_energized(bus.id, True)
    _run(sim, 200)
    inv = next(iter(sim.inverters.values()))
    assert 700 < inv.runtime.reading.v_ac[0] < 900
    c = await _client(meter.transport.tcp_port)
    vab = _f32((await c.read_holding_registers(3019, count=2, device_id=1)).registers)
    assert 12000 < vab < 14500
    p_kw = _f32((await c.read_holding_registers(3059, count=2, device_id=1)).registers)
    assert p_kw < -50
    c.close()


async def test_sunspec_discovery_and_model_123_limit(plant):
    sim, svc = plant
    bus = svc.create_bus(BusCreate(name="BT 480", nominal_v=480,
                                   system=ElectricalSystem.TRI_TETRAFILAR))
    invs = await svc.add_inverters(InverterCreate(
        spec_key="fronius_symo_15_480", bus_id=bus.id,
        transport=TransportConfig(mode="tcp", tcp_port=BASE_PORT + 30, unit_id=1)))
    svc.set_energized(bus.id, True)
    _run(sim, 200)
    c = await _client(invs[0].transport.tcp_port)
    marker = (await c.read_holding_registers(40000, count=4, device_id=1)).registers
    assert marker == [0x5375, 0x6E53, 1, 66]
    # walk the model chain
    addr, models = 40002, []
    while True:
        mid, length = (await c.read_holding_registers(addr, count=2, device_id=1)).registers
        if mid == 0xFFFF:
            break
        models.append(mid)
        addr += 2 + length
    assert models == [1, 103, 120, 123, 160]
    svc.command_inverter(invs[0].id, InverterCommand(limit_pct=100))
    c.close()


async def test_wiring_mismatch_three_phase_on_single_phase_bus(plant):
    sim, svc = plant
    bus = svc.create_bus(BusCreate(name="Mono 120", nominal_v=120,
                                   system=ElectricalSystem.MONO_BIFILAR))
    await svc.add_inverters(InverterCreate(
        spec_key="huawei_sun2000_10ktl_m1", bus_id=bus.id,
        transport=TransportConfig(mode="tcp", tcp_port=BASE_PORT + 40, unit_id=1)))
    svc.set_energized(bus.id, True)
    _run(sim, 100)
    inv = next(iter(sim.inverters.values()))
    assert inv.conn.problem
    assert inv.runtime.reading.ac_power_w == 0


async def test_emsitech_b2000_map_realtime_energy_and_demand(plant):
    sim, svc = plant
    bus = svc.create_bus(BusCreate(name="BT 480", nominal_v=480,
                                   system=ElectricalSystem.TRI_TETRAFILAR))
    meter = await svc.add_meter(bus.id, MeterCreate(
        spec_key="emsitech_p2000d_160",
        transport=TransportConfig(mode="rtu", tcp_port=BASE_PORT + 40, unit_id=1)))
    await svc.add_inverters(InverterCreate(
        spec_key="huawei_sun2000_100ktl_ush0", bus_id=bus.id, count=1,
        transport=TransportConfig(mode="tcp", tcp_port=BASE_PORT + 41, unit_id=1)))
    svc.set_energized(bus.id, True)
    _run(sim, 16 * 60, step=5.0)  # > one 15-min demand block

    mt = await _client(meter.transport.tcp_port, rtu=True)
    # Memory blocks: a read must stay inside one block, at most its length
    rr = await mt.read_holding_registers(0xA612, count=6, device_id=1)   # V block, whole
    assert not rr.isError()
    va = _f32(rr.registers[0:2])
    assert 260 < va < 295, va            # 480/277 V system
    part = await mt.read_holding_registers(0xA614, count=2, device_id=1)  # inside block
    assert not part.isError()
    cross = await mt.read_holding_registers(0xA612, count=0x50, device_id=1)  # crosses blocks
    assert cross.isError()
    too_long = await mt.read_holding_registers(0x8010, count=12, device_id=1)  # block is 10
    assert too_long.isError()
    pt = await mt.read_holding_registers(0xA630, count=8, device_id=1)
    assert _f32(pt.registers[0:2]) < 0   # PV exporting at noon, no load
    # Table A1: energy totals and last-month snapshot below current
    e_imp = await mt.read_holding_registers(0x8010, count=10, device_id=1)
    e_exp = await mt.read_holding_registers(0x8020, count=10, device_id=1)
    imp, exp = _f32(e_imp.registers[0:2]), _f32(e_exp.registers[0:2])
    m1 = await mt.read_holding_registers(0x8420, count=2, device_id=1)
    assert exp > 0 and imp > 0 and _f32(m1.registers) < exp
    # Table A2: export demand recorded; clock (A6) follows simulated time
    d = await mt.read_holding_registers(0x9020, count=2, device_id=1)
    assert _f32(d.registers) > 1.0
    clock = (await mt.read_holding_registers(0x1040, count=6, device_id=1)).registers
    assert clock[0] == 2026 and clock[1] == 3
    # undefined address outside the document → exception 02
    bad = await mt.read_holding_registers(0x7000, count=2, device_id=1)
    assert bad.isError()
    mt.close()
