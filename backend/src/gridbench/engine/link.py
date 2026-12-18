"""Energy link — internal protocol between busbars and inverters ("gridbench.link.v1").

The busbar never calls an inverter and vice versa: each publishes on the link.

    bus      → {"type": "grid.state", "bus": id, "energized", "v_ln", "v_ll", "frequency_hz", ...}
    inverter → {"type": "inverter.output", "inverter": id, "bus": id, "p_kw", "q_kvar",
                "phases": 1|3, "phase_index", "terminal": "LL3"|"LN"|"LL",
                "kind": "inverter"|"battery"}   (a battery publishes P < 0 while charging)

In-process consumers read the last value per key. The same messages are streamed over
WebSocket at /ws/link, and external simulators may publish "inverter.output" there
(they then count in the busbar balance and in the meter like a local inverter).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, replace

from ..domain.grid import GridState

EXTERNAL_TTL_S = 5.0
QUEUE_SIZE = 256
PROTOCOL = "gridbench.link.v1"


@dataclass(frozen=True)
class Injection:
    source: str
    bus_id: str
    p_kw: float
    q_kvar: float
    phases: int
    phase_index: int | None
    terminal: str
    external: bool = False
    kind: str = "inverter"      # "inverter" | "battery" (P < 0 = charging)
    stamp: float = 0.0


class EnergyLink:
    def __init__(self) -> None:
        self._grid: dict[str, GridState] = {}
        self._injections: dict[str, Injection] = {}
        self._subscribers: set[asyncio.Queue] = set()
        self.seq = 0

    # ------------------------------------------------------------------ publish
    def publish_grid(self, state: GridState) -> None:
        self._grid[state.bus_id] = state
        self._fanout(state.to_message())

    def publish_injection(self, inj: Injection) -> None:
        self._injections[inj.source] = inj
        self._fanout({"type": "inverter.output", "inverter": inj.source, "bus": inj.bus_id,
                      "p_kw": round(inj.p_kw, 4), "q_kvar": round(inj.q_kvar, 4),
                      "phases": inj.phases, "phase_index": inj.phase_index,
                      "terminal": inj.terminal, "external": inj.external,
                      "kind": inj.kind})

    def publish_external(self, msg: dict) -> str | None:
        """Validate a message from an external simulator; returns an error or None."""
        if msg.get("type") != "inverter.output":
            return "solo se acepta type=inverter.output"
        try:
            inj = Injection(source=f"ext:{msg['inverter']}", bus_id=str(msg["bus"]),
                            p_kw=float(msg["p_kw"]), q_kvar=float(msg.get("q_kvar", 0.0)),
                            phases=int(msg.get("phases", 3)),
                            phase_index=msg.get("phase_index"),
                            terminal=str(msg.get("terminal", "LL3")),
                            external=True, stamp=time.monotonic())
        except (KeyError, TypeError, ValueError) as exc:
            return f"mensaje inválido: {exc}"
        grid = self._grid.get(inj.bus_id)
        if grid is None:
            return f"barraje desconocido: {inj.bus_id}"
        if not grid.energized:
            inj = replace(inj, p_kw=0.0, q_kvar=0.0)  # no grid: an inverter cannot inject
        self.publish_injection(inj)
        return None

    # ------------------------------------------------------------------ read
    def grid(self, bus_id: str) -> GridState | None:
        return self._grid.get(bus_id)

    def injections_for(self, bus_id: str) -> list[Injection]:
        now = time.monotonic()
        stale = [k for k, v in self._injections.items()
                 if v.external and now - v.stamp > EXTERNAL_TTL_S]
        for k in stale:
            del self._injections[k]
        return [i for i in self._injections.values() if i.bus_id == bus_id]

    def forget(self, source: str) -> None:
        self._injections.pop(source, None)

    def forget_bus(self, bus_id: str) -> None:
        self._grid.pop(bus_id, None)

    # ------------------------------------------------------------------ streaming
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    def _fanout(self, msg: dict) -> None:
        if not self._subscribers:
            return
        self.seq += 1
        msg = {"protocol": PROTOCOL, "seq": self.seq, **msg}
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(msg)
