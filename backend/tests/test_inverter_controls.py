"""Inverter setpoints written over Modbus cascade through the plant: inverter → LV bus →
transformer → MV bus → MV meter. Register numbers from the vendors' published maps."""

from __future__ import annotations

from datetime import datetime

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BusCreate, InverterCreate, MeterCreate, PlantService
from gridbench.engine.plant_transformer import TransformerCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

PORT = 25400


@pytest.fixture
async def sim():
    s = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=3)
    s.clock.set_time(datetime(2026, 3, 15, 12, 0, 0))
    await s.start()
    yield s
    await s.stop()


def _run(sim: Simulation, seconds: float, step: float = 1.0) -> None:
    for _ in range(int(seconds / step)):
        sim.tick(step)


async def _client(port: int) -> AsyncModbusTcpClient:
    c = AsyncModbusTcpClient("127.0.0.1", port=port)
    assert await c.connect()
    return c


async def _mv_plant(sim: Simulation, spec_key: str, port: int, lv_v: int = 800):
    svc = PlantService(sim)
    mv = svc.create_bus(BusCreate(name="MT", nominal_v=13200, system=ElectricalSystem.TRI_TRIFILAR))
    meter = await svc.add_meter(mv.id, MeterCreate(
        spec_key="schneider_pm5560", ct_primary_a=50, ct_secondary_a=5,
        transport=TransportConfig(mode="tcp", tcp_port=port, unit_id=1)))
    lv = svc.create_bus(BusCreate(name="BT", nominal_v=lv_v, system=ElectricalSystem.TRI_TRIFILAR))
    await svc.add_transformer(TransformerCreate(spec_key="eaton_envirotran_solar", kva=500,
                                                hv_bus_id=mv.id, lv_bus_id=lv.id))
    invs = await svc.add_inverters(InverterCreate(
        spec_key=spec_key, bus_id=lv.id,
        transport=TransportConfig(mode="tcp", tcp_port=port + 1, unit_id=1)))
    svc.set_energized(mv.id, True)
    _run(sim, 200)
    return mv, lv, sim.meters[meter.id], sim.inverters[invs[0].id], invs[0].transport.tcp_port


def _assert_cascade(sim: Simulation, mv, lv, meter, inv, q_expected_var: float) -> None:
    q_inv = inv.runtime.reading.reactive_var
    assert q_inv == pytest.approx(q_expected_var, rel=0.05)
    assert sim.buses[lv.id].gen_kvar * 1000 == pytest.approx(q_inv, rel=0.05)     # LV bus
    assert sim.buses[mv.id].trafo_kvar * 1000 == pytest.approx(-q_inv, rel=0.10)  # via trafo
    assert meter.runtime.reading.q_total == pytest.approx(-q_inv, rel=0.15)       # MV meter


async def test_sungrow_reactive_mode_gating_and_cascade(sim):
    mv, lv, meter, inv, port = await _mv_plant(sim, "sungrow_sg350hx", PORT)
    c = await _client(port)
    smax = inv.spec.max_kva * 1000
    # doc 5037 (protocol 5036) needs 5036 = 0xA2 first → exception
    assert (await c.write_register(5036, 200, device_id=1)).isError()
    assert not (await c.write_register(5007, 500, device_id=1)).isError()    # 5008: 50 % P
    assert not (await c.write_register(5035, 0xA2, device_id=1)).isError()   # 5036: Q % mode
    assert not (await c.write_register(5036, 200, device_id=1)).isError()    # 5037: +20.0 %
    _run(sim, 10)
    assert inv.runtime.reading.ac_power_w <= inv.spec.max_kw * 1000 * 0.505
    _assert_cascade(sim, mv, lv, meter, inv, 0.20 * smax)
    # 5036 = 0x55 switches reactive control off: PF back to 1, Q gone everywhere
    await c.write_register(5035, 0x55, device_id=1)
    _run(sim, 10)
    assert abs(inv.runtime.reading.reactive_var) < 1
    assert abs(sim.buses[mv.id].trafo_kvar) < 5
    c.close()


