"""Decowell EX-1130 remote I/O: slot-ordered process image, outputs, fail-safe."""

from __future__ import annotations

import time
from datetime import datetime

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.remote_io import build_layout
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import PlantError, PlantService
from gridbench.engine.plant_remote_io import RemoteIoCreate, RemoteIoInput
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=3)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    yield sim, PlantService(sim)
    await sim.stop()


def test_layout_follows_physical_order():
    # article example: digital first → AI at 1-4, AO at 2049-2052
    a = build_layout(["EX-200H", "EX-300H", "EX-4014", "EX-5014"])
    assert [(s.spec.key, s.word) for s in a] == [("EX-200H", 0), ("EX-300H", 2048),
                                                ("EX-4014", 1), ("EX-5014", 2049)]
    # analog first → AI 0-3, AO 2048-2051, DI 4, DO 2052
    b = build_layout(["EX-4014", "EX-5014", "EX-200H", "EX-300H"])
    assert [s.word for s in b] == [0, 2048, 4, 2052]
    assert b[2].bit == 0 and b[3].bit == 32768


async def test_ex1130_inputs_outputs_and_fail_safe(plant):
    sim, svc = plant
    tr = TransportConfig(mode="tcp", unit_id=1, tcp_port=15671)
    rio = await svc.add_remote_io(RemoteIoCreate(timeout_s=1, transport=tr))
    svc.set_remote_io_input(rio.id, RemoteIoInput(slot=1, channel=2, value=1))
    svc.set_remote_io_input(rio.id, RemoteIoInput(slot=3, channel=0, value=12.0))  # mA
    with pytest.raises(PlantError):
        svc.set_remote_io_input(rio.id, RemoteIoInput(slot=2, channel=0, value=1))  # DO slot
    c = AsyncModbusTcpClient("127.0.0.1", port=15671)
    await c.connect()
    try:
        ir = await c.read_input_registers(0, count=5, device_id=1)
        assert ir.registers[0] == 0b100                       # DI ch3
        assert abs(ir.registers[1] - 16384) <= 1              # 12 mA mid-scale of 4-20
        di = await c.read_discrete_inputs(0, count=16, device_id=1)
        assert di.bits[2] and not di.bits[0]
        assert not (await c.write_coil(32768 + 4, True, device_id=1)).isError()
        assert not (await c.write_register(2049, 32767, device_id=1)).isError()  # AO ch1 20 mA
        slot = sim.remote_io[rio.id]
        assert slot.runtime.outputs[2][4] == 1 and slot.runtime.outputs[4][0] == 32767
        sim.tick(0.1)
        hr = await c.read_holding_registers(2048, count=5, device_id=1)
        assert hr.registers[0] == 1 << 4
        diag = await c.read_holding_registers(4401, count=1, device_id=1)
        assert diag.registers[0] == 1
        n = await c.read_holding_registers(10238, count=1, device_id=1)
        assert n.registers[0] == 4
        bad = await c.write_register(4405, 7, device_id=1)
        assert bad.isError()
    finally:
        c.close()
    # no requests for longer than 4401 → outputs cleared (4405 default 0x0000)
    slot.runtime.last_request = time.monotonic() - 2
    sim.tick(0.1)
    assert slot.runtime.tripped == "timeout"
    assert slot.runtime.outputs[2] == [0] * 16 and slot.runtime.outputs[4][0] == 0


async def test_hold_last_value_and_watchdog(plant):
    sim, svc = plant
    tr = TransportConfig(mode="tcp", unit_id=2, tcp_port=15672)
    rio = await svc.add_remote_io(RemoteIoCreate(modules=["EX-300H"], watchdog_10ms=50,
                                                 fail_action=2, transport=tr))
    rt = sim.remote_io[rio.id].runtime
    rt.write_do_bit(0, True)
    rt.last_request = time.monotonic() - 1        # > 0.5 s watchdog
    sim.tick(0.1)
    assert rt.tripped == "watchdog" and rt.outputs[1][0] == 1    # held
    upd = await svc.update_remote_io(rio.id, RemoteIoCreate(modules=["EX-300H", "EX-200H"],
                                                            transport=tr))
    assert sim.remote_io[upd.id].runtime.layout[1].word == 0


async def test_totalizer_wired_to_ex1130(plant, monkeypatch):
    """NSX + MT style: DO → A2 close (NC → A4 open), OF/SD contacts → DI."""
    from gridbench.domain import breaker as breaker_mod
    from gridbench.domain.breaker import BreakerIoLink, BreakerRole
    from gridbench.domain.grid import ElectricalSystem
    from gridbench.engine.plant import BreakerCreate, BusCreate
    monkeypatch.setattr(breaker_mod, "SPRING_RECHARGE_S", 0.0)
    sim, svc = plant
    rio = await svc.add_remote_io(RemoteIoCreate(transport=TransportConfig(tcp_port=15673)))
    bus = svc.create_bus(BusCreate(name="b", nominal_v=480, system=ElectricalSystem.TRI_TETRAFILAR))
    link = BreakerIoLink(rio_id=rio.id, close_do="2:0", closed_di="1:0", tripped_di="1:1")
    with pytest.raises(PlantError):  # order on a DI channel
        await svc.add_breaker(bus.id, BreakerCreate(role=BreakerRole.PV_TOTALIZER, io=BreakerIoLink(
            rio_id=rio.id, close_do="1:0"), transport=TransportConfig(tcp_port=15674)))
    brk = await svc.add_breaker(bus.id, BreakerCreate(role=BreakerRole.PV_TOTALIZER, io=link,
                                                      transport=TransportConfig(tcp_port=15675)))
    b, r = sim.breakers[brk.id], sim.remote_io[rio.id].runtime
    assert b.endpoint is None and brk.transport is None     # NSX + MT: cableado, sin Modbus
    b.runtime.close_s = b.runtime.open_s = b.runtime.min_cycle_s = 0.0  # timing: test aparte
    sim.tick(0.1)
    assert b.runtime.reading.closed and r.di_bits()[0]          # untouched DO: no command
    with pytest.raises(PlantError):                              # wired DI cannot be forced
        svc.set_remote_io_input(rio.id, RemoteIoInput(slot=1, channel=0, value=0))
    r.write_do_bit(0, True)
    sim.tick(0.1)
    r.write_do_bit(0, False)                                     # NC → A4: open
    sim.tick(0.1)
    assert not b.runtime.reading.closed and not r.di_bits()[0]
    b.runtime.trip()
    r.write_do_bit(0, True)                                      # close refused while tripped
    sim.tick(0.1)
    assert not b.runtime.reading.closed and r.di_bits()[1]
    b.runtime.reset()
    sim.tick(0.1)                                                # maintained order retried
    assert b.runtime.reading.closed and r.di_bits()[0] and not r.di_bits()[1]
