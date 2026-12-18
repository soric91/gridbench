"""Motorized breakers before (incoming) and after (PV totalizer) the busbar, via Modbus TCP."""

from __future__ import annotations

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain import breaker as breaker_mod
from gridbench.domain.breaker import BreakerRole
from gridbench.domain.grid import ElectricalSystem
from gridbench.engine.plant import (BreakerCommand, BreakerCreate, BusCreate, InverterCreate,
                                   PlantError, PlantService)
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation
from datetime import datetime

from gridbench.domain.transport import TransportConfig


def _tcp(port: int) -> TransportConfig:
    return TransportConfig(mode="tcp", unit_id=1, tcp_port=port)


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=3)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    yield sim, PlantService(sim)
    await sim.stop()


def _run(sim: Simulation, seconds: float) -> None:
    for _ in range(int(seconds)):
        sim.tick(1.0)


async def test_totalizer_and_incoming_breakers_over_tcp(plant, monkeypatch):
    monkeypatch.setattr(breaker_mod, "SPRING_RECHARGE_S", 0.0)
    sim, svc = plant
    bus = svc.create_bus(BusCreate(name="b", nominal_v=480, system=ElectricalSystem.TRI_TETRAFILAR))
    svc.set_energized(bus.id, True)
    bus_slot = sim.buses[bus.id]
    bus_slot.cfg.load.peak_kw = 50
    inv = (await svc.add_inverters(InverterCreate(spec_key="huawei_sun2000_100ktl_ush0",
                                                  bus_id=bus.id)))[0]
    inc = await svc.add_breaker(bus.id, BreakerCreate(spec_key="gridbench_generic", role=BreakerRole.INCOMING, rated_a=400,
                                                         transport=_tcp(15611)))
    tot = await svc.add_breaker(bus.id, BreakerCreate(spec_key="gridbench_generic", role=BreakerRole.PV_TOTALIZER, rated_a=200,
                                                         transport=_tcp(15612)))
    with pytest.raises(PlantError, match="ya tiene"):
        await svc.add_breaker(bus.id, BreakerCreate(spec_key="gridbench_generic", role=BreakerRole.PV_TOTALIZER))
    _run(sim, 400)
    assert sim.inverters[inv.id].runtime.reading.ac_power_w > 1000
    assert sim.breakers[tot.id].runtime.reading.current_a > 1

    client = AsyncModbusTcpClient("127.0.0.1", port=tot.transport.tcp_port)
    await client.connect()
    try:
        di = await client.read_discrete_inputs(0, count=6, device_id=1)
        assert di.bits[:6] == [True, False, False, True, True, True]
        # open the PV totalizer with a coil (FC05): inverters lose grid, load stays fed
        assert not (await client.write_coil(0, False, device_id=1)).isError()
        _run(sim, 3)
        assert sim.inverters[inv.id].runtime.reading.ac_power_w == 0
        assert sim.bus_live(bus.id)
        assert bus_slot.load_kw > 0
        ir = await client.read_input_registers(0, count=4, device_id=1)
        assert ir.registers[0] == 0                      # open
        assert ir.registers[1] < 100 < 2300 < ir.registers[2]  # 52a ~0 V, 52b ~24 V
        coils = await client.read_coils(0, count=3, device_id=1)
        assert coils.bits[:3] == [False, False, False]
        # trip, close refused while tripped (exception 03), reset, close again
        assert not (await client.write_coil(2, True, device_id=1)).isError()
        _run(sim, 1)
        assert (await client.read_input_registers(0, count=1, device_id=1)).registers[0] == 2
        assert (await client.write_coil(0, True, device_id=1)).isError()
        assert not (await client.write_coil(1, True, device_id=1)).isError()
        assert not (await client.write_register(0, 1, device_id=1)).isError()  # HR alternative
        _run(sim, 1)
        assert sim.breakers[tot.id].runtime.reading.closed
        assert sim.breakers[tot.id].runtime.reading.operations == 2  # open + close (trip while open: no move)
    finally:
        client.close()

    # incoming breaker opened from the dashboard: whole busbar dead
    svc.command_breaker(inc.id, BreakerCommand(action="open"))
    _run(sim, 2)
    assert not sim.bus_live(bus.id)
    assert bus_slot.load_kw == 0
    assert not sim.breakers[tot.id].runtime.reading.downstream_live
    assert sim.inverters[inv.id].runtime.reading.ac_power_w == 0


async def test_spring_recharge_blocks_fast_reclose(plant):
    sim, svc = plant
    bus = svc.create_bus(BusCreate(name="b", nominal_v=480, system=ElectricalSystem.TRI_TETRAFILAR))
    brk = await svc.add_breaker(bus.id, BreakerCreate(spec_key="gridbench_generic", role=BreakerRole.INCOMING))
    svc.command_breaker(brk.id, BreakerCommand(action="open"))
    svc.command_breaker(brk.id, BreakerCommand(action="close"))
    svc.command_breaker(brk.id, BreakerCommand(action="open"))
    with pytest.raises(PlantError, match="resorte"):
        svc.command_breaker(brk.id, BreakerCommand(action="close"))
    # editing Modbus settings keeps position and counter
    new = await svc.update_breaker(brk.id, BreakerCreate(spec_key="gridbench_generic", role=BreakerRole.INCOMING, rated_a=630))
    assert new.id == brk.id and not new.closed and new.operations == 3
