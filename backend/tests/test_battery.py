"""BESS domain + plant behavior: SOC, limits, ramp, auto mode, bus balance, isolation."""

from __future__ import annotations

import math

import pytest

from gridbench.domain.battery import BessFault, BessMode, BessState, auto_target_kw, BusFlow
from gridbench.domain.battery import BatteryConfig, in_window
from gridbench.domain.breaker import BreakerRole
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BreakerCommand, BreakerCreate, InverterCreate, MeterCreate, PlantError
from gridbench.engine.plant_bess import BatteryCommand
from gridbench.engine.snapshot import snapshot

from conftest import next_port

ETA = math.sqrt(0.90)


def _tcp() -> TransportConfig:
    return TransportConfig(mode="tcp", unit_id=1, tcp_port=next_port())


def _fast_clock(env, speed: float = 60.0) -> None:
    env.sim.clock.set_speed(speed)       # tick(1.0) = 60 simulated seconds


async def test_soc_integration_and_round_trip_efficiency(bess_env):
    env = bess_env
    slot = await env.add(power_kw=500, energy_kwh=1000, soc=50, soh=100)
    rd, rt = slot.runtime.reading, slot.runtime
    _fast_clock(env)
    charged0, discharged0 = rd.charged_kwh, rd.discharged_kwh
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-200))
    env.run(60)                                   # 1 simulated hour at 200 kW
    assert rd.state == BessState.CHARGING
    assert rd.charged_kwh - charged0 == pytest.approx(200, abs=1.0)
    # cells receive P·η: +200·0.9487 kWh over 1000 kWh = +18.97 points
    assert rd.soc_pct - 50 == pytest.approx(200 * ETA / 10, abs=0.3)

    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=200))
    while rd.soc_pct > 50:
        env.run(1)
    # exact energy balance between the AC counters and the cell energy
    net_cells = (rd.charged_kwh - charged0) * ETA - (rd.discharged_kwh - discharged0) / ETA
    assert net_cells == pytest.approx((rd.soc_pct - 50) / 100 * 1000, abs=0.5)
    # round trip ≈ 0.90 (AC out / AC in once SOC is back to the start)
    assert (rd.discharged_kwh - discharged0) / (rd.charged_kwh - charged0) == pytest.approx(
        0.90, abs=0.02)
    assert rt.cycles > 0


async def test_energy_counters_are_monotonic_and_sign_follows_direction(bess_env):
    env = bess_env
    slot = await env.add()
    rd = slot.runtime.reading
    _fast_clock(env)
    seen = []
    for sp in (-100, 100, -50, 0):
        env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=sp))
        for _ in range(5):
            env.run(1)
            seen.append((rd.charged_kwh, rd.discharged_kwh))
    assert all(b[0] >= a[0] and b[1] >= a[1] for a, b in zip(seen, seen[1:]))
    assert seen[-1][0] > seen[0][0] and seen[-1][1] > seen[0][1]


async def test_soc_limits_clamp_charge_and_discharge(bess_env):
    env = bess_env
    slot = await env.add(power_kw=500, energy_kwh=1000, soc=90, soc_min_pct=10, soc_max_pct=95)
    rd = slot.runtime.reading
    _fast_clock(env)
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-500))
    env.run(120)
    assert rd.soc_pct == pytest.approx(95.0, abs=0.01) and rd.soc_pct <= 95.0
    assert abs(rd.p_kw) < 1 and rd.state == BessState.STANDBY
    assert BessFault.SOC_HIGH in rd.alarms and not rd.faults

    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=500))
    env.run(240)
    assert rd.soc_pct == pytest.approx(10.0, abs=0.01) and rd.soc_pct >= 10.0 - 1e-9
    assert abs(rd.p_kw) < 1 and BessFault.SOC_LOW in rd.alarms


async def test_setpoint_beyond_rated_power_is_rejected(bess_env):
    slot = await bess_env.add(power_kw=500)
    with pytest.raises(PlantError) as err:
        bess_env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=501))
    assert err.value.status == 409
    assert slot.cfg.setpoint_kw == 0


async def test_power_is_ramp_limited(bess_env):
    env = bess_env
    slot = await env.add(power_kw=500, ramp_pct_per_s=10.0)     # 50 kW/s
    rd = slot.runtime.reading
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=400))
    env.run(1)
    assert rd.p_kw == pytest.approx(50, abs=1)
    env.run(1)
    assert rd.p_kw == pytest.approx(100, abs=1)
    env.run(10)
    assert rd.p_kw == pytest.approx(400, abs=1)
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-400))
    env.run(1)
    assert rd.p_kw == pytest.approx(350, abs=1)           # reversal also ramps


