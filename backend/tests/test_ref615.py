"""ABB VD4 + REF615 on the 13.2 kV bus: official Modbus map 1MRS756581 C."""

from __future__ import annotations

import asyncio
from datetime import datetime

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.grid import ElectricalSystem, SiteLoadConfig
from gridbench.domain.breaker import BreakerRole
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BreakerCreate, BusCreate, PlantError, PlantService
from gridbench.engine.plant_transformer import TransformerCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

PORT = 15721


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=5)
    sim.clock.set_time(datetime(2026, 3, 15, 20, 0))
    await sim.start()
    svc = PlantService(sim)
    mv = svc.create_bus(BusCreate(name="MT", nominal_v=13200, system=ElectricalSystem.TRI_TRIFILAR))
    lv = svc.create_bus(BusCreate(name="BT", nominal_v=460, system=ElectricalSystem.TRI_TETRAFILAR,
                                  load=SiteLoadConfig(peak_kw=1500)))
    svc.update_bus(mv.id, {"energized": True, "voltage_override_pct": 100})
    await svc.add_transformer(TransformerCreate(spec_key="siemens_co_ntc819_pad", kva=2000,
                                          hv_bus_id=mv.id, lv_bus_id=lv.id))
    yield sim, svc, mv, lv
    await sim.stop()


async def _vd4(svc, mv, closed=True):
    b = await svc.add_breaker(mv.id, BreakerCreate(
        spec_key="abb_vd4_ref615", role=BreakerRole.INCOMING, rated_a=630,
        transport=TransportConfig(mode="tcp", unit_id=1, tcp_port=PORT)))
    return b


async def test_mv_only(plant):
    sim, svc, mv, lv = plant
    with pytest.raises(PlantError):
        await svc.add_breaker(lv.id, BreakerCreate(spec_key="abb_vd4_ref615", role=BreakerRole.INCOMING,
                                                   rated_a=630))
    with pytest.raises(PlantError):
        await svc.add_breaker(mv.id, BreakerCreate(spec_key="schneider_nsx_mt", role=BreakerRole.INCOMING,
                                                   rated_a=630))


async def test_ref615_map_commands_and_overcurrent(plant):
    sim, svc, mv, lv = plant
    b = await _vd4(svc, mv)
    rt = sim.breakers[b.id].runtime
    rt.close_s = rt.open_s = 0.0
    c = AsyncModbusTcpClient("127.0.0.1", port=PORT)
    await c.connect()
    try:
        # direct close: coil PLC 2053 → address 2052
        assert not (await c.write_coil(2052, True, device_id=1)).isError()
        sim.tick(1.0)
        sim.tick(1.0)   # LV load reaches the MV bus one tick later
        di = await c.read_discrete_inputs(2719, count=1, device_id=1)          # 2720 remote
        assert di.bits[0]
        di = await c.read_discrete_inputs(2833, count=1, device_id=1)          # 2834 CB closed
        assert di.bits[0]
        hr = await c.read_holding_registers(154, count=1, device_id=1)         # 155 U_AB ×Un ×1000
        assert 950 < hr.registers[0] < 1050
        ir = await c.read_input_registers(137, count=1, device_id=1)           # 138 I_A ×In ×1000
        assert ir.registers[0] > 0
        reg = await c.read_holding_registers(176, count=1, device_id=1)        # 177.02 CB closed
        assert reg.registers[0] & (1 << 2)
        # overcurrent: 51P-1 pickup 1,2 × In for 2 s → trip, PHLPTOC1 operate, close blocked
        rt.pickup_a = 1.0
        rt.trip_delay_s = 0.0
        sim.tick(1.0)
        sim.tick(1.0)
        assert rt.reading.tripped and rt.trip_cause == "overcurrent"
        sim.breakers[b.id].endpoint.refresh(sim.clock.now)
        di = await c.read_discrete_inputs(2887, count=1, device_id=1)          # 2888 PHLPTOC1 op
        assert di.bits[0]
        rr = await c.write_coil(2052, True, device_id=1)                       # close while tripped
        assert rr.isError()
        assert not (await c.write_coil(2059, True, device_id=1)).isError()     # 2060 reset
        rt.pickup_a = None
        # select-before-operate close: 2049 then 2051
        await c.write_coil(2048, True, device_id=1)
        await asyncio.sleep(0)
        rt._spring_ready_at = 0
        assert not (await c.write_coil(2050, True, device_id=1)).isError()
        sim.tick(1.0)
        assert rt.reading.closed
    finally:
        c.close()


async def test_topology_by_voltage_level(plant):
    sim, svc, mv, lv = plant
    from gridbench.engine.plant import InverterCreate
    with pytest.raises(PlantError):            # no inverters on 13.2 kV
        await svc.add_inverters(InverterCreate(spec_key="sma_sc4600up", bus_id=mv.id))
    with pytest.raises(PlantError):            # no PV totalizer on MV
        await svc.add_breaker(mv.id, BreakerCreate(spec_key="abb_vd4_ref615", role=BreakerRole.PV_TOTALIZER,
                                                   rated_a=630))
    with pytest.raises(PlantError):            # no transformer feeder on LV
        await svc.add_breaker(lv.id, BreakerCreate(spec_key="schneider_nsx_mt", role=BreakerRole.TRAFO_FEEDER,
                                                   rated_a=630))
    tf = await svc.add_breaker(mv.id, BreakerCreate(
        spec_key="abb_vd4_ref615", role=BreakerRole.TRAFO_FEEDER, rated_a=630,
        transport=TransportConfig(mode="tcp", unit_id=1, tcp_port=PORT + 5)))
    rt = sim.breakers[tf.id].runtime
    rt.close_s = rt.open_s = 0.0
    rt.command(False, 1e9)
    sim.tick(1.0)
    assert not sim.bus_live(lv.id)             # feeder open → LV side dead
    rt._spring_ready_at = 0
    rt.command(True, 2e9)
    sim.tick(1.0)
    sim.tick(1.0)
    assert sim.bus_live(lv.id) and rt.reading.current_a > 0
