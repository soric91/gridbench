"""Switchgear by datasheet: one control method per reference, motor timing, BSCM Modbus map."""

from __future__ import annotations

import time
from datetime import datetime

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.breaker import BreakerConfig, BreakerIoLink, BreakerRole
from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BreakerCreate, BusCreate, PlantError, PlantService
from gridbench.engine.plant_remote_io import RemoteIoCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=5)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    svc = PlantService(sim)
    bus = svc.create_bus(BusCreate(name="b", nominal_v=480, system=ElectricalSystem.TRI_TETRAFILAR))
    yield sim, svc, bus
    await sim.stop()


async def test_one_control_method_per_reference(plant):
    sim, svc, bus = plant
    rio = await svc.add_remote_io(RemoteIoCreate(transport=TransportConfig(tcp_port=15681)))
    # communicating NSX (BSCM) refuses wired orders
    with pytest.raises(PlantError):
        await svc.add_breaker(bus.id, BreakerCreate(
            role=BreakerRole.PV_TOTALIZER, spec_key="schneider_nsx_mtc_bscm",
            io=BreakerIoLink(rio_id=rio.id, close_do="2:0")))
    # contactor: maintained coil only, no trip contact
    with pytest.raises(PlantError):
        await svc.add_breaker(bus.id, BreakerCreate(
            role=BreakerRole.PV_TOTALIZER, spec_key="schneider_tesys_lc1d",
            io=BreakerIoLink(rio_id=rio.id, close_do="2:0", open_do="2:1")))
    # hard-wired reference ignores a transport: no Modbus port of its own
    brk = await svc.add_breaker(bus.id, BreakerCreate(
        role=BreakerRole.PV_TOTALIZER, spec_key="schneider_nsx_mt",
        transport=TransportConfig(tcp_port=15682)))
    assert brk.transport is None and sim.breakers[brk.id].endpoint is None


def test_old_generic_wired_breaker_migrates_to_hardwired():
    cfg = BreakerConfig(id="x", name="x", bus_id="b", role=BreakerRole.INCOMING,
                        transport=TransportConfig(tcp_port=5023),
                        io=BreakerIoLink(rio_id="r", close_do="2:0"))
    assert cfg.spec_key == "schneider_nsx_mt" and cfg.transport is None


async def test_nsx_mt_motor_timing(plant):
    sim, svc, bus = plant
    brk = await svc.add_breaker(bus.id, BreakerCreate(role=BreakerRole.PV_TOTALIZER,
                                                      spec_key="schneider_nsx_mt"))
    rt = sim.breakers[brk.id].runtime
    t0 = time.monotonic()
    rt.command(False, t0)
    rt.step(t0 + 0.1, 0, False)
    assert rt.reading.closed and rt.pending is not None       # opening takes < 600 ms
    rt.step(t0 + 0.7, 0, False)
    assert not rt.reading.closed
    rt.command(True, t0 + 1.0)
    rt.step(t0 + 1.1, 0, False)
    assert rt.reading.closed                                    # closing < 80 ms
    rt.command(False, t0 + 2.0)
    rt.step(t0 + 2.7, 0, False)
    with pytest.raises(Exception):                              # 4 ops/min: 15 s cycle
        rt.command(True, t0 + 3.0)


async def test_nsx_bscm_modbus_commands(plant):
    sim, svc, bus = plant
    brk = await svc.add_breaker(bus.id, BreakerCreate(
        role=BreakerRole.PV_TOTALIZER, spec_key="schneider_nsx_mtc_bscm",
        transport=TransportConfig(mode="tcp", unit_id=17, tcp_port=15683)))
    slot = sim.breakers[brk.id]
    c = AsyncModbusTcpClient("127.0.0.1", port=15683)
    await c.connect()
    try:
        st = await c.read_holding_registers(32000, count=1, device_id=17)   # register 32001
        assert st.registers[0] & 1                                          # OF: closed
        buf = [904] + [0] * 19
        assert not (await c.write_registers(7999, buf, device_id=17)).isError()  # 8000: open
        sim.tick(0.01)
        busy = await c.read_holding_registers(8020, count=1, device_id=17)  # register 8021
        assert busy.registers[0] == 3                                       # motor running
        slot.runtime.step(time.monotonic() + 1.0, 0, False)
        sim.tick(0.01)
        st = await c.read_holding_registers(32000, count=1, device_id=17)
        assert st.registers[0] & 1 == 0
        await c.write_registers(7999, buf, device_id=17)                    # open again
        sim.tick(0.01)
        err = await c.read_holding_registers(8020, count=1, device_id=17)
        assert err.registers[0] == 153                                      # already open
    finally:
        c.close()
