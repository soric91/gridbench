"""Adding several inverters at once: each gets its own unit id (consecutive), either on
consecutive TCP ports or all behind one TCP port (gateway / datalogger)."""

from __future__ import annotations

from datetime import datetime

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BusCreate, InverterCreate, PlantError, PlantService
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

SPEC = "huawei_sun2000_100ktl_ush0"


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=5)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    svc = PlantService(sim)
    bus = svc.create_bus(BusCreate(name="b", nominal_v=480, system=ElectricalSystem.TRI_TETRAFILAR))
    yield sim, svc, bus.id
    await sim.stop()


def _ids(created) -> list[tuple[int | None, int]]:
    return [(c.transport.tcp_port, c.transport.unit_id) for c in created]


async def test_batch_gets_consecutive_ports_and_unit_ids(plant):
    _, svc, bus_id = plant
    created = await svc.add_inverters(InverterCreate(
        spec_key=SPEC, bus_id=bus_id, count=3,
        transport=TransportConfig(mode="tcp", unit_id=3, tcp_port=15631)))
    assert _ids(created) == [(15631, 3), (15632, 4), (15633, 5)]


async def test_batch_behind_one_port_answers_each_unit_id(plant):
    _, svc, bus_id = plant
    created = await svc.add_inverters(InverterCreate(
        spec_key=SPEC, bus_id=bus_id, count=2, share_port=True,
        transport=TransportConfig(mode="tcp", unit_id=3, tcp_port=15641)))
    assert _ids(created) == [(15641, 3), (15641, 4)]
    client = AsyncModbusTcpClient("127.0.0.1", port=15641)
    await client.connect()
    try:
        for uid in (3, 4):  # Huawei model id string at 30000
            rr = await client.read_holding_registers(30000, count=4, device_id=uid)
            assert not rr.isError(), uid
    finally:
        client.close()
    # a third device can join the same port with a free unit id, not with a taken one
    with pytest.raises(PlantError, match="Unit id 4 ya existe en el puerto TCP 15641"):
        await svc.add_inverters(InverterCreate(
            spec_key=SPEC, bus_id=bus_id, transport=TransportConfig(mode="tcp", unit_id=4, tcp_port=15641)))
    extra = await svc.add_inverters(InverterCreate(
        spec_key=SPEC, bus_id=bus_id, transport=TransportConfig(mode="tcp", unit_id=7, tcp_port=15641)))
    assert _ids(extra) == [(15641, 7)]


async def test_edit_moves_inverter_onto_a_shared_port(plant):
    sim, svc, bus_id = plant
    a, b = await svc.add_inverters(InverterCreate(
        spec_key=SPEC, bus_id=bus_id, count=2,
        transport=TransportConfig(mode="tcp", unit_id=1, tcp_port=15651)))
    assert _ids([a, b]) == [(15651, 1), (15652, 2)]
    moved = await svc.update_inverter(b.id, {"transport": {"mode": "tcp", "unit_id": 2, "tcp_port": 15651}})
    assert (moved.transport.tcp_port, moved.transport.unit_id) == (15651, 2)
    assert sim.modbus.status(a.id) == "listening" and sim.modbus.status(b.id) == "listening"
