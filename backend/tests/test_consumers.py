"""Consumers (house / factory): motors, capacitors, reactive windows, demand cap, quadrants,
nearest-source priority and cascade to the MV meter. No Modbus endpoint."""

from __future__ import annotations

from datetime import datetime

import pytest

from gridbench.domain.consumer import (ConsumerConfig, ConsumerRuntime, motor_pf, quadrant)
from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.errors import PlantError
from gridbench.engine.plant import BusCreate, InverterCreate, MeterCreate, PlantService
from gridbench.engine.plant_transformer import TransformerCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

NOON = datetime(2026, 3, 15, 12, 0, 0)


def _cfg(**kw) -> ConsumerConfig:
    base = dict(id="c1", name="Planta", bus_id="b", min_kw=0, max_kw=0, peak_kw=1000,
                variability_pct=0)
    return ConsumerConfig(**{**base, **kw})


def _steps(rt: ConsumerRuntime, seconds: int, now=NOON, v_pu: float = 1.0) -> None:
    for _ in range(seconds):
        rt.step(now, 1.0, True, v_pu)


def test_quadrants_follow_iec_metering_convention():
    assert quadrant(10, 5) == 1     # import, inductive
    assert quadrant(-10, 5) == 2
    assert quadrant(-10, -5) == 3
    assert quadrant(10, -5) == 4    # import, capacitive


def test_motor_power_factor_drops_at_light_load():
    assert motor_pf(1.0, 0.85) == pytest.approx(0.85)
    assert motor_pf(0.5, 0.85) == pytest.approx(0.73)
    assert motor_pf(0.0, 0.85) == pytest.approx(0.17)


def test_motor_dol_start_draws_inrush_then_settles_inductive():
    rt = ConsumerRuntime(_cfg(motors=[dict(count=1, kw=10, load_min_pct=100, load_max_pct=100,
                                           off_s=0, start="00:00", end="00:00")]))
    peak_s = 0.0
    for _ in range(40):
        rt.step(NOON, 1.0, True, 1.0)
        peak_s = max(peak_s, (rt.p_kw ** 2 + rt.q_kvar ** 2) ** 0.5)
    running_s = (rt.p_kw ** 2 + rt.q_kvar ** 2) ** 0.5
    assert peak_s > 4 * running_s            # DOL ≈ 6 × In at start
    assert rt.pf == pytest.approx(0.85, abs=0.01)
    assert quadrant(rt.p_kw, rt.q_kvar) == 1


def test_fixed_capacitor_bank_overcompensates_into_quadrant_iv():
    rt = ConsumerRuntime(_cfg(min_kw=5, max_kw=5, pf_general=0.98,
                              capacitors=dict(mode="fixed", kvar=20, steps=4)))
    _steps(rt, 30)
    assert rt.q_kvar < 0
    assert quadrant(rt.p_kw, rt.q_kvar) == 4
    q_nominal = rt.q_kvar
    _steps(rt, 1, v_pu=1.1)                  # Q of a capacitor ∝ V²
    assert rt.q_kvar < q_nominal


def test_auto_capacitor_bank_steps_toward_target_pf():
    rt = ConsumerRuntime(_cfg(min_kw=100, max_kw=100, pf_general=0.8,
                              capacitors=dict(mode="auto", kvar=80, steps=8, target_pf=0.97,
                                              step_delay_s=5)))
    _steps(rt, 200)
    assert 0.95 <= rt.pf <= 1.0
    assert 0 < rt.caps_on < 8


def test_capacitive_window_only_inside_its_hours():
    rt = ConsumerRuntime(_cfg(min_kw=10, max_kw=10, pf_general=1.0,
                              windows=[dict(kind="capacitive", start="20:00", end="06:00",
                                            kvar_min=5, kvar_max=5)]))
    _steps(rt, 5, now=datetime(2026, 3, 15, 23, 0))
    assert rt.q_kvar == pytest.approx(-5)
    _steps(rt, 5, now=NOON)
    assert rt.q_kvar == pytest.approx(0, abs=1e-6)


