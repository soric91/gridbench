"""Shared fixtures for the BESS tests: one 480 V busbar, clear sky, noon, no persistence."""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from datetime import datetime

import pytest

from gridbench.domain.grid import ElectricalSystem, LoadProfile, SiteLoadConfig
from gridbench.domain.transport import TransportConfig
from gridbench.engine.plant import BusCreate, PlantService
from gridbench.engine.plant_bess import BatteryCreate
from gridbench.engine.scenario import Scenario, WeatherConfig
from gridbench.engine.simulation import Simulation

_PORTS = itertools.count(26100)


def next_port() -> int:
    return next(_PORTS)


@dataclass
class BessEnv:
    sim: Simulation
    svc: PlantService
    bus_id: str

    def run(self, seconds: float, step: float = 1.0) -> None:
        for _ in range(int(seconds / step)):
            self.sim.tick(step)

    async def add(self, spec_key: str = "sunspec_bess_1mwh", power_kw: float = 500,
                  energy_kwh: float = 1000, soc: float = 50, soh: float = 100, **patch):
        """Add a battery (fast ramp unless patched) and return its simulation slot."""
        cfg = await self.svc.add_battery(BatteryCreate(
            spec_key=spec_key, bus_id=self.bus_id, power_kw=power_kw, energy_kwh=energy_kwh,
            soc_pct=soc, soh_pct=soh,
            transport=TransportConfig(mode="tcp", unit_id=1, tcp_port=next_port())))
        patch = {"ramp_pct_per_s": 100.0, **patch}
        cfg = await self.svc.update_battery(cfg.id, patch)
        return self.sim.batteries[cfg.id]

    def set_time(self, hour: int, minute: int = 0) -> None:
        self.sim.clock.set_time(datetime(2026, 3, 15, hour, minute))


@pytest.fixture
async def bess_env():
    sim = Simulation(Scenario(weather=WeatherConfig(mode="clear")), persist=False, seed=11)
    sim.clock.set_time(datetime(2026, 3, 15, 12, 0))
    await sim.start()
    svc = PlantService(sim)
    bus = svc.create_bus(BusCreate(
        name="BT 480", nominal_v=480, system=ElectricalSystem.TRI_TETRAFILAR,
        load=SiteLoadConfig(peak_kw=100, profile=LoadProfile.CONSTANT)))
    svc.set_energized(bus.id, True)
    yield BessEnv(sim, svc, bus.id)
    await sim.stop()
