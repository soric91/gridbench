"""Siemens PAC3200, Carlo Gavazzi EM24 and Janitza UMG 96RM: read over Modbus TCP exactly as
the maker's document says and compare with the simulated reading."""

from __future__ import annotations

import struct
from datetime import datetime

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BusCreate, InverterCreate, MeterCreate, PlantService
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

from conftest import next_port


def f32(r): return struct.unpack(">f", struct.pack(">HH", *r))[0]
def f64(r): return struct.unpack(">d", struct.pack(">HHHH", *r))[0]
def i32_lsw(r): return struct.unpack(">i", struct.pack(">HH", r[1], r[0]))[0]


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=7)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0, 0))
    await sim.start()
    svc = PlantService(sim)
    bus = svc.create_bus(BusCreate(name="BT", nominal_v=480, system=ElectricalSystem.TRI_TETRAFILAR))
    await svc.add_inverters(InverterCreate(
        spec_key="huawei_sun2000_100ktl_ush0", bus_id=bus.id,
        transport=TransportConfig(mode="tcp", tcp_port=next_port(), unit_id=1)))
    svc.set_energized(bus.id, True)
    yield sim, svc, bus
    await sim.stop()


async def _meter(sim, svc, bus, key):
    m = await svc.add_meter(bus.id, MeterCreate(
        spec_key=key, ct_primary_a=400, ct_secondary_a=5,
        transport=TransportConfig(mode="tcp", tcp_port=next_port(), unit_id=3)))
    for _ in range(300):
        sim.tick(1.0)
    c = AsyncModbusTcpClient("127.0.0.1", port=m.transport.tcp_port)
    assert await c.connect()
    return c, sim.meters[m.id].runtime.reading


async def test_siemens_pac3200(plant):
    c, rd = await _meter(*plant, "siemens_pac3200")
    hr = (await c.read_holding_registers(1, count=70, device_id=3)).registers
    ir = (await c.read_input_registers(1, count=70, device_id=3)).registers
    assert hr == ir                                                  # FC03 = FC04
    assert f32(hr[0:2]) == pytest.approx(rd.v_ln[0], rel=1e-3)       # offset 1 Va-n
    assert f32(hr[54:56]) == pytest.approx(rd.frequency_hz, abs=0.01)  # offset 55
    assert f32(hr[64:66]) == pytest.approx(rd.p_total, rel=0.02)     # offset 65 total W
    assert f32(hr[64:66]) < -50_000                                  # exporting PV
    e = (await c.read_holding_registers(801, count=12, device_id=3)).registers
    assert f64(e[8:12]) == pytest.approx(rd.export_kwh * 1000, rel=1e-3)  # 809 export T1 Wh
    c.close()


async def test_gavazzi_em24(plant):
    c, rd = await _meter(*plant, "gavazzi_em24_e1")
    r = (await c.read_input_registers(0x0000, count=0x52, device_id=3)).registers
    assert i32_lsw(r[0:2]) / 10 == pytest.approx(rd.v_ln[0], rel=1e-3)
    assert i32_lsw(r[0x28:0x2A]) / 10 == pytest.approx(rd.p_total, rel=0.02)
    assert r[0x33] / 10 == pytest.approx(rd.frequency_hz, abs=0.1)
    assert i32_lsw(r[0x4E:0x50]) / 10 == pytest.approx(rd.export_kwh, abs=0.1)
    hr = (await c.read_holding_registers(0x0000, count=0x52, device_id=3)).registers
    assert hr == r
    c.close()


async def test_janitza_umg96rm(plant):
    c, rd = await _meter(*plant, "janitza_umg96rm")
    r = (await c.read_holding_registers(19000, count=78, device_id=3)).registers
    assert f32(r[0:2]) == pytest.approx(rd.v_ln[0], rel=1e-3)
    assert f32(r[26:28]) == pytest.approx(rd.p_total, rel=0.02)          # 19026 Psum
    assert f32(r[50:52]) == pytest.approx(rd.frequency_hz, abs=0.01)     # 19050
    assert f32(r[76:78]) == pytest.approx(rd.export_kwh * 1000, rel=1e-3)  # 19076 delivered
    c.close()