async def test_taper_reduces_power_near_the_limit(bess_env):
    slot = await bess_env.add(power_kw=500, soc=94, soc_max_pct=95)
    bess_env.run(1)
    # 1 point of headroom of the 5-point taper window → 20 % of rated
    assert slot.runtime.reading.max_charge_kw == pytest.approx(100, abs=1)


def test_auto_controller_pure_logic():
    cfg = BatteryConfig.model_construct(
        export_limit_kw=10, import_limit_kw=5, soc_min_pct=5, reserve_soc_pct=20,
        peak_start_h=18, peak_end_h=22)
    flow = lambda load, pv: BusFlow(load_kw=load, pv_kw=pv)    # noqa: E731
    assert auto_target_kw(cfg, 50, flow(30, 80), 12) == pytest.approx(-40)    # 50 surplus - 10
    assert auto_target_kw(cfg, 50, flow(30, 35), 12) == 0                    # under export limit
    assert auto_target_kw(cfg, 50, flow(100, 20), 12) == pytest.approx(75)   # 80 deficit - 5
    assert auto_target_kw(cfg, 15, flow(100, 20), 12) == 0                   # reserve kept
    assert auto_target_kw(cfg, 15, flow(100, 20), 19) == pytest.approx(75)   # peak: down to min
    assert auto_target_kw(cfg, 5, flow(100, 20), 19) == 0
    assert in_window(23, 22, 6) and not in_window(12, 22, 6)


async def test_auto_mode_charges_pv_surplus_and_zeroes_export(bess_env):
    env = bess_env
    await env.svc.add_inverters(InverterCreate(
        spec_key="huawei_sun2000_100ktl_ush0", bus_id=env.bus_id, transport=_tcp()))
    meter = await env.svc.add_meter(env.bus_id, MeterCreate(
        spec_key="eastron_sdm630", ct_primary_a=400, ct_secondary_a=5,
        transport=TransportConfig(mode="rtu", tcp_port=next_port(), unit_id=1)))
    env.sim.buses[env.bus_id].cfg.load.peak_kw = 30       # surplus ≈ 60 kW at noon
    slot = await env.add(power_kw=500, soc=40, mode=BessMode.AUTO)
    env.run(400)
    rd, m = slot.runtime.reading, env.sim.meters[meter.id].runtime.reading
    assert rd.state == BessState.CHARGING and rd.p_kw < -20
    assert abs(m.p_total) < 12000                          # export ≈ 0 (limit 0 kW)
    assert rd.soc_pct > 40


async def test_auto_mode_discharges_evening_deficit_down_to_minimum(bess_env):
    env = bess_env
    env.set_time(19)
    slot = await env.add(power_kw=500, soc=15, mode=BessMode.AUTO)
    meter = await env.svc.add_meter(env.bus_id, MeterCreate(
        spec_key="eastron_sdm630", ct_primary_a=400, ct_secondary_a=5,
        transport=TransportConfig(mode="rtu", tcp_port=next_port(), unit_id=1)))
    env.run(20)
    rd = slot.runtime.reading
    load = env.sim.buses[env.bus_id].load_kw
    assert rd.state == BessState.DISCHARGING                # peak window ignores the reserve
    assert rd.p_kw == pytest.approx(load, rel=0.15)
    assert abs(env.sim.meters[meter.id].runtime.reading.p_total) < 0.15 * load * 1000


async def test_auto_mode_keeps_reserve_outside_the_peak_window(bess_env):
    env = bess_env
    env.set_time(15)
    slot = await env.add(power_kw=500, soc=15, mode=BessMode.AUTO)   # below 20 % reserve
    env.run(10)
    assert abs(slot.runtime.reading.p_kw) < 1 and slot.runtime.reading.state == BessState.STANDBY


