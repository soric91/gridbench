"""Scenario: everything the user configured. Persisted as JSON between runs."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from ..domain.battery import BatteryConfig
from ..domain.breaker import BreakerConfig
from ..domain.grid import BusConfig
from ..domain.inverter import InverterConfig
from ..domain.meter import MeterConfig
from ..domain.station import StationConfig
from ..domain.remote_io import RemoteIoConfig
from ..domain.transformer import TransformerConfig
from ..domain.comm import SerialBusConfig
from ..domain.consumer import ConsumerConfig
from ..domain.site import DEFAULT_SITE_KEY, SITE_PRESETS, SiteProfile

log = logging.getLogger(__name__)


class WeatherConfig(BaseModel):
    mode: str = Field(default="auto", pattern="^(auto|manual|clear)$")
    manual_cover: float = Field(default=0.0, ge=0, le=1)
    cloudiness_override: float | None = Field(default=None, ge=0, le=1)


class Scenario(BaseModel):
    site: SiteProfile = Field(default_factory=lambda: SITE_PRESETS[DEFAULT_SITE_KEY])
    speed: float = 1.0
    weather: WeatherConfig = Field(default_factory=WeatherConfig)
    buses: list[BusConfig] = Field(default_factory=list)
    meters: list[MeterConfig] = Field(default_factory=list)
    inverters: list[InverterConfig] = Field(default_factory=list)
    breakers: list[BreakerConfig] = Field(default_factory=list)
    stations: list[StationConfig] = Field(default_factory=list)
    remote_io: list[RemoteIoConfig] = Field(default_factory=list)
    transformers: list[TransformerConfig] = Field(default_factory=list)
    serial_buses: list[SerialBusConfig] = Field(default_factory=list)
    batteries: list[BatteryConfig] = Field(default_factory=list)
    consumers: list[ConsumerConfig] = Field(default_factory=list)


def data_path() -> Path:
    base = Path(os.environ.get("GRIDBENCH_DATA", Path(__file__).resolve().parents[3] / "data"))
    base.mkdir(parents=True, exist_ok=True)
    return base / "scenario.json"


def load_scenario(path: Path | None = None) -> Scenario:
    path = path or data_path()
    if not path.exists():
        return Scenario()
    try:
        return Scenario.model_validate_json(path.read_text(encoding="utf-8"))
    except (ValidationError, json.JSONDecodeError) as exc:
        log.error("Escenario inválido en %s, se inicia vacío: %s", path, exc)
        backup = path.with_suffix(".invalid.json")
        path.replace(backup)
        return Scenario()


def save_scenario(scenario: Scenario, path: Path | None = None) -> None:
    path = path or data_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(scenario.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(path)
