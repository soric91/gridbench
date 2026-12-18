"""Decowell EX-1130 Modbus TCP coupler — register map built from the module rail.

  FC02 DI bits 0..       FC01/05/15 DO bits 32768..
  FC04 input image 0..   FC03/06/16 output image 2048..
  FC03 diagnostics: 4108 status, 4109 counter, 4110 link, 4112/4113 image length (bits),
       4119 map version, 4120-4121 collective diag, 4136-4139 module status, 4144 watchdog,
       10238 module count. FC03/06 config: 4384 watchdog ×10 ms, 4385 restart,
       4401 timeout s, 4405 fail action. Diagnostic word layouts are VERIFICAR.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from ...domain.remote_io import (ACTION_CLEAR, ACTION_HOLD, DI_BIT_BASE, DO_BIT_BASE,
                                 RemoteIoRuntime, build_layout)
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected

MAP_VERSION = 1


def build_map(modules: list[str]) -> tuple[RegisterMap, list[tuple[int, str, str]],
                                           list[tuple[int, str, str]]]:
    layout = build_layout(modules)
    pts: list[Point] = []
    di: list[tuple[int, str, str]] = []
    do: list[tuple[int, str, str]] = []
    for s in layout:
        table, acc = ("ir", "r") if s.spec.kind in ("di", "ai") else ("hr", "rw")
        for w in range(s.spec.words):
            what = (f"canal {w * 16 + 1}–{min(s.spec.channels, w * 16 + 16)} (bit = canal)"
                    if s.spec.kind in ("di", "do") else
                    f"canal {w + 1} {s.spec.lo:g}–{s.spec.hi:g} {s.spec.unit} = 0–32767 (VERIFICAR)")
            pts.append(Point(f"s{s.slot}_w{w}", table, s.word + w, "u16", access=acc,
                             description=f"Slot {s.slot} {s.spec.key} {what}"))
        if s.bit is not None:
            target = di if s.spec.kind == "di" else do
            target += [(s.bit + c, f"s{s.slot}_{s.spec.kind}{c + 1}",
                        f"Slot {s.slot} {s.spec.key} canal {c + 1}") for c in range(s.spec.channels)]
    h = "hr"
    pts += [
        Point("status", h, 4108, "u16", description="Estado adaptador: b0 run, b1 watchdog, b2 timeout (VERIFICAR)", verify=True),
        Point("counter", h, 4109, "u16", description="Contador de ejecución"),
        Point("link", h, 4110, "u16", description="Enlace puertos Ethernet: b0 P1, b1 P2", verify=True),
        Point("out_bits", h, 4112, "u16", description="Largo imagen de salida (bits)"),
        Point("in_bits", h, 4113, "u16", description="Largo imagen de entrada (bits)"),
        Point("map_version", h, 4119, "u16", description="Versión del mapeo de registros"),
        Point("diag", h, 4120, "u32", description="Diagnóstico colectivo de módulos (0 = OK)"),
        Point("modules_ok", h, 4136, "u32", description="Módulos correctos: bit n-1 = slot n (VERIFICAR)", verify=True),
        Point("modules_fault", h, 4138, "u32", description="Módulos en falla/ausentes (VERIFICAR)", verify=True),
        Point("watchdog_now", h, 4144, "u16", unit="×10 ms", description="Tiempo restante del watchdog"),
        Point("watchdog_preset", h, 4384, "u16", unit="×10 ms", access="rw",
              description="Watchdog ×10 ms (0 = desactivado)"),
        Point("watchdog_restart", h, 4385, "u16", access="rw", description="Escribir 1 = reiniciar watchdog"),
        Point("timeout", h, 4401, "u16", unit="s", access="rw", description="Timeout conexión Modbus (s)"),
        Point("fail_action", h, 4405, "u16", access="rw",
              description="Acción tras falla de bus: 0 apagar salidas, 2 mantener"),
        Point("module_count", h, 10238, "u16", description="Módulos en la estación"),
    ]
    return RegisterMap(pts), di, do


class Ex1130Profile(DeviceProfile):
    key = "decowell_ex1130"
    label = "Decowell EX-1130 acoplador Modbus TCP + módulos EX"

    def __init__(self, modules: list[str]) -> None:
        reg_map, di, do = build_map(modules)
        super().__init__(reg_map)
        self.bit_points = {"di": di, "co": do} if do else {"di": di}
        self._n_do = len(do)

    def values(self, rt: RemoteIoRuntime, now: datetime) -> dict[str, Any]:
        vals: dict[str, Any] = {}
        words = {**rt.input_words(), **rt.output_words()}
        for s in rt.layout:
            for w in range(s.spec.words):
                vals[f"s{s.slot}_w{w}"] = words.get(s.word + w, 0)
        n = len(rt.layout)
        in_bits = sum(16 * s.spec.words for s in rt.layout if s.spec.kind in ("di", "ai"))
        out_bits = sum(16 * s.spec.words for s in rt.layout if s.spec.kind in ("do", "ao"))
        vals.update(status=rt.status_word, counter=rt.counter, link=1, out_bits=out_bits,
                    in_bits=in_bits, map_version=MAP_VERSION, diag=0,
                    modules_ok=(1 << n) - 1, modules_fault=0,
                    watchdog_now=rt.watchdog_now(time.monotonic()),
                    watchdog_preset=rt.cfg.watchdog_10ms, watchdog_restart=0,
                    timeout=rt.cfg.timeout_s, fail_action=rt.cfg.fail_action, module_count=n)
        return vals

    def bit_values(self, rt: RemoteIoRuntime, now: datetime) -> dict[str, list[bool]]:
        out = {"di": rt.di_bits()}
        if self._n_do:
            out["co"] = [False] * (DO_BIT_BASE - DI_BIT_BASE) + rt.do_bits()
        return out

    def on_bit_write(self, address: int, values: list[bool], rt: RemoteIoRuntime,
                     now: datetime) -> None:
        for k, v in enumerate(values):
            if not rt.write_do_bit(address + k - DO_BIT_BASE, v):
                raise WriteRejected(f"coil {address + k} no es una salida digital")

    def on_write(self, point: Point, value: Any, rt: RemoteIoRuntime, now: datetime) -> None:
        v = int(value)
        if point.name.startswith("s"):
            rt.write_word(point.address, v)
        elif point.name == "watchdog_preset":
            rt.cfg.watchdog_10ms, rt.changed = v, True
        elif point.name == "watchdog_restart" and v == 1:
            rt.restart_watchdog(time.monotonic())
        elif point.name == "timeout":
            rt.cfg.timeout_s, rt.changed = v, True
        elif point.name == "fail_action":
            if v not in (ACTION_CLEAR, ACTION_HOLD):
                raise WriteRejected("4405: 0 apagar salidas / 2 mantener último valor")
            rt.cfg.fail_action, rt.changed = v, True