async def test_huawei_q_s_gradient_and_night_q(sim):
    mv, lv, meter, inv, port = await _mv_plant(sim, "huawei_sun2000_330ktl_h1", PORT + 10)
    c = await _client(port)
    smax = inv.spec.max_kva * 1000
    await c.write_register(40125, 500, device_id=1)          # 50.0 % active
    await c.write_register(40123, (-250) & 0xFFFF, device_id=1)  # Q/S = –0.25 (absorb)
    _run(sim, 10)
    _assert_cascade(sim, mv, lv, meter, inv, -0.25 * smax)
    # active power gradient 1 %/s: a 50 % → 20 % step takes ~30 s, not one tick
    await c.write_registers(42017, [0, 1000], device_id=1)    # u32, gain 1000
    await c.write_register(40125, 200, device_id=1)
    _run(sim, 5)
    p = inv.runtime.reading.ac_power_w / (inv.spec.max_kw * 1000)
    assert 0.40 < p < 0.48
    _run(sim, 40)
    assert inv.runtime.reading.ac_power_w / (inv.spec.max_kw * 1000) == pytest.approx(0.20, abs=0.01)
    # night: Q at night (40129, i32 kvar ×1000) keeps the transformer and MV meter busy
    sim.clock.set_time(datetime(2026, 3, 15, 23, 0, 0))
    q_night = 50.0
    raw = int(q_night * 1000)
    await c.write_registers(40129, [raw >> 16, raw & 0xFFFF], device_id=1)
    _run(sim, 20)
    assert inv.runtime.reading.ac_power_w == 0
    _assert_cascade(sim, mv, lv, meter, inv, q_night * 1000)
    c.close()


async def test_huawei_schedule_validity_reverts_setpoint(sim):
    mv, lv, meter, inv, port = await _mv_plant(sim, "huawei_sun2000_330ktl_h1", PORT + 20)
    c = await _client(port)
    await c.write_registers(42019, [0, 30], device_id=1)     # commands valid 30 s
    await c.write_register(40125, 300, device_id=1)          # 30 %
    _run(sim, 10)
    assert inv.runtime.reading.ac_power_w <= inv.spec.max_kw * 1000 * 0.305
    _run(sim, 30)
    assert inv.runtime.cmd.limit_pct == 100.0
    stored = (await c.read_holding_registers(42019, count=2, device_id=1)).registers
    assert stored == [0, 30]                                 # setting reads back
    c.close()


async def test_sunspec_model_123_var_pct_cascades(sim):
    mv, lv, meter, inv, port = await _mv_plant(sim, "sma_shp_150_20", PORT + 30, lv_v=600)
    c = await _client(port)
    # locate model 123 by walking the chain from 40002 (unit id 126 for SMA SC)
    uid = inv.cfg.transport.unit_id
    addr = 40002
    while True:
        mid, length = (await c.read_holding_registers(addr, count=2, device_id=uid)).registers
        if mid == 123:
            break
        addr += 2 + length
    names = ["Conn_WinTms", "Conn_RvrtTms", "Conn", "WMaxLimPct", "WMaxLimPct_WinTms",
             "WMaxLimPct_RvrtTms", "WMaxLimPct_RmpTms", "WMaxLim_Ena", "OutPFSet",
             "OutPFSet_WinTms", "OutPFSet_RvrtTms", "OutPFSet_RmpTms", "OutPFSet_Ena",
             "VArWMaxPct", "VArMaxPct", "VArAvalPct", "VArPct_WinTms", "VArPct_RvrtTms",
             "VArPct_RmpTms", "VArPct_Mod", "VArPct_Ena"]
    reg = {n: addr + 2 + k for k, n in enumerate(names)}
    await c.write_register(reg["WMaxLimPct"], 5000, device_id=uid)  # 50 % (SF –2)
    await c.write_register(reg["WMaxLim_Ena"], 1, device_id=uid)
    await c.write_register(reg["VArMaxPct"], 50, device_id=uid)    # 50 % of VArMax (SF 0)
    await c.write_register(reg["VArPct_Mod"], 2, device_id=uid)
    await c.write_register(reg["VArPct_Ena"], 1, device_id=uid)
    _run(sim, 10)
    var_max = inv.spec.max_kva * 1000 * 0.6
    q = inv.runtime.reading.reactive_var
    assert q == pytest.approx(0.5 * var_max, rel=0.05)
    assert sim.buses[mv.id].trafo_kvar * 1000 == pytest.approx(-q, rel=0.10)
    assert meter.runtime.reading.q_total == pytest.approx(-q, rel=0.15)
    c.close()
