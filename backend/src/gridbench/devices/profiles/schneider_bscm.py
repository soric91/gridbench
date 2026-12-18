"""Schneider ComPacT NSX + MTc communicating motor mechanism + BSCM, through IFM (Modbus RTU)
or IFE (Modbus TCP). Register numbers from the guides are 1-based: address = register − 1.

  Command interface (DOCA0384 PacT Modbus guide):
    registers 8000–8019  command buffer, written with FC16; word 0 = command code
                         904 open, 905 close
    register  8021       command status: 3 in progress, 0 done, or error code
                         151 tripped (reset first), 152 already closed, 153 already open,
                         158 previous command in progress
  Circuit-breaker status (Compact NSX Modbus guide, standard dataset):
    register 32000 quality bits, 32001 status: bit0 OF (closed), bit1 SD (tripped),
    bit2 SDE (electrical fault). Legacy dataset: register 12001 (bit0 OF, bit1 SD).
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from ...domain.breaker import BreakerRejected, BreakerRuntime
from ..registers import Point, RegisterMap
from .base import DeviceProfile

CMD_OPEN, CMD_CLOSE = 904, 905
ST_DONE, ST_BUSY = 0, 3
ERR_TRIPPED, ERR_CLOSED, ERR_OPEN, ERR_BUSY = 151, 152, 153, 158


def _reg(n: int) -> int:
    return n - 1


def build_map() -> RegisterMap:
    h = "hr"
    pts = [Point("cmd_code", h, _reg(8000), "u16", access="rw",
                 description="Buffer de comando palabra 0: 904 abrir, 905 cerrar (FC16 × 20)")]
    pts += [Point(f"cmd_w{k}", h, _reg(8000 + k), "u16", access="rw",
                  description=f"Buffer de comando palabra {k}") for k in range(1, 20)]
    pts += [
        Point("cmd_reserved", h, _reg(8020), "u16", description="Reservado"),
        Point("cmd_status", h, _reg(8021), "u16", verify=True,
              description="Estado del comando: 3 en curso, 0 hecho, 151 disparado, "
                          "152 ya cerrado, 153 ya abierto, 158 comando previo en curso"),
        Point("legacy_status", h, _reg(12001), "u16",
              description="Estado (dataset legado): b0 OF cerrado, b1 SD disparado"),
        Point("quality", h, _reg(32000), "u16", description="Bits de calidad de 32001"),
        Point("status", h, _reg(32001), "u16",
              description="Estado: b0 OF cerrado, b1 SD disparado, b2 SDE falla eléctrica"),
    ]
    return RegisterMap(pts)


class SchneiderBscmProfile(DeviceProfile):
    key = "schneider_bscm"
    label = "Schneider ComPacT NSX MTc + BSCM (IFM/IFE)"

    def __init__(self, device_id: str) -> None:
        super().__init__(build_map())
        self.cmd_status = ST_DONE

    def values(self, rt: BreakerRuntime, now: datetime) -> dict[str, Any]:
        rd = rt.reading
        bits = int(rd.closed) | (int(rd.tripped) << 1)   # SDE needs a fault model: always 0
        status = ST_BUSY if rt.pending is not None else self.cmd_status
        return {"cmd_code": 0, **{f"cmd_w{k}": 0 for k in range(1, 20)}, "cmd_reserved": 0,
                "cmd_status": status, "legacy_status": bits, "quality": 0x0007,
                "status": bits}

    def on_write(self, point: Point, value: Any, rt: BreakerRuntime, now: datetime) -> None:
        if point.name != "cmd_code":
            return  # rest of the buffer: length, destination, password — accepted
        code = int(value)
        if code not in (CMD_OPEN, CMD_CLOSE):
            return
        close = code == CMD_CLOSE
        rd = rt.reading
        if rt.pending is not None:
            self.cmd_status = ERR_BUSY
        elif close and rd.tripped:
            self.cmd_status = ERR_TRIPPED
        elif close == rd.closed:
            self.cmd_status = ERR_CLOSED if close else ERR_OPEN
        else:
            try:
                rt.command(close, time.monotonic())
                self.cmd_status = ST_DONE
            except BreakerRejected:
                self.cmd_status = ERR_BUSY   # min. time between operations (VERIFICAR código)
