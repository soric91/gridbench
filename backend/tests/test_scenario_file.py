"""Save / load / share a plant as an encrypted, compressed .gbsim file."""

from __future__ import annotations

import base64
from datetime import datetime

import httpx
import pytest

from gridbench.api.app import create_app
from gridbench.engine import scenario_file
from gridbench.engine.plant import PlantService
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

from conftest import next_port

PWD = "clave-segura-1"


@pytest.fixture
async def api():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=5)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    app = create_app(sim)
    app.state.sim, app.state.plant = sim, PlantService(sim)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c, app
    await app.state.sim.stop()


async def _two_inverter_plant(client) -> None:
    r = await client.post("/api/buses", json={"name": "BT 480", "nominal_v": 480, "system": "3P4W",
                                              "load": {"peak_kw": 0}})
    bus = r.json()["id"]
    await client.post(f"/api/buses/{bus}/energize", json={"on": True})
    r = await client.post("/api/inverters", json={
        "spec_key": "huawei_sun2000_100ktl_ush0", "bus_id": bus, "count": 2,
        "transport": {"mode": "tcp", "tcp_port": next_port(), "unit_id": 1}})
    assert r.status_code == 201, r.text
    r = await client.post("/api/consumers", json={"preset": "industria", "power_kw": 90, "bus_id": bus})
    assert r.status_code == 201, r.text


async def test_export_then_import_restores_the_plant(api):
    client, app = api
    await _two_inverter_plant(client)
    before = app.state.sim.scenario.model_dump()
    r = await client.post("/api/scenario/export", json={"password": PWD, "name": "Dos inversores"})
    assert r.status_code == 200
    assert r.headers["content-disposition"].endswith('.gbsim"')
    blob = r.content
    assert blob[:4] == b"GBS\x01"
    assert b"huawei" not in blob                        # encrypted, not just compressed
    assert len(blob) < len(app.state.sim.scenario.model_dump_json()) / 3

    for inv in list(app.state.sim.scenario.inverters):  # wipe the plant
        await client.delete(f"/api/inverters/{inv.id}")
    assert app.state.sim.inverters == {}

    data = base64.b64encode(blob).decode()
    bad = await client.post("/api/scenario/import", json={"password": "otra-clave", "data": data})
    assert bad.status_code == 400 and "Contraseña" in bad.json()["detail"]

    r = await client.post("/api/scenario/import", json={"password": PWD, "data": data})
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["inverters"] == 2 and r.json()["summary"]["consumers"] == 1
    assert app.state.sim.scenario.model_dump() == before
    assert len(app.state.sim.inverters) == 2
    assert app.state.sim.clock.now.date() == datetime(2026, 3, 15).date()
    state = (await client.get("/api/state")).json()
    assert len(state["inverters"]) == 2


def test_tampered_or_foreign_files_are_rejected():
    blob = scenario_file.encode(Scenario(), PWD, "x")
    flipped = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(scenario_file.ScenarioFileError, match="dañado"):
        scenario_file.decode(flipped, PWD)
    with pytest.raises(scenario_file.ScenarioFileError, match="GridBench"):
        scenario_file.decode(b"PK\x03\x04" + bytes(60), PWD)
    with pytest.raises(scenario_file.ScenarioFileError, match="al menos"):
        scenario_file.encode(Scenario(), "corta")
    # same plant, same password → different bytes (random salt and nonce)
    assert scenario_file.encode(Scenario(), PWD) != scenario_file.encode(Scenario(), PWD)


async def test_reset_clears_everything_and_saved_file_brings_it_back(api):
    client, app = api
    await _two_inverter_plant(client)
    site = app.state.sim.scenario.site
    blob = (await client.post("/api/scenario/export", json={"password": PWD})).content
    r = await client.post("/api/scenario/reset", json={"keep_site": True})
    assert r.status_code == 200
    sc = app.state.sim.scenario
    assert sc.buses == [] and sc.inverters == [] and sc.consumers == []
    assert sc.site == site
    assert app.state.sim.inverters == {} and app.state.sim.consumers == {}
    r = await client.post("/api/scenario/import",
                          json={"password": PWD, "data": base64.b64encode(blob).decode()})
    assert r.json()["summary"]["inverters"] == 2
