"""Communication resources: serial buses must exist and set the line; TCP binds per IP."""

from __future__ import annotations

import os
import pty

import pytest

from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BusCreate, MeterCreate, PlantError, PlantService
from gridbench.engine.plant_comm import SerialBusCreate
from gridbench.engine.scenario import Scenario
from gridbench.engine.simulation import Simulation


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(), persist=False, seed=1)
    await sim.start()
    svc = PlantService(sim)
    bus = svc.create_bus(BusCreate(name="BT", nominal_v=480, system=ElectricalSystem.TRI_TETRAFILAR))
    master, slave = pty.openpty()
    yield sim, svc, bus, os.ttyname(slave)
    await sim.stop()
    os.close(master)
    os.close(slave)


async def test_serial_bus_required_and_sets_line(plant):
    sim, svc, bus, tty = plant
    rtu = TransportConfig(mode="rtu", unit_id=3, serial_port=tty, baudrate=9600, parity="N")
    with pytest.raises(PlantError):                      # not defined yet
        await svc.add_meter(bus.id, MeterCreate(spec_key="eastron_sdm630", transport=rtu))
    with pytest.raises(PlantError):                      # not a serial device
        svc.add_serial_bus(SerialBusCreate(name="X", device="/dev/null_nope"))
    with pytest.raises(PlantError):                      # non-standard speed
        svc.add_serial_bus(SerialBusCreate(name="X", device=tty, baudrate=10000))
    svc.add_serial_bus(SerialBusCreate(name="RS-485 A", device=tty, baudrate=19200, parity="E"))
    m = await svc.add_meter(bus.id, MeterCreate(spec_key="eastron_sdm630", transport=rtu))
    assert (m.transport.baudrate, m.transport.parity) == (19200, "E")   # taken from the bus


async def test_tcp_bind_address_rules(plant):
    sim, svc, bus, _ = plant
    with pytest.raises(PlantError):                      # IP not on any interface
        await svc.add_meter(bus.id, MeterCreate(spec_key="schneider_pm5560", transport=TransportConfig(
            mode="tcp", host="203.0.113.77", tcp_port=15901)))
    a = await svc.add_meter(bus.id, MeterCreate(spec_key="schneider_pm5560", transport=TransportConfig(
        mode="tcp", host="127.0.0.1", tcp_port=15902)))
    with pytest.raises(PlantError):                      # 0.0.0.0 overlaps 127.0.0.1 on same port
        await svc.add_meter(bus.id, MeterCreate(spec_key="schneider_pm5560", transport=TransportConfig(
            mode="tcp", host="0.0.0.0", tcp_port=15902, unit_id=2)))
    assert sim.modbus.status(a.id) == "listening"
