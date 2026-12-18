"""Portable, encrypted, compact plant files (.gbsim) to save / load / share a simulation.

Layout (all binary, no padding):
    b"GBS" | version (1 B) | salt (16 B) | nonce (12 B) | AES-256-GCM ciphertext + tag (16 B)
Plaintext = raw LZMA2 (preset 9e, no container header) of compact JSON:
    {"v": 1, "name": str, "saved_at": iso, "clock": iso | null, "scenario": {...}}
The scenario is dumped with exclude_defaults, so only what differs from defaults travels.
Key = scrypt(password, salt, n=2**15, r=8, p=1) → 32 bytes. The 4-byte header is
authenticated as associated data: a wrong password or any altered byte fails the tag.
"""

from __future__ import annotations

import json
import lzma
import os
from dataclasses import dataclass
from datetime import datetime
from hashlib import scrypt

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import ValidationError

from .scenario import Scenario

MAGIC = b"GBS"
VERSION = 1
HEADER = MAGIC + bytes([VERSION])
SALT_LEN, NONCE_LEN, TAG_LEN = 16, 12, 16
SCRYPT = dict(n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)
FILTERS = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME}]
MAX_FILE = 4 * 1024 * 1024            # encrypted file
MAX_PLAIN = 32 * 1024 * 1024          # decompressed JSON (zip-bomb guard)
MIN_PASSWORD = 8
EXTENSION = ".gbsim"


class ScenarioFileError(ValueError):
    """Bad password, damaged / foreign file or invalid content (message is user-facing)."""


@dataclass(frozen=True)
class LoadedPlant:
    name: str
    saved_at: str
    clock: datetime | None
    scenario: Scenario


def _key(password: str, salt: bytes) -> bytes:
    if len(password) < MIN_PASSWORD:
        raise ScenarioFileError(f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres")
    return scrypt(password.encode("utf-8"), salt=salt, **SCRYPT)


def encode(scenario: Scenario, password: str, name: str = "",
           clock: datetime | None = None) -> bytes:
    doc = {"v": VERSION, "name": name, "saved_at": datetime.now().isoformat(timespec="seconds"),
           "clock": clock.isoformat(timespec="seconds") if clock else None,
           "scenario": scenario.model_dump(mode="json", exclude_defaults=True)}
    raw = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    packed = lzma.compress(raw, format=lzma.FORMAT_RAW, filters=FILTERS)
    salt, nonce = os.urandom(SALT_LEN), os.urandom(NONCE_LEN)
    return HEADER + salt + nonce + AESGCM(_key(password, salt)).encrypt(nonce, packed, HEADER)


def decode(blob: bytes, password: str) -> LoadedPlant:
    if len(blob) > MAX_FILE:
        raise ScenarioFileError("Archivo demasiado grande")
    if len(blob) < len(HEADER) + SALT_LEN + NONCE_LEN + TAG_LEN or blob[:3] != MAGIC:
        raise ScenarioFileError("No es un archivo de GridBench (.gbsim)")
    if blob[3] != VERSION:
        raise ScenarioFileError(f"Versión de archivo {blob[3]} no soportada")
    salt = blob[4:4 + SALT_LEN]
    nonce = blob[4 + SALT_LEN:4 + SALT_LEN + NONCE_LEN]
    try:
        packed = AESGCM(_key(password, salt)).decrypt(nonce, blob[4 + SALT_LEN + NONCE_LEN:], HEADER)
    except InvalidTag as exc:
        raise ScenarioFileError("Contraseña incorrecta o archivo dañado") from exc
    dec = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=FILTERS)
    try:
        raw = dec.decompress(packed, max_length=MAX_PLAIN)
    except lzma.LZMAError as exc:
        raise ScenarioFileError("Contenido dañado") from exc
    if not dec.eof:
        raise ScenarioFileError("Contenido demasiado grande o incompleto")
    try:
        doc = json.loads(raw)
        scenario = Scenario.model_validate(doc["scenario"])
        clock = datetime.fromisoformat(doc["clock"]) if doc.get("clock") else None
    except (ValueError, KeyError, TypeError, ValidationError) as exc:
        raise ScenarioFileError(f"Configuración inválida: {str(exc)[:200]}") from exc
    return LoadedPlant(str(doc.get("name", "")), str(doc.get("saved_at", "")), clock, scenario)


def summary(sc: Scenario) -> dict:
    return {k: len(getattr(sc, k)) for k in
            ("buses", "inverters", "meters", "batteries", "transformers", "breakers",
             "consumers", "stations", "remote_io", "serial_buses")}
