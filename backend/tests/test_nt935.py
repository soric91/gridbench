"""Tecsystem NT935 AD on a transformer: map 1MN0102, thermal model, fans, alarms, writes."""

from __future__ import annotations

from datetime import datetime

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.grid import ElectricalSystem, SiteLoadConfig
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BusCreate, PlantError, PlantService
from gridbench.engine.plant_transformer import MonitorChannel, TransformerCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

PORT = 15741


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=3)
    sim.clock.set_time(datetime(2026, 3, 15, 19, 0))
    await sim.start()
    svc = PlantService(sim)
    mv = svc.create_bus(BusCreate(name="MT", nominal_v=13200, system=ElectricalSystem.TRI_TRIFILAR))
    lv = svc.create_bus(BusCreate(name="BT", nominal_v=460, system=ElectricalSystem.TRI_TETRAFILAR,
                                  load=SiteLoadConfig(peak_kw=2500)))
    svc.update_bus(mv.id, {"energized": True, "voltage_override_pct": 100})
    t = await svc.add_transformer(TransformerCreate(
        spec_key="siemens_co_ntc819_pad", kva=1000, hv_bus_id=mv.id, lv_bus_id=lv.id,
        monitor_transport=TransportConfig(mode="rtu", unit_id=1, tcp_port=PORT, baudrate=19200, parity="E"),
        monitor_mode="model"))
    yield sim, svc, t
    await sim.stop()


def _client():
    from pymodbus.framer import FramerType
    return AsyncModbusTcpClient("127.0.0.1", port=PORT, framer=FramerType.RTU)


async def test_only_rtu(plant):
    sim, svc, t = plant
    with pytest.raises(PlantError):
        await svc.update_transformer(t.id, TransformerCreate(
            spec_key="siemens_co_ntc819_pad", kva=1000, hv_bus_id=t.hv_bus_id, lv_bus_id=t.lv_bus_id,
            monitor_transport=TransportConfig(mode="tcp", unit_id=1, tcp_port=PORT + 1)))


async def test_heats_with_load_fans_and_alarm(plant):
    sim, svc, t = plant
    slot = sim.transformers[t.id]
    for _ in range(40):
        sim.tick(120.0)             # 80 simulated minutes, τ = 30 min
    mon = slot.monitor
    assert mon.temps[0] > 70        # ~0.95 pu evening load on 1000 kVA
    assert mon.fan1                 # FAN1 on above 70 °C
    svc.set_monitor_channel(t.id, MonitorChannel(channel=2, override_c=125))
    sim.tick(1.0)
    assert mon.alarm[1] and mon.trip[1]
    c = _client()
    await c.connect()
    try:
        rr = await c.read_holding_registers(25, count=4, device_id=1)    # CH1 temp/max/AL/TRP
        assert not rr.isError() and rr.registers[2:] == [90, 119]
        rr = await c.read_holding_registers(66, count=1, device_id=1)    # CH2 story|status
        assert rr.registers[0] & 0x60 == 0x60 and rr.registers[0] >> 8 & 0x60 == 0x60
        rr = await c.read_holding_registers(15, count=1, device_id=1)    # relays: FAN1, ALARM, TRIP, FAULT(FS)
        assert rr.registers[0] & 0b1101 == 0b1101
        rr = await c.read_input_registers(25, count=1, device_id=1)      # FC04 not supported
        assert rr.isError() and rr.exception_code == 1
        bad = await c.write_registers(27, [120, 110], device_id=1)       # AL ≥ TRP → refused
        assert bad.isError()
        rr = await c.read_holding_registers(7, count=1, device_id=1)
        assert rr.registers[0] == 1
        ok = await c.write_registers(27, [100, 130], device_id=1)
        assert not ok.isError()
        assert mon.settings.alarm_c == 100 and mon.reset_flag and mon.tmax[0] == 0
        await c.write_registers(9, [0x01], device_id=1)                  # clear RESET bit
        assert not mon.reset_flag
    finally:
        c.close()
    svc.set_monitor_channel(t.id, MonitorChannel(channel=3, fault="foc"))
    sim.tick(1.0)
    assert mon.any_fault and mon.channel_status(2) & 0x02


async def test_safe_mode_caps_below_alarm(plant):
    sim, svc, t = plant
    from gridbench.engine.plant_transformer import MonitorMode
    svc.set_monitor_mode(t.id, MonitorMode(mode="safe"))
    mon = sim.transformers[t.id].monitor
    mon.winding = [160.0] * 3                 # overloaded physics
    sim.tick(1.0)
    assert max(mon.temps[:3]) <= 80 and not mon.any_alarm
    svc.set_monitor_channel(t.id, MonitorChannel(channel=1, override_c=95))   # manual wins
    sim.tick(1.0)
    assert mon.temps[0] == 95 and mon.alarm[0]
    svc.set_monitor_mode(t.id, MonitorMode(mode="safe", clear_overrides=True))
    sim.tick(1.0)
    assert mon.temps[0] <= 80


async def test_traffic_log_per_device(plant):
    sim, svc, t = plant
    c = _client()
    await c.connect()
    try:
        await c.read_holding_registers(25, count=2, device_id=1)
        await c.read_input_registers(25, count=1, device_id=1)
    finally:
        c.close()
    log = sim.modbus.traffic
    rows = log.query({t.id}, 0, 50)
    assert [r["fc"] for r in rows][-2:] == [3, 4]
    assert rows[-2]["pdu"] == "03 00 19 00 02" and rows[-1]["exception"] == 1
    assert log.query({"otro"}, 0, 50) == []
    assert log.rates()[t.id]["total"] >= 2
