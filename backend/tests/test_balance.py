"""Energy balance strip: boundary flow, self-consumption and the day's ledger."""

from __future__ import annotations

from datetime import datetime

import pytest

from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BusCreate, InverterCreate, PlantService
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation
from gridbench.engine.snapshot import snapshot

from conftest import next_port


@pytest.fixture
async def sim():
    s = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=4)
    s.clock.set_time(datetime(2026, 3, 15, 12, 0, 0))
    await s.start()
    yield s
    await s.stop()


async def test_balance_self_consumption_and_ledger(sim):
    svc = PlantService(sim)
    bus = svc.create_bus(BusCreate(name="BT", nominal_v=800, system=ElectricalSystem.TRI_TRIFILAR))
    await svc.add_inverters(InverterCreate(
        spec_key="huawei_sun2000_330ktl_h1", bus_id=bus.id,
        transport=TransportConfig(mode="tcp", tcp_port=next_port(), unit_id=1)))
    svc.add_consumer(dict(name="Planta", bus_id=bus.id, kind="constante", min_kw=100, max_kw=100,
                          peak_kw=200, pf_general=1.0, variability_pct=0))
    svc.set_energized(bus.id, True)
    for _ in range(400):
        sim.tick(1.0)
    b = snapshot(sim)["balance"]
    assert b["gen_kw"] > 150 and b["load_kw"] == pytest.approx(100, rel=0.03)
    assert b["grid_kw"] == pytest.approx(b["load_kw"] - b["gen_kw"], rel=0.05)    # exports
    assert b["self_kw"] == pytest.approx(b["load_kw"], rel=0.01)                  # all from PV
    assert b["self_pct_load"] == pytest.approx(100, abs=1)
    assert 0 < b["self_pct_gen"] < 100
    day = b["day"]
    assert 0 < day["import_kwh"] < day["export_kwh"]      # imported only while starting up
    assert day["load_kwh"] == pytest.approx(100 * 400 / 3600, rel=0.1)
    assert len(sim.balance.trend) >= 6                                            # 1 / sim minute
    sim.clock.set_time(datetime(2026, 3, 16, 0, 0, 30))                           # new day
    sim.tick(1.0)
    assert sim.balance.ledger.load_kwh < 1
