"""MV/LV transformer: LV bus fed from the 13.2 kV bus, taps, PV export seen on MV."""

from __future__ import annotations

from datetime import datetime

import pytest

from gridbench.domain.grid import ElectricalSystem, SiteLoadConfig
from gridbench.engine.plant import BusCreate, PlantError, PlantService
from gridbench.engine.plant_transformer import TransformerCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=9)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    svc = PlantService(sim)
    mv = svc.create_bus(BusCreate(name="MT", nominal_v=13200, system=ElectricalSystem.TRI_TRIFILAR))
    lv = svc.create_bus(BusCreate(name="BT", nominal_v=460, system=ElectricalSystem.TRI_TETRAFILAR,
                                  load=SiteLoadConfig(peak_kw=300)))
    svc.update_bus(mv.id, {"energized": True, "voltage_override_pct": 100})
    yield sim, svc, mv, lv
    await sim.stop()


async def test_datasheet_checks(plant):
    sim, svc, mv, lv = plant
    with pytest.raises(PlantError):     # 700 kVA is not a catalogue rating
        await svc.add_transformer(TransformerCreate(spec_key="siemens_co_ntc819_pad", kva=700,
                                              hv_bus_id=mv.id, lv_bus_id=lv.id))
    with pytest.raises(PlantError):     # tap +3 outside ±2
        await svc.add_transformer(TransformerCreate(spec_key="siemens_co_ntc819_pad", kva=630,
                                              hv_bus_id=mv.id, lv_bus_id=lv.id, tap=3))
    with pytest.raises(PlantError):     # same bus on both sides
        await svc.add_transformer(TransformerCreate(spec_key="eaton_envirotran_solar", kva=1000,
                                              hv_bus_id=mv.id, lv_bus_id=mv.id))


async def test_lv_bus_follows_mv_and_load_reaches_mv(plant):
    sim, svc, mv, lv = plant
    assert not sim.bus_live(lv.id)                       # LV bus has no utility of its own
    t = await svc.add_transformer(TransformerCreate(spec_key="siemens_co_ntc819_pad", kva=630,
                                              hv_bus_id=mv.id, lv_bus_id=lv.id))
    for _ in range(3):
        sim.tick(1.0)
    lv_slot, mv_slot, tr = sim.buses[lv.id], sim.buses[mv.id], sim.transformers[t.id]
    assert sim.bus_live(lv.id) and lv_slot.grid.energized
    assert tr.p_kw > 50                                  # LV load drawn through the trafo
    assert abs(mv_slot.trafo_kw - tr.p_kw) < 30          # …and seen as load on MV
    assert lv_slot.grid.v_pu < 1.0                       # impedance drop under load
    v0 = lv_slot.grid.v_pu
    await svc.update_transformer(t.id, TransformerCreate(spec_key="siemens_co_ntc819_pad", kva=630,
                                                   hv_bus_id=mv.id, lv_bus_id=lv.id, tap=-2))
    sim.tick(1.0)
    assert lv_slot.grid.v_pu > v0 + 0.03                 # −2 taps: +5 % on LV
    svc.update_bus(mv.id, {"energized": False})
    sim.tick(1.0)
    assert not sim.bus_live(lv.id)                       # MV dead → LV dead


async def test_add_below_mv_creates_lv_bus(plant):
    sim, svc, mv, lv = plant
    from gridbench.engine.plant_transformer import TransformerFromMv
    with pytest.raises(PlantError):          # 400 V is not on the pad datasheet
        await svc.add_transformer_below(mv.id, TransformerFromMv(spec_key="siemens_co_ntc819_pad",
                                                                 kva=630, lv_v=400))
    n = len(sim.buses)
    t = await svc.add_transformer_below(mv.id, TransformerFromMv(spec_key="eaton_envirotran_solar",
                                                                 kva=1000, lv_v=800,
                                                                 lv_system=ElectricalSystem.TRI_TRIFILAR))
    assert len(sim.buses) == n + 1 and sim.buses[t.lv_bus_id].cfg.nominal_v == 800
    with pytest.raises(PlantError):          # not below an LV bus
        await svc.add_transformer_below(lv.id, TransformerFromMv(spec_key="eaton_envirotran_solar",
                                                                 kva=1000, lv_v=800))
    assert len(sim.buses) == n + 1           # failed attempts leave no orphan bus
