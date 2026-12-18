"""Utility-scale central inverters (MW) behind an MV/LV transformer, Modbus readable."""

from __future__ import annotations

from datetime import datetime

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BusCreate, InverterCreate, PlantService
from gridbench.engine.plant_transformer import TransformerCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=4)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    svc = PlantService(sim)
    yield sim, svc
    await sim.stop()


async def _mv_lv(svc: PlantService, lv_v: float, kva: float) -> str:
    mv = svc.create_bus(BusCreate(name="MT 13,2 kV", nominal_v=13200, system=ElectricalSystem.TRI_TRIFILAR))
    lv = svc.create_bus(BusCreate(name=f"BT {lv_v:g} V", nominal_v=lv_v, system=ElectricalSystem.TRI_TRIFILAR))
    svc.update_bus(mv.id, {"energized": True})
    await svc.add_transformer(TransformerCreate(spec_key="eaton_envirotran_solar", kva=kva,
                                          hv_bus_id=mv.id, lv_bus_id=lv.id))
    return lv.id


@pytest.mark.parametrize("spec_key, lv_v, kva, port", [
    ("sma_sc4600up", 690, 5000, 15701),
    ("sungrow_sg4400ud", 630, 5000, 15702),
    ("sungrow_sg3125hv_32", 660, 3750, 15703),
])
async def test_central_inverter_exports_mw_through_trafo(plant, spec_key, lv_v, kva, port):
    sim, svc = plant
    lv_id = await _mv_lv(svc, lv_v, kva)
    [inv] = await svc.add_inverters(InverterCreate(
        spec_key=spec_key, bus_id=lv_id, transport=TransportConfig(mode="tcp", unit_id=1, tcp_port=port)))
    slot = sim.inverters[inv.id]
    for _ in range(200):
        sim.tick(1.0)
    p_kw = slot.runtime.reading.ac_power_w / 1000
    assert p_kw > 1500, p_kw                                     # MW class at noon, clear sky
    tr = next(iter(sim.transformers.values()))
    assert tr.p_kw < -1000                                       # export flows LV → MV
    client = AsyncModbusTcpClient("127.0.0.1", port=port)
    await client.connect()
    try:
        if slot.spec.profile == "sungrow":
            rr = await client.read_input_registers(5030, count=2, device_id=1)
            assert not rr.isError()
            w = (rr.registers[1] << 16) | rr.registers[0]  # Sungrow: low word first
            assert abs(w / 1000 - p_kw) < p_kw * 0.05 + 50
        else:
            rr = await client.read_holding_registers(40000, count=2, device_id=1)
            assert not rr.isError() and rr.registers == [0x5375, 0x6E53]  # "SunS"
    finally:
        client.close()
