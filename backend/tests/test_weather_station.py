"""Weather station sensors (irradiance + ambient temperature) read over Modbus RTU-over-TCP."""

from __future__ import annotations

from datetime import datetime

import pytest
from pymodbus import FramerType
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import PlantError, PlantService, StationCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation


def _rtu(port: int, unit: int = 1) -> TransportConfig:
    return TransportConfig(mode="rtu", unit_id=unit, tcp_port=port)


def _i16(w: int) -> int:
    return w - 0x10000 if w & 0x8000 else w


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=7)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    yield sim, PlantService(sim)
    await sim.stop()


async def _client(port: int) -> AsyncModbusTcpClient:
    c = AsyncModbusTcpClient("127.0.0.1", port=port, framer=FramerType.RTU)
    await c.connect()
    return c


async def test_kipp_smp10_irradiance_and_body_temperature(plant):
    sim, svc = plant
    st = await svc.add_station(StationCreate(spec_key="kipp_smp10", transport=_rtu(15661)))
    for _ in range(30):
        sim.tick(1.0)
    c = await _client(15661)
    try:
        rr = await c.read_input_registers(0, count=10, device_id=1)
        assert not rr.isError()
        regs = rr.registers
        assert regs[4] == 0                       # scale factor
        assert 700 < _i16(regs[5]) < 1400         # clear-sky noon POA, W/m² (Bogotá 2640 m)
        amb = sim.env.ambient_c
        assert amb - 1 < _i16(regs[8]) / 10 < amb + 12   # body warmer than air under sun
    finally:
        c.close()
    snap = sim.stations[st.id]
    assert snap.runtime.reading.daily_kwh_m2 > 0


async def test_seven_block_read_gives_irradiance_and_ambient(plant):
    sim, svc = plant
    await svc.add_station(StationCreate(spec_key="seven_3s_is_at", tilt_deg=0, transport=_rtu(15662)))
    sim.tick(1.0)
    c = await _client(15662)
    try:
        rr = await c.read_input_registers(0, count=54, device_id=1)  # whole block at once
        assert not rr.isError()
        r = rr.registers
        ghi = r[12] / 10
        assert abs(ghi - sim.env.ghi) / sim.env.ghi < 0.05
        assert abs(_i16(r[21]) / 10 - sim.env.ambient_c) < 1.0   # ambient probe
        assert _i16(r[29]) / 10 > _i16(r[21]) / 10               # module hotter than air
        assert 5 <= r[33] <= 100                                 # RH %
    finally:
        c.close()


async def test_renke_pair_behind_one_gateway_port(plant):
    sim, svc = plant
    await svc.add_station(StationCreate(spec_key="renke_rs_ra_n01", transport=_rtu(15663, 1)))
    await svc.add_station(StationCreate(spec_key="renke_rs_ws_n01", transport=_rtu(15663, 2)))
    with pytest.raises(PlantError, match="no ofrece Modbus TCP"):
        await svc.add_station(StationCreate(spec_key="renke_rs_ra_n01",
                                            transport=TransportConfig(mode="tcp", tcp_port=15664)))
    sim.tick(1.0)
    c = await _client(15663)
    try:
        hr = (await c.read_holding_registers(0, count=1, device_id=1)).registers[0]
        ir = (await c.read_input_registers(0, count=1, device_id=1)).registers[0]
        assert hr == ir and hr > 500
        await c.write_register(0x52, 10, device_id=1)          # +10 W/m² deviation
        sim.tick(0.0)
        assert (await c.read_holding_registers(0, count=1, device_id=1)).registers[0] >= hr + 5
        th = (await c.read_holding_registers(0, count=2, device_id=2)).registers
        assert 5 <= th[0] / 10 <= 100
        assert abs(_i16(th[1]) / 10 - sim.env.ambient_c) < 1.0
    finally:
        c.close()


async def test_edit_station_keeps_id_and_moves_port(plant):
    sim, svc = plant
    st = await svc.add_station(StationCreate(spec_key="kipp_smp3", transport=_rtu(15665)))
    moved = await svc.update_station(st.id, StationCreate(spec_key="kipp_smp3", name="Piranómetro POA",
                                                          transport=_rtu(15666, 5)))
    assert moved.id == st.id and moved.transport.tcp_port == 15666 and moved.transport.unit_id == 5
    assert sim.modbus.status(st.id) == "listening"
    await svc.delete_station(st.id)
    assert not sim.stations


async def test_huawei_emi_through_smartlogger_tcp(plant):
    sim, svc = plant
    st = await svc.add_station(StationCreate(
        spec_key="huawei_emi", transport=TransportConfig(mode="tcp", unit_id=11, tcp_port=15667)))
    with pytest.raises(PlantError, match="no ofrece Modbus RTU"):
        await svc.add_station(StationCreate(spec_key="huawei_emi",
                                            transport=TransportConfig(mode="rtu", tcp_port=15668)))
    for _ in range(60):
        sim.tick(1.0)
    c = AsyncModbusTcpClient("127.0.0.1", port=15667)
    await c.connect()
    try:
        rr = await c.read_holding_registers(40031, count=16, device_id=11)  # whole EMI block
        assert not rr.isError()
        r = rr.registers
        assert 0 <= _i16(r[0]) / 10 < 15                              # wind m/s
        assert abs(_i16(r[3]) / 10 - sim.env.ambient_c) < 1.0          # ambient °C
        poa, ghi = _i16(r[4]) / 10, _i16(r[7]) / 10
        assert poa > 500 and abs(ghi - sim.env.ghi) / sim.env.ghi < 0.05
        assert _i16(r[2]) / 10 > _i16(r[3]) / 10                       # module hotter than air
        mj = (r[5] << 16 | r[6]) / 1000
        kwh = (r[12] << 16 | r[13]) / 1000
        assert kwh > 0 and abs(mj - kwh * 3.6) < 0.01
    finally:
        c.close()
    assert sim.stations[st.id].runtime.reading.daily_ghi_kwh_m2 > 0
