"""Central Modbus traffic log: every request of every simulated device, newest last.

The simulator sees requests after pymodbus decoded them, so the frame shown is the PDU
rebuilt from (function, address, count/values) — no MBAP header / CRC.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import asdict, dataclass

MAX_ENTRIES = 5000
RATE_WINDOW_S = 10.0
SHOWN_VALUES = 16


@dataclass(frozen=True)
class TrafficEntry:
    seq: int
    t: float                 # wall clock (epoch s, ms resolution)
    sim_time: str
    device_id: str
    unit_id: int
    label: str               # tcp:502, RTU-over-TCP 5021, serial…
    fc: int
    address: int
    count: int
    values: list[int]        # read result or written values (first SHOWN_VALUES)
    exception: int | None    # Modbus exception code, None = OK
    pdu: str                 # rebuilt request PDU in hex


def _pdu(fc: int, address: int, count: int, written: list[int] | None) -> str:
    out = [fc, address >> 8 & 0xFF, address & 0xFF]
    if fc in (5,):
        out += [0xFF, 0x00] if written and written[0] else [0x00, 0x00]
    elif fc == 6 and written:
        out += [written[0] >> 8 & 0xFF, written[0] & 0xFF]
    else:
        out += [count >> 8 & 0xFF, count & 0xFF]
        if fc == 16 and written:
            out.append(2 * len(written))
            for w in written:
                out += [w >> 8 & 0xFF, w & 0xFF]
        elif fc == 15 and written:
            nbytes = (len(written) + 7) // 8
            out.append(nbytes)
            for b in range(nbytes):
                out.append(sum(1 << k for k in range(8) if b * 8 + k < len(written) and written[b * 8 + k]))
    return " ".join(f"{b:02X}" for b in out)


class TrafficLog:
    def __init__(self) -> None:
        self._entries: deque[TrafficEntry] = deque(maxlen=MAX_ENTRIES)
        self._seq = 0

    def record(self, device_id: str, unit_id: int, label: str, sim_time: str, fc: int,
               address: int, count: int, values: list[int], written: list[int] | None,
               exception: int | None) -> None:
        self._seq += 1
        self._entries.append(TrafficEntry(
            self._seq, round(time.time(), 3), sim_time, device_id, unit_id, label, fc, address,
            count, [int(v) for v in values[:SHOWN_VALUES]], exception,
            _pdu(fc, address, count, written)))

    def query(self, devices: set[str] | None, since: int, limit: int,
              errors_only: bool = False) -> list[dict]:
        out = [e for e in self._entries if e.seq > since
               and (devices is None or e.device_id in devices)
               and (not errors_only or e.exception is not None)]
        return [asdict(e) for e in out[-limit:]]

    def rates(self) -> dict[str, dict]:
        """Per device: requests/s over the last RATE_WINDOW_S and total errors kept."""
        now = time.time()
        stats: dict[str, dict] = {}
        for e in self._entries:
            st = stats.setdefault(e.device_id, {"recent": 0, "total": 0, "errors": 0, "last": 0.0})
            st["total"] += 1
            st["errors"] += e.exception is not None
            st["last"] = e.t
            if now - e.t <= RATE_WINDOW_S:
                st["recent"] += 1
        for st in stats.values():
            st["rate"] = round(st.pop("recent") / RATE_WINDOW_S, 2)
        return stats

    @property
    def last_seq(self) -> int:
        return self._seq

    def clear(self) -> None:
        self._entries.clear()