def test_demand_cap_sheds_general_load():
    rt = ConsumerRuntime(_cfg(min_kw=50, max_kw=50, peak_kw=30))
    _steps(rt, 60)
    assert rt.p_kw == pytest.approx(30, rel=0.01)
    assert rt.limited


def test_ranges_validated():
    with pytest.raises(ValueError):
        _cfg(min_kw=10, max_kw=5)


@pytest.fixture
async def sim():
    s = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=5)
    s.clock.set_time(NOON)
    await s.start()
    yield s
    await s.stop()


async def test_consumer_cascades_to_mv_meter_and_pv_feeds_nearest_load_first(sim):
    svc = PlantService(sim)
    mv = svc.create_bus(BusCreate(name="MT", nominal_v=13200, system=ElectricalSystem.TRI_TRIFILAR))
    meter = await svc.add_meter(mv.id, MeterCreate(
        spec_key="schneider_pm5560", ct_primary_a=50, ct_secondary_a=5,
        transport=TransportConfig(mode="tcp", tcp_port=25500, unit_id=1)))
    lv = svc.create_bus(BusCreate(name="BT", nominal_v=800, system=ElectricalSystem.TRI_TRIFILAR))
    await svc.add_transformer(TransformerCreate(spec_key="eaton_envirotran_solar", kva=500,
                                                hv_bus_id=mv.id, lv_bus_id=lv.id))
    svc.set_energized(mv.id, True)
    c = svc.add_consumer(dict(name="Fábrica", bus_id=lv.id, kind="constante", min_kw=100,
                              max_kw=100, peak_kw=500, pf_general=0.8, variability_pct=0))
    for _ in range(60):
        sim.tick(1.0)
    rd = sim.meters[meter.id].runtime.reading
    load = sim.consumers[c.id]
    assert load.p_kw == pytest.approx(100, rel=0.02)
    assert rd.p_total / 1000 == pytest.approx(100, rel=0.05)       # MV imports it all
    assert rd.q_total / 1000 == pytest.approx(75, rel=0.10)        # inductive, quadrant I
    assert sim.buses[lv.id].pv_share == 0.0
    # PV on the same LV bus serves the factory first; the MV meter sees only the remainder
    await svc.add_inverters(InverterCreate(
        spec_key="sungrow_sg350hx", bus_id=lv.id,
        transport=TransportConfig(mode="tcp", tcp_port=25501, unit_id=1)))
    sim.inverters[next(iter(sim.inverters))].runtime.cmd.limit_pct = 20   # ≈ 70 kW
    for _ in range(200):
        sim.tick(1.0)
    gen = sim.buses[lv.id].gen_kw
    assert 40 < gen < 100
    assert sim.buses[lv.id].pv_share == pytest.approx(gen / 100, rel=0.05)
    assert rd.p_total / 1000 == pytest.approx(100 - gen, rel=0.10)
    with pytest.raises(PlantError):
        svc.add_consumer(dict(name="x", bus_id=lv.id, min_kw=5, max_kw=1))


def test_every_preset_scales_and_validates():
    from gridbench.domain.consumer_presets import PRESETS, scaled_preset
    for key in PRESETS:
        cfg = ConsumerConfig(id="x", name="x", bus_id="b", **scaled_preset(key, 500))
        assert cfg.peak_kw > 0


def test_resistive_residence_has_no_reactive():
    from gridbench.domain.consumer_presets import scaled_preset
    rt = ConsumerRuntime(ConsumerConfig(id="r", name="r", bus_id="b",
                                        **scaled_preset("residencia_resistiva", 8)))
    _steps(rt, 120, now=datetime(2026, 3, 15, 19, 0))
    assert rt.p_kw > 2
    assert rt.q_kvar == pytest.approx(0, abs=1e-9)
    assert rt.pf == pytest.approx(1.0)


def test_preset_scaled_to_requested_power():
    from gridbench.domain.consumer_presets import scaled_preset
    cfg = scaled_preset("industria", 360)            # reference 180 kW → ×2
    assert cfg["max_kw"] == pytest.approx(360)
    assert cfg["motors"][0]["kw"] == pytest.approx(74)
    assert cfg["capacitors"]["kvar"] == pytest.approx(180)