async def test_bus_balance_and_meter_sign(bess_env):
    env = bess_env
    meter = await env.svc.add_meter(env.bus_id, MeterCreate(
        spec_key="eastron_sdm630", ct_primary_a=400, ct_secondary_a=5,
        transport=TransportConfig(mode="rtu", tcp_port=next_port(), unit_id=1)))
    slot = await env.add(power_kw=500)
    bus, mrd = env.sim.buses[env.bus_id], env.sim.meters[meter.id].runtime.reading
    env.run(5)
    load = bus.load_kw
    base_import = mrd.p_total / 1000
    assert base_import == pytest.approx(load, rel=0.05)

    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-100))
    env.run(5)
    assert bus.gen_kw == pytest.approx(-100, abs=2)              # charging = negative generation
    assert mrd.p_total / 1000 == pytest.approx(bus.load_kw + 100, rel=0.05)   # more import
    imported = mrd.import_kwh

    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=250))
    export0 = mrd.export_kwh
    env.run(5)
    assert bus.gen_kw == pytest.approx(250, abs=3)
    assert mrd.p_total / 1000 == pytest.approx(bus.load_kw - 250, rel=0.05) and mrd.p_total < 0
    assert mrd.export_kwh > export0 and mrd.import_kwh == pytest.approx(imported, abs=0.01)
    assert env.sim.buses[env.bus_id].gen_kw == pytest.approx(
        sum(i.p_kw for i in env.sim.link.injections_for(env.bus_id)), abs=1e-6)


async def test_breaker_open_isolates_the_battery(bess_env, monkeypatch):
    from gridbench.domain import breaker as breaker_mod
    monkeypatch.setattr(breaker_mod, "SPRING_RECHARGE_S", 0.0)
    env = bess_env
    feeder = await env.svc.add_breaker(env.bus_id, BreakerCreate(spec_key="gridbench_generic", 
        role=BreakerRole.BESS_FEEDER, rated_a=2000, transport=_tcp()))
    slot = await env.add(power_kw=500)
    rd = slot.runtime.reading
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-200))
    env.run(5)
    assert rd.p_kw == pytest.approx(-200, abs=1)
    assert env.sim.breakers[feeder.id].runtime.reading.current_a > 100

    env.svc.command_breaker(feeder.id, BreakerCommand(action="open"))
    env.run(2)
    assert rd.p_kw == 0 and rd.state == BessState.FAULT and BessFault.GRID_FAULT in rd.faults
    assert env.sim.buses[env.bus_id].gen_kw == pytest.approx(0, abs=0.01)
    assert env.sim.bus_live(env.bus_id)                       # the bus itself stays live
    assert env.sim.bess_feeder_closed(env.bus_id) is False

    env.svc.command_breaker(feeder.id, BreakerCommand(action="close"))
    env.run(10)
    assert rd.p_kw == 0 and rd.state == BessState.STANDBY and rd.reconnect_remaining_s > 0
    env.run(40)                                                  # reconnect delay elapsed
    assert rd.p_kw == pytest.approx(-200, abs=1) and rd.state == BessState.CHARGING


async def test_incoming_breaker_open_or_no_grid_isolates_the_battery(bess_env):
    env = bess_env
    slot = await env.add()
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=100))
    env.run(3)
    assert slot.runtime.reading.p_kw == pytest.approx(100, abs=1)
    env.svc.set_energized(env.bus_id, False)
    env.run(2)
    assert slot.runtime.reading.p_kw == 0 and BessFault.GRID_FAULT in slot.runtime.reading.faults


async def test_fault_injection_and_clear(bess_env):
    env = bess_env
    slot = await env.add()
    rd = slot.runtime.reading
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=100))
    env.run(3)
    for fault in (BessFault.PCS_FAULT, BessFault.LOW_INSULATION, BessFault.SOC_HIGH):
        env.svc.command_battery(slot.cfg.id, BatteryCommand(inject_fault=fault))
        env.run(1)
        assert rd.state == BessState.FAULT and rd.p_kw == 0 and fault in rd.alarms
        env.svc.command_battery(slot.cfg.id, BatteryCommand(clear_fault=fault))
    env.run(3)
    assert rd.state == BessState.DISCHARGING and not rd.alarms - {BessFault.SOC_LOW}
    env.svc.command_battery(slot.cfg.id, BatteryCommand(inject_fault=BessFault.PCS_FAULT))
    env.svc.command_battery(slot.cfg.id, BatteryCommand(clear_all_faults=True))
    env.run(2)
    assert rd.state == BessState.DISCHARGING


