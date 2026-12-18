"""Tecsystem NT935 AD — Modbus RTU map (manual 1MN0102, "MODBUS MAPPING TABLE").

Only FC03 (read holding registers) and FC16 (write multiple registers); anything else answers
exception 01. Addresses are the ones in the table ("Address LO (10)") — sent as they are in the
request (no −1 offset; VERIFICAR on a real unit). Temperatures: signed 2's complement, 1 °C.

   1–5   model / firmware / channel count (ASCII)      6  options (LO b0 = AD, HI b0/1 = range)
   7     wrong datum received (ILLEGAL_DATA code)       8  info: b0 RESET has taken place
   9     commands (W): b0 clear RESET bit, b1 reset CPU error, b2 zero historical data
  10 HFN  11 FCD  12 voting  13 CPU setting (b2 FS alarm, b3 FS trip, b4 FS fault)
  14 CPU error (b0 ECH, b1 FCD fault, b2 CAL, b3 PT error)  15 relays status
  16 4–20 mA channel (0 hot, 1–4, 5 scan)  17 address  18 baud code  19 parity code  20 free
  21–24 FAN1 ON/OFF, FAN2 ON/OFF        25–40 per channel: temp, max, alarm, trip
  57–60 CHn setting (b0 enabled, b1 FAN1, b2 FAN2, b3 FAN_INT)
  65–68 CHn: HI story (b6 TRIP, b5 ALARM, b1 FOC, b0 FCC), LO status
A write is validated as a whole packet: thresholds out of order → exception 03 and register 7
holds the code (01, 04, 017, 018…); data the AD does not allow (disable CH1–3…) is dropped.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ...domain.thermal_monitor import Nt935Runtime, Nt935Settings, check_settings
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected

BAUD_CODES = {2400: 0, 4800: 1, 9600: 2, 19200: 3, 38400: 4}
PARITY_CODES = {"N": 0, "E": 1, "O": 2}
_ASCII = {1: "09", 2: "35", 3: " 1", 4: "00", 5: "04"}   # model "0935", fw "100", 4 channels (VERIFICAR)


def build_map() -> RegisterMap:
    h = "hr"
    rw = {"access": "rw"}
    pts = [Point(f"ascii{n}", h, n, "u16", description=d) for n, d in
           ((1, "Modelo (ASCII)"), (2, "Modelo (ASCII)"), (3, "Versión Fw (ASCII)"),
            (4, "Versión Fw (ASCII)"), (5, "Cantidad de canales (2 × ASCII)"))]
    pts += [
        Point("options", h, 6, "u16", description="Opciones: LO b0 = AD (4–20 mA + RS485), HI b0/1 rango"),
        Point("wrong_datum", h, 7, "u16", description="Dato erróneo recibido (código ILLEGAL_DATA)"),
        Point("info", h, 8, "u16", description="Info: b0 = hubo RESET"),
        Point("commands", h, 9, "u16", description="Mandos: b0 borra RESET, b1 reset error CPU, "
                                                     "b2 pone a cero históricos", **rw),
        Point("hfn", h, 10, "u16", 1, "h", description="HFN prueba de ventiladores (0 = no)", **rw),
        Point("fcd", h, 11, "u16", 1, "°C/s", description="FCD incremento rápido (0 = no)", **rw),
        Point("voting", h, 12, "u16", description="Voting (0 no, 1 sí)", **rw),
        Point("cpu_setting", h, 13, "u16", description="b2 FS alarma, b3 FS disparo, b4 FS falla", **rw),
        Point("cpu_error", h, 14, "u16", description="b0 ECH, b1 falla FCD, b2 CAL, b3 error PT"),
        Point("relays", h, 15, "u16", description="Relés (bobina): b0 FAN1, b1 FAN2, b2 ALARMA, "
                                                    "b3 DISPARO, b4 FALLA"),
        Point("ch_420", h, 16, "u16", description="Salida 4–20 mA: 0 hot, 1–4 canal, 5 scan", **rw),
        Point("address", h, 17, "u16", description="Dirección Modbus"),
        Point("baud", h, 18, "u16", description="Baudios: 0 2400 … 3 19200, 4 38400"),
        Point("parity", h, 19, "u16", description="Paridad: 0 N-1, 1 par, 2 impar, 3 N-2"),
        Point("free", h, 20, "u16", description="Libre"),
    ]
    for n, name in ((21, "fan1_on"), (22, "fan1_off"), (23, "fan2_on"), (24, "fan2_off")):
        pts.append(Point(name, h, n, "i16", 1, "°C", description=name.replace("_", " ").upper(), **rw))
    for ch in range(4):
        base = 25 + 4 * ch
        settable = ch in (0, 3)    # CH2/CH3 thresholds "as CH1": read only
        acc = rw if settable else {}
        pts += [Point(f"ch{ch + 1}_temp", h, base, "i16", 1, "°C", description=f"CH{ch + 1} temperatura"),
                Point(f"ch{ch + 1}_max", h, base + 1, "i16", 1, "°C", description=f"CH{ch + 1} máxima"),
                Point(f"ch{ch + 1}_alarm", h, base + 2, "i16", 1, "°C", description=f"CH{ch + 1} umbral alarma", **acc),
                Point(f"ch{ch + 1}_trip", h, base + 3, "i16", 1, "°C", description=f"CH{ch + 1} umbral disparo", **acc)]
    pts += [Point(f"res{n}", h, n, "u16", description="Reservado (00)") for n in range(41, 57)]
    pts += [Point(f"ch{ch + 1}_setting", h, 57 + ch, "u16", description=f"CH{ch + 1}: b0 habilitado, "
                  "b1 FAN1, b2 FAN2, b3 FAN_INT", **rw) for ch in range(4)]
    pts += [Point(f"res{n}", h, n, "u16", description="Reservado (00)") for n in range(61, 65)]
    pts += [Point(f"ch{ch + 1}_status", h, 65 + ch, "u16", description=f"CH{ch + 1}: HI histórico, "
                  "LO estado (b0 FCC, b1 FOC, b2 FCD, b3 FAN1, b4 FAN2, b5 ALARMA, b6 DISPARO)")
            for ch in range(4)]
    pts += [Point(f"res{n}", h, n, "u16", description="Reservado (00)") for n in range(69, 73)]
    return RegisterMap(pts)


class TecsystemNt935Profile(DeviceProfile):
    key = "tecsystem_nt935"
    label = "Tecsystem NT935 AD (Modbus RTU, manual 1MN0102)"
    supported_fcs = {3, 16}

    def __init__(self, device_id: str, baud: int = 19200, parity: str = "E") -> None:
        super().__init__(build_map())
        self.baud, self.parity = baud, parity
        self.staged: dict[str, int] = {}

    def values(self, rt: Nt935Runtime, now: datetime) -> dict[str, Any]:
        s = rt.settings
        out: dict[str, Any] = {f"ascii{n}": (ord(t[0]) << 8) | ord(t[1]) for n, t in _ASCII.items()}
        out.update({
            "options": 0x0001, "wrong_datum": rt.last_error, "info": int(rt.reset_flag),
            "commands": 0, "hfn": s.hfn_h, "fcd": s.fcd, "voting": int(s.voting),
            "cpu_setting": s.failsafe_alarm << 2 | s.failsafe_trip << 3 | s.failsafe_fault << 4,
            "cpu_error": rt.cpu_error, "relays": rt.relay_status(), "ch_420": s.out_420,
            "address": rt.cfg.transport.unit_id, "baud": BAUD_CODES.get(self.baud, 3),
            "parity": PARITY_CODES.get(self.parity, 1), "free": 0,
            "fan1_on": s.fan1_on_c, "fan1_off": s.fan1_off_c,
            "fan2_on": s.fan2_on_c, "fan2_off": s.fan2_off_c,
        })
        for ch in range(4):
            al, tr = (s.ch4_alarm_c, s.ch4_trip_c) if ch == 3 else (s.alarm_c, s.trip_c)
            n = ch + 1
            out.update({f"ch{n}_temp": round(rt.temps[ch]), f"ch{n}_max": round(rt.tmax[ch]),
                        f"ch{n}_alarm": al, f"ch{n}_trip": tr,
                        f"ch{n}_status": rt.story[ch] << 8 | rt.channel_status(ch)})
            enabled = ch < 3 or s.ch4_enabled
            out[f"ch{n}_setting"] = (int(enabled) | (s.fan1_enabled and ch < 3) << 1
                                     | (s.fan2_enabled and ch == 3) << 2 | (s.fan_int and ch < 3) << 3)
        out.update({f"res{n}": 0 for n in (*range(41, 57), *range(61, 65), *range(69, 73))})
        return out

    def on_write(self, point: Point, value: Any, rt: Nt935Runtime, now: datetime) -> None:
        self.staged[point.name] = int(value)

    def commit_write(self, rt: Nt935Runtime, now: datetime) -> None:
        staged, self.staged = self.staged, {}
        cmd = staged.pop("commands", None)
        if staged:
            new, code = self._merge(rt.settings, staged)
            if code:
                rt.last_error = code
                raise WriteRejected(f"ILLEGAL_DATA código {code:02d}")
            rt.last_error = 0
            rt.apply_settings(new)
        if cmd is not None:
            rt.command(cmd)

    @staticmethod
    def _merge(cur: Nt935Settings, w: dict[str, int]) -> tuple[Nt935Settings, int]:
        d = cur.model_dump()
        limits = {"hfn": (200, 20), "fcd": (30, 21), "ch_420": (5, 22), "voting": (1, 23)}
        for name, (top, code) in limits.items():
            if name in w and not 0 <= w[name] <= top:
                return cur, code
        mapping = {"hfn": "hfn_h", "fcd": "fcd", "ch_420": "out_420",
                   "fan1_on": "fan1_on_c", "fan1_off": "fan1_off_c",
                   "fan2_on": "fan2_on_c", "fan2_off": "fan2_off_c",
                   "ch1_alarm": "alarm_c", "ch1_trip": "trip_c",
                   "ch4_alarm": "ch4_alarm_c", "ch4_trip": "ch4_trip_c"}
        for reg, field in mapping.items():
            if reg in w:
                d[field] = w[reg]
        if "voting" in w:
            d["voting"] = bool(w["voting"])
        if "cpu_setting" in w:
            v = w["cpu_setting"]
            d.update(failsafe_alarm=bool(v & 4), failsafe_trip=bool(v & 8), failsafe_fault=bool(v & 16))
        # CH settings: CH1–3 cannot be disabled nor drive FAN2; CH4 cannot drive FAN1/FAN_INT
        if "ch1_setting" in w:
            d["fan1_enabled"] = bool(w["ch1_setting"] & 2)
            d["fan_int"] = bool(w["ch1_setting"] & 8)
        if "ch4_setting" in w:
            d["ch4_enabled"] = bool(w["ch4_setting"] & 1)
            d["fan2_enabled"] = bool(w["ch4_setting"] & 4)
        try:
            new = Nt935Settings.model_validate(d)
        except ValueError:
            return cur, 3          # out of range (exception without a specific code)
        return new, _check(new)


def _check(s: Nt935Settings) -> int:
    return check_settings(s)
