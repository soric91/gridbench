"""Out of service without deleting: the item stops being simulated, its Modbus goes silent,
and the effect cascades only where it really interferes."""

from __future__ import annotations

from datetime import datetime

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.domain.grid import ElectricalSystem
from gridbench.domain.transport import TransportConfig
from gridbench.engine.errors import PlantError
from gridbench.engine.plant import BusCreate, InverterCommand, InverterCreate, MeterCreate, PlantService
from gridbench.engine.plant_transformer import TransformerCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

from conftest import next_port


@pytest.fixture
async def plant():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=9)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0, 0))
    await sim.start()
    svc = PlantService(sim)
    mv = svc.create_bus(BusCreate(name="MT", nominal_v=13200, system=ElectricalSystem.TRI_TRIFILAR))
    meter = await svc.add_meter(mv.id, MeterCreate(
        spec_key="schneider_pm5560", ct_primary_a=50, ct_secondary_a=5,
        transport=TransportConfig(mode="tcp", tcp_port=next_port(), unit_id=1)))
    lv = svc.create_bus(BusCreate(name="BT", nominal_v=800, system=ElectricalSystem.TRI_TRIFILAR))
    trafo = await svc.add_transformer(TransformerCreate(spec_key="eaton_envirotran_solar", kva=500,
                                                        hv_bus_id=mv.id, lv_bus_id=lv.id))
    invs = await svc.add_inverters(InverterCreate(
        spec_key="sungrow_sg350hx", bus_id=lv.id, count=2,
        transport=TransportConfig(mode="tcp", tcp_port=next_port(), unit_id=1)))
    cons = svc.add_consumer(dict(name="Casa", bus_id=lv.id, preset="residencia_resistiva", power_kw=20))
    svc.set_energized(mv.id, True)
    _run(sim, 200)
    yield sim, svc, dict(mv=mv, lv=lv, meter=meter, trafo=trafo, invs=invs, cons=cons)
    await sim.stop()


def _run(sim: Simulation, seconds: int) -> None:
    for _ in range(seconds):
        sim.tick(1.0)


async def _answers(port: int) -> bool:
    c = AsyncModbusTcpClient("127.0.0.1", port=port, timeout=1, retries=0)
    try:
        if not await c.connect():
            return False
        rr = await c.read_holding_registers(5000, count=1, device_id=1)
        return not rr.isError()
    except Exception:
        return False
    finally:
        c.close()


async def test_inverter_out_keeps_plant_running_and_silences_modbus(plant):
    sim, svc, p = plant
    a, b = p["invs"]
    gen_before = sim.buses[p["lv"].id].gen_kw
    assert await _answers(a.transport.tcp_port)
    r = await svc.set_in_service(a.id, False)
    assert r["level"] == "warning" and any("sigue con 1" in e for e in r["effects"])
    _run(sim, 30)
    assert sim.inverters[a.id].runtime.reading.ac_power_w == 0
    assert sim.inverters[b.id].runtime.reading.ac_power_w > 0          # the other keeps going
    assert 0 < sim.buses[p["lv"].id].gen_kw < gen_before * 0.7
    assert not await _answers(a.transport.tcp_port)
    with pytest.raises(PlantError, match="fuera de servicio"):
        svc.command_inverter(a.id, InverterCommand(on=False))
    total = sim.inverters[a.id].runtime.reading.total_kwh
    # back in service: restarts by itself, counters kept, Modbus answers again
    await svc.set_in_service(a.id, True)
    _run(sim, 400)
    rd = sim.inverters[a.id].runtime.reading
    assert rd.ac_power_w > 0 and rd.total_kwh >= total
    assert await _answers(a.transport.tcp_port)


async def test_transformer_out_cascades_to_lv_bus(plant):
    sim, svc, p = plant
    r = await svc.set_in_service(p["trafo"].id, False)
    assert r["level"] == "alarm"
    assert any("BT sin tensión" in e for e in r["effects"])
    assert any("2 inversor(es)" in e for e in r["effects"])
    assert any("consumo" in e for e in r["effects"])
    _run(sim, 10)
    assert not sim.bus_live(p["lv"].id)
    assert all(i.runtime.reading.ac_power_w == 0 for i in sim.inverters.values())
    assert sim.consumers[p["cons"].id].p_kw == 0
    assert abs(sim.meters[p["meter"].id].runtime.reading.p_total) < 1      # MV sees nothing
    snap_levels = {o["id"]: o["level"] for o in __import__(
        "gridbench.engine.snapshot", fromlist=["snapshot"]).snapshot(sim)["outages"]}
    assert snap_levels == {p["trafo"].id: "alarm"}


async def test_meter_or_consumer_out_does_not_disturb_power_flow(plant):
    sim, svc, p = plant
    gen = sim.buses[p["lv"].id].gen_kw
    r = await svc.set_in_service(p["meter"].id, False)
    assert r["level"] == "warning"
    r = await svc.set_in_service(p["cons"].id, False)
    assert r["level"] == "ok"
    _run(sim, 10)
    assert sim.buses[p["lv"].id].gen_kw == pytest.approx(gen, rel=0.1)
    assert sim.consumers[p["cons"].id].p_kw == 0
    assert sim.scenario.meters[0].in_service is False                      # persisted


async def test_bus_out_and_unknown_id(plant):
    sim, svc, p = plant
    r = await svc.set_in_service(p["mv"].id, False)
    assert r["level"] == "alarm" and any("BT sin tensión" in e for e in r["effects"])
    _run(sim, 5)
    assert not sim.bus_live(p["mv"].id) and not sim.bus_live(p["lv"].id)
    with pytest.raises(PlantError):
        await svc.set_in_service("nope", False)


async def test_snapshot_flags_every_item(plant):
    from gridbench.engine.snapshot import snapshot
    sim, svc, p = plant
    await svc.set_in_service(p["meter"].id, False)
    snap = snapshot(sim)
    for key in ("buses", "inverters", "meters", "transformers"):
        assert all("in_service" in x for x in snap[key])
    assert [m["in_service"] for m in snap["meters"]] == [False]
