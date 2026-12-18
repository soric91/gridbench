"""Modbus transport configuration of one simulated device."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class TransportConfig(BaseModel):
    """How the device is exposed.

    - mode "tcp": Modbus TCP (MBAP) on `tcp_port`.
    - mode "rtu": Modbus RTU. With `serial_port` set → real/virtual serial line (pyserial);
      devices sharing a serial port share the RS-485 bus. Without `serial_port` →
      RTU-over-TCP on `tcp_port` (same RTU frames with CRC, carried by TCP).
    """

    mode: Literal["tcp", "rtu"] = "tcp"
    unit_id: int = Field(default=1, ge=1, le=247)
    host: str = "0.0.0.0"
    tcp_port: int | None = Field(default=None, ge=1, le=65535)
    serial_port: str | None = None
    baudrate: int = Field(default=9600, ge=1200, le=115200)
    parity: Literal["N", "E", "O"] = "N"
    stopbits: int = Field(default=1, ge=1, le=2)

    @property
    def endpoint_label(self) -> str:
        if self.mode == "rtu" and self.serial_port:
            return f"RTU {self.serial_port} {self.baudrate} 8{self.parity}{self.stopbits} id={self.unit_id}"
        kind = "TCP" if self.mode == "tcp" else "RTU-over-TCP"
        return f"{kind} {self.host}:{self.tcp_port} id={self.unit_id}"
