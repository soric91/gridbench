"""HTTP API of the batteries: create / list / patch / command / delete, snapshot and catalog."""

from __future__ import annotations

from datetime import datetime

import httpx
import pytest

from gridbench.api.app import create_app
from gridbench.engine.plant import PlantService
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

from conftest import next_port


@pytest.fixture
async def api():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=5)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    app = create_app(sim)
    app.state.sim, app.state.plant = sim, PlantService(sim)     # lifespan is not run by httpx
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://t") as client:
        yield client, sim
    await sim.stop()


async def _bus(client) -> str:
    r = await client.post("/api/buses", json={
        "name": "BT", "nominal_v": 480, "system": "3P4W",
        "load": {"peak_kw": 80, "profile": "constante"}})
    assert r.status_code == 201
    bus_id = r.json()["id"]
    assert (await client.post(f"/api/buses/{bus_id}/energize", json={"on": True})).status_code == 200
    return bus_id


async def test_catalog_lists_bess_specs_with_profiles(api):
    client, _ = api
    cat = (await client.get("/api/catalog")).json()
    keys = {b["key"]: b for b in cat["batteries"]}
    assert {"sunspec_bess_1mwh", "huawei_luna2000_2mwh", "sungrow_st2752ux"} <= set(keys)
    assert {b["profile"] for b in keys.values()} == {"sunspec_bess", "huawei_luna2000",
                                                      "sungrow_powertitan"}
    assert keys["sungrow_st2752ux"]["energy_kwh"] == 2752 and keys["sungrow_st2752ux"]["illustrative"]
    assert "VERIFICAR" in keys["huawei_luna2000_5mwh"]["notes"]


async def test_create_list_command_patch_delete(api):
    client, sim = api
    bus_id = await _bus(client)
    body = {"spec_key": "sungrow_st2752ux", "bus_id": bus_id, "power_kw": 400, "energy_kwh": 800,
            "soc_pct": 70, "transport": {"mode": "tcp", "unit_id": 1, "tcp_port": next_port()}}
    r = await client.post("/api/batteries", json=body)
    assert r.status_code == 201, r.text
    bid = r.json()["id"]
    assert r.json()["energy_kwh"] == 800 and r.json()["power_kw"] == 400

    assert (await client.patch(f"/api/batteries/{bid}", json={"ramp_pct_per_s": 100})).status_code == 200
    r = await client.post(f"/api/batteries/{bid}/command", json={"setpoint_kw": -150})
    assert r.status_code == 200
    for _ in range(5):
        sim.tick(1.0)
    (b,) = (await client.get("/api/batteries")).json()
    assert b["state"] == "charging" and b["p_kw"] == pytest.approx(-150, abs=1)
    assert b["mode"] == "manual" and b["modbus"]["status"] == "listening"

    state = (await client.get("/api/state")).json()
    assert state["batteries"][0]["id"] == bid
    assert state["buses"][0]["batteries"] == [bid]
    assert state["totals"]["bess_kw"] == pytest.approx(-150, abs=1)
    regs = (await client.get(f"/api/devices/{bid}/registers")).json()
    assert any(row["name"] == "power_setpoint" for row in regs["rows"])

    assert (await client.post(f"/api/batteries/{bid}/command", json={"mode": "auto"})).status_code == 200
    assert (await client.post(f"/api/batteries/{bid}/command",
                              json={"inject_fault": "pcs_fault"})).status_code == 200
    sim.tick(1.0)
    assert sim.batteries[bid].runtime.reading.state.value == "fault"
    assert (await client.post(f"/api/batteries/{bid}/command",
                              json={"clear_all_faults": True})).status_code == 200

    assert (await client.delete(f"/api/batteries/{bid}")).status_code == 204
    assert (await client.get("/api/batteries")).json() == []
    assert bid not in sim.modbus._endpoints


async def test_api_validation_errors(api):
    client, _ = api
    bus_id = await _bus(client)
    tcp = {"mode": "tcp", "unit_id": 1, "tcp_port": next_port()}
    assert (await client.post("/api/batteries", json={
        "spec_key": "nope", "bus_id": bus_id})).status_code == 404
    assert (await client.post("/api/batteries", json={
        "spec_key": "sunspec_bess_1mwh", "bus_id": "bus-x"})).status_code == 404
    assert (await client.post("/api/batteries", json={
        "spec_key": "sunspec_bess_1mwh", "bus_id": bus_id, "power_kw": -5})).status_code == 422
    r = await client.post("/api/batteries", json={
        "spec_key": "sunspec_bess_1mwh", "bus_id": bus_id, "transport": tcp})
    bid = r.json()["id"]
    assert (await client.post(f"/api/batteries/{bid}/command",
                              json={"setpoint_kw": 99999})).status_code == 409
    assert (await client.post(f"/api/batteries/{bid}/command", json={"mode": "x"})).status_code == 422
    assert (await client.patch(f"/api/batteries/{bid}", json={
        "soc_min_pct": 80, "soc_max_pct": 20})).status_code == 422
    assert (await client.post("/api/batteries/zzz/command", json={"on": True})).status_code == 404
    assert (await client.delete("/api/batteries/zzz")).status_code == 404
    # another device on the same TCP port and unit id is refused
    dup = await client.post("/api/batteries", json={
        "spec_key": "sunspec_bess_1mwh", "bus_id": bus_id, "transport": tcp})
    assert dup.status_code == 422


async def test_bess_feeder_breaker_can_be_created(api):
    client, _ = api
    bus_id = await _bus(client)
    r = await client.post(f"/api/buses/{bus_id}/breakers", json={"role": "bess_feeder", "rated_a": 1600})
    assert r.status_code == 201 and r.json()["name"] == "Alimentador BESS"
    state = (await client.get("/api/state")).json()
    assert state["buses"][0]["bess_feeder_closed"] is True
    assert state["breakers"][0]["role_label"].startswith("Alimentador BESS")
