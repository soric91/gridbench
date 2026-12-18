"""Motorized breaker controller (motor operator + auxiliary-contact I/O) — GridBench map.

Generic map in the style of a breaker remote-control module with a 24 VDC digital I/O card:
  Coils (FC01 read, FC05/FC15 write)
    0  CLOSE      1 = close (motor), 0 = open; reads the actual position
    1  RESET      write 1 = reset trip latch (reads 0)
    2  TRIP_TEST  write 1 = trip the breaker (test / protection), reads 0
  Discrete inputs (FC02) — 24 VDC contacts seen by the digital input card
    0  52a closed   1  52b open   2  tripped   3  spring charged   4  downstream live
    5  remote mode (always 1)
  Input registers (FC04)
    0 state (0 open, 1 closed, 2 tripped)   1-3 contact voltage 52a/52b/trip ×0.01 V
    4 current ×0.1 A   5-6 operation counter U32   7 rated current A
  Holding registers (FC03/FC06) — for masters that only write registers
    0 command: write 1 close / 0 open, reads position   1 write 1 = reset trip
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from ...domain.breaker import BreakerRejected, BreakerRuntime
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected

COIL_CLOSE, COIL_RESET, COIL_TRIP = 0, 1, 2


def build_map() -> RegisterMap:
    i, h = "ir", "hr"
    pts = [
        Point("state", i, 0, "u16", description="0 abierto, 1 cerrado, 2 disparado"),
        Point("v_52a", i, 1, "u16", 100, "V", description="Tensión contacto 52a (cerrado)"),
        Point("v_52b", i, 2, "u16", 100, "V", description="Tensión contacto 52b (abierto)"),
        Point("v_trip", i, 3, "u16", 100, "V", description="Tensión contacto de disparo"),
        Point("current", i, 4, "u16", 10, "A", description="Corriente por el interruptor"),
        Point("operations", i, 5, "u32", description="Contador de maniobras"),
        Point("rated", i, 7, "u16", 1, "A", description="Corriente nominal In"),
        Point("command", h, 0, "u16", access="rw",
              description="Mando: escribir 1 cerrar / 0 abrir; lee la posición"),
        Point("reset", h, 1, "u16", access="rw", description="Escribir 1 = reset de disparo"),
    ]
    return RegisterMap(pts)


class BreakerProfile(DeviceProfile):
    key = "gridbench_breaker"
    label = "Interruptor motorizado GridBench (coils + DI 24 V)"
    bit_points = {
        "co": [(COIL_CLOSE, "close", "1 cerrar / 0 abrir (motor); lee la posición"),
               (COIL_RESET, "reset", "Escribir 1 = reset de disparo"),
               (COIL_TRIP, "trip_test", "Escribir 1 = disparo")],
        "di": [(0, "52a", "Contacto 52a: cerrado (24 V)"),
               (1, "52b", "Contacto 52b: abierto (24 V)"),
               (2, "tripped", "Alarma de disparo (24 V)"),
               (3, "spring_charged", "Resorte de cierre cargado"),
               (4, "downstream_live", "Tensión aguas abajo presente"),
               (5, "remote", "Selector en remoto")],
    }

    def __init__(self, device_id: str) -> None:
        super().__init__(build_map())

    def values(self, rt: BreakerRuntime, now: datetime) -> dict:
        rd = rt.reading
        state = 2 if rd.tripped else (1 if rd.closed else 0)
        return {"state": state, "v_52a": rd.v_52a, "v_52b": rd.v_52b, "v_trip": rd.v_trip,
                "current": rd.current_a, "operations": rd.operations, "rated": rt.cfg.rated_a,
                "command": int(rd.closed), "reset": 0}

    def bit_values(self, rt: BreakerRuntime, now: datetime) -> dict[str, list[bool]]:
        rd = rt.reading
        return {"co": [rd.closed, False, False],
                "di": [rd.closed, not rd.closed, rd.tripped, rd.spring_charged,
                       rd.downstream_live, True]}

    def on_bit_write(self, address: int, values: list[bool], rt: BreakerRuntime,
                     now: datetime) -> None:
        for k, value in enumerate(values):
            self._apply(address + k, value, rt)

    def on_write(self, point: Point, value: Any, rt: BreakerRuntime, now: datetime) -> None:
        if point.name == "command":
            if int(value) not in (0, 1):
                raise WriteRejected("mando: 1 cerrar / 0 abrir")
            self._apply(COIL_CLOSE, bool(value), rt)
        elif point.name == "reset" and int(value) == 1:
            self._apply(COIL_RESET, True, rt)

    @staticmethod
    def _apply(coil: int, value: bool, rt: BreakerRuntime) -> None:
        try:
            if coil == COIL_CLOSE:
                rt.command(value, time.monotonic())
            elif coil == COIL_RESET and value:
                rt.reset()
            elif coil == COIL_TRIP and value:
                rt.trip()
            elif coil > COIL_TRIP:
                raise WriteRejected(f"coil {coil} no existe")
        except BreakerRejected as exc:
            raise WriteRejected(str(exc)) from exc
