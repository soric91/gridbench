"""Several devices sharing one RS-485 line (one serial port, distinct unit ids),
including devices added after the bus is already serving."""

from __future__ import annotations

import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pytest
from pymodbus import FramerType
from pymodbus.client import AsyncModbusSerialClient

from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant_comm import SerialBusCreate
from gridbench.engine.plant import BusCreate, InverterCreate, MeterCreate, PlantError, PlantService
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

pytestmark = pytest.mark.skipif(shutil.which("socat") is None, reason="socat no instalado")


@pytest.fixture
def pty_pair(tmp_path: Path):
    a, b = tmp_path / "ttyA", tmp_path / "ttyB"
    proc = subprocess.Popen(["socat", f"pty,raw,echo=0,link={a}", f"pty,raw,echo=0,link={b}"],
                            stderr=subprocess.DEVNULL)
    for _ in range(50):
        if a.exists() and b.exists():
            break
        time.sleep(0.05)
    yield str(a), str(b)
    proc.terminate()


def _rtu(port: str, uid: int) -> TransportConfig:
    return TransportConfig(mode="rtu", serial_port=port, unit_id=uid, baudrate=9600, parity="N")


async def test_shared_serial_line_and_late_additions(pty_pair):
    sim_port, master_port = pty_pair
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=3)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    svc = PlantService(sim)
    svc.add_serial_bus(SerialBusCreate(name='RS-485', device=str(pty_pair[0]), baudrate=9600, parity='N'))
    try:
        bus = svc.create_bus(BusCreate(name="b", nominal_v=480,
                                       system=ElectricalSystem.TRI_TETRAFILAR))
        await svc.add_meter(bus.id, MeterCreate(spec_key="emsitech_p2000d_160",
                                                transport=_rtu(sim_port, 15)))
        await svc.add_inverters(InverterCreate(spec_key="huawei_sun2000_100ktl_ush0",
                                               bus_id=bus.id, count=2,
                                               transport=_rtu(sim_port, 1)))
        # added later on the same line: bulk add skips ids already taken
        late = await svc.add_inverters(InverterCreate(spec_key="huawei_sun2000_100ktl_ush0",
                                                      bus_id=bus.id, count=2,
                                                      transport=_rtu(sim_port, 3)))
        assert [i.transport.unit_id for i in late] == [3, 4]
        with pytest.raises(PlantError, match="libre: 5"):
            await svc.add_inverters(InverterCreate(spec_key="huawei_sun2000_100ktl_ush0",
                                                   bus_id=bus.id, transport=_rtu(sim_port, 2)))
        # the line settings come from the serial bus, whatever the device asked for
        m = await svc.add_meter(bus.id, MeterCreate(
            spec_key="schneider_pm5560",
            transport=TransportConfig(mode="rtu", serial_port=sim_port, unit_id=20,
                                      baudrate=19200, parity="E")))
        assert (m.transport.baudrate, m.transport.parity) == (9600, "N")
        assert list(sim.modbus._handles) == [f"serial:{sim_port}"]  # one server per line

        client = AsyncModbusSerialClient(master_port, framer=FramerType.RTU, baudrate=9600,
                                         parity="N", timeout=1, retries=0)
        assert await client.connect()
        for uid in (1, 2, 3, 4):
            rr = await client.read_holding_registers(32089, count=1, device_id=uid)
            assert not rr.isError(), uid
        clock = await client.read_holding_registers(0x1040, count=6, device_id=15)
        assert clock.registers[0] == 2026
        client.close()
    finally:
        await sim.stop()


async def test_edit_unit_id_keeps_identity_and_energy(pty_pair):
    sim_port, _ = pty_pair
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=5)
    await sim.start()
    svc = PlantService(sim)
    svc.add_serial_bus(SerialBusCreate(name='RS-485', device=str(pty_pair[0]), baudrate=9600, parity='N'))
    try:
        bus = svc.create_bus(BusCreate(name="b", nominal_v=480,
                                       system=ElectricalSystem.TRI_TETRAFILAR))
        meter = await svc.add_meter(bus.id, MeterCreate(spec_key="emsitech_p2000d_160",
                                                        transport=_rtu(sim_port, 15)))
        inv = (await svc.add_inverters(InverterCreate(spec_key="huawei_sun2000_100ktl_ush0",
                                                      bus_id=bus.id,
                                                      transport=_rtu(sim_port, 1))))[0]
        kwh = sim.meters[meter.id].runtime.reading.import_kwh
        total = sim.inverters[inv.id].runtime.reading.total_kwh
        # same unit id again must not collide with itself
        await svc.update_inverter(inv.id, {"transport": _rtu(sim_port, 1).model_dump()})
        new_inv = await svc.update_inverter(inv.id, {"transport": _rtu(sim_port, 10).model_dump()})
        assert new_inv.id == inv.id and new_inv.transport.unit_id == 10
        assert sim.inverters[inv.id].runtime.reading.total_kwh == pytest.approx(total)
        with pytest.raises(PlantError, match="ya existe"):
            await svc.update_inverter(inv.id, {"transport": _rtu(sim_port, 15).model_dump()})
        assert sim.inverters[inv.id].cfg.transport.unit_id == 10  # failed edit rolled back
        new_m = await svc.update_meter(meter.id, MeterCreate(spec_key="emsitech_p2000d_160",
                                                             transport=_rtu(sim_port, 20)))
        assert new_m.id == meter.id and new_m.transport.unit_id == 20
        assert sim.meters[meter.id].runtime.reading.import_kwh == pytest.approx(kwh)
    finally:
        await sim.stop()