async def test_over_temperature_trips_and_recovers(bess_env):
    env = bess_env
    slot = await env.add()
    rd = slot.runtime.reading
    _fast_clock(env)
    env.svc.command_battery(slot.cfg.id, BatteryCommand(inject_fault=BessFault.OVER_TEMP))
    env.run(60)
    assert rd.t_max_c >= 50 and BessFault.OVER_TEMP in rd.faults and rd.state == BessState.FAULT
    env.svc.command_battery(slot.cfg.id, BatteryCommand(clear_all_faults=True))
    env.run(120)
    assert rd.t_max_c < 45 and BessFault.OVER_TEMP not in rd.faults


async def test_start_stop_and_maintenance(bess_env):
    env = bess_env
    slot = await env.add()
    rd = slot.runtime.reading
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-100))
    env.run(3)
    assert rd.state == BessState.CHARGING
    env.svc.command_battery(slot.cfg.id, BatteryCommand(on=False))
    env.run(3)
    assert rd.state == BessState.OFF and rd.p_kw == 0
    env.svc.command_battery(slot.cfg.id, BatteryCommand(on=True, maintenance=True))
    env.run(3)
    assert rd.state == BessState.MAINTENANCE and rd.p_kw == 0
    env.svc.command_battery(slot.cfg.id, BatteryCommand(maintenance=False))
    env.run(3)
    assert rd.state == BessState.CHARGING


async def test_electrical_and_thermal_values_are_plausible(bess_env):
    env = bess_env
    slot = await env.add(spec_key="sungrow_st2752ux", power_kw=1000, energy_kwh=2752, soc=50)
    rd = slot.runtime.reading
    env.run(2)
    assert 1300 < rd.v_dc < 1400                                   # 416 LFP cells at ~3.3 V
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=100))
    env.run(5)
    assert rd.i_dc > 0 and rd.p_dc_kw == pytest.approx(100 / ETA, rel=0.01)
    assert rd.t_min_c < rd.t_avg_c < rd.t_max_c
    low = await env.add(soc=5.0)
    high = await env.add(soc=95.0)
    env.run(1)
    assert high.runtime.reading.v_dc > low.runtime.reading.v_dc


async def test_snapshot_contains_battery_and_totals(bess_env):
    env = bess_env
    slot = await env.add(power_kw=500, soc=60)
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-100))
    env.run(5)
    snap = snapshot(env.sim)
    (b,) = snap["batteries"]
    assert b["id"] == slot.cfg.id and b["state"] == "charging" and b["direction"] == "charging"
    for key in ("soc_pct", "soh_pct", "p_kw", "v_dc", "i_dc", "t_max_c", "t_min_c", "mode",
                "setpoint_kw", "charged_kwh", "discharged_kwh", "alarms", "modbus", "spec",
                "max_charge_kw", "max_discharge_kw", "cycles", "energy_kwh", "power_kw"):
        assert key in b, key
    assert b["modbus"]["status"] == "listening"
    assert snap["totals"]["bess_kw"] == pytest.approx(-100, abs=1)
    assert snap["totals"]["bess_soc_pct"] == pytest.approx(b["soc_pct"], abs=0.01)
    bus = snap["buses"][0]
    assert bus["batteries"] == [slot.cfg.id] and bus["bess_kw"] == pytest.approx(-100, abs=1)
    env.sim._last_history = 0.0                              # history samples once per real second
    env.run(1)
    assert env.sim.history[-1]["bess_kw"] == pytest.approx(-100, abs=1)


async def test_update_keeps_soc_and_counters_and_delete_bus_removes_batteries(bess_env):
    env = bess_env
    slot = await env.add(power_kw=500, soc=50)
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-200))
    env.sim.clock.set_speed(60)
    env.run(10)
    soc, charged = slot.runtime.reading.soc_pct, slot.runtime.reading.charged_kwh
    await env.svc.update_battery(slot.cfg.id, {"name": "Renombrada", "export_limit_kw": 5})
    new = env.sim.batteries[slot.cfg.id]
    assert new.cfg.name == "Renombrada" and new.runtime.reading.soc_pct == pytest.approx(soc, abs=0.01)
    assert new.runtime.reading.charged_kwh == pytest.approx(charged, abs=0.01)
    with pytest.raises(PlantError):
        await env.svc.update_battery(slot.cfg.id, {"soc_min_pct": 90, "soc_max_pct": 10})
    await env.svc.delete_bus(env.bus_id)
    assert not env.sim.batteries and not env.sim.scenario.batteries
