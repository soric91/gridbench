"""ABB REF615 feeder protection relay operating a VD4 vacuum circuit breaker (MV).

Map from ABB "REF615 Modbus Point List Manual" 1MRS756581 C (REF615 Ver. 2.0 FE01-06).
The manual gives PLC addresses with base 1: protocol address = PLC address − 1.

  Registers (3X and 4X, same content):
    138–140  phase currents A/B/C      u16 ×1000  [× In of the CT]
    152–154  phase-ground voltages     u16 ×1000  [× Un]   (variants FE05/06)
    155–157  phase-phase voltages      u16 ×1000  [× Un]
    161/162  P total   i32 high word first   (units "see documentation": kW VERIFICAR)
    163/164  Q total   i32,  165/166 S total i32,  167 PF i16 ×1000
    170–…    indication bits packed 16 per register (reg.bit column)
    2027     CB operation counter u16
  Indications (1X, discrete inputs), "mom" value then "MCD" change bit:
    2720 Local/Remote (1 = Remote), 2742/2743 TRPPTRC1 trip output, 2834 CB closed,
    2888/2889 PHLPTOC1 operate, 2898 PHHPTOC1 operate, 2918 PHIPTOC1 operate
  Controls (0X, coils), CBCSWI1, unsecured:
    2048 open (select), 2049 close (select), 2050 cancel, 2051 operate,
    2052 direct open, 2053 direct close, 2060 reset indications and LEDs
MCD bits are simplified: set on the tick the momentary value changed (VERIFICAR vs CPM).
Control structures 8001–8025 (password + execute): not modelled (see Modbus CPM).
"""

from __future__ import annotations

import math
import time
from datetime import datetime
from typing import Any

from ...domain.breaker import BreakerRejected, BreakerRuntime
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected

BIT_BASE = 2720          # PLC bit address of reg 170 bit 0
REG_BASE = 170
BIT_LAST = 2935
C_OPEN, C_CLOSE, C_CANCEL, C_OPERATE, C_DOPEN, C_DCLOSE, C_RESET = 2048, 2049, 2050, 2051, 2052, 2053, 2060
IND = {  # PLC bit address → (name, description)
    2720: ("remote", "Local/Remoto: 1 = Remoto"),
    2724: ("ar_on", "Reconexión automática: 1 = activa"),
    2740: ("trp_op", "TRPPTRC1 señal de entrada (mom)"),
    2742: ("trp_tr", "TRPPTRC1 salida de disparo (mom)"),
    2834: ("cb_closed", "CCBRBRF1 interruptor cerrado (mom)"),
    2836: ("blk_open", "CBXCBR1 apertura bloqueada"),
    2838: ("blk_close", "CBXCBR1 cierre bloqueado"),
    2880: ("phl_str", "PHLPTOC1 51P-1 arranque (mom)"),
    2888: ("phl_op", "PHLPTOC1 51P-1 operación (mom)"),
    2898: ("phh_op", "PHHPTOC1 51P-2 operación (mom)"),
    2918: ("phi_op", "PHIPTOC1 50P operación (mom)"),
    2934: ("efl_op", "EFLPTOC1 51N-1 operación (mom)"),
}


def _a(plc: int) -> int:
    return plc - 1


def build_map() -> RegisterMap:
    pts: list[Point] = []
    for t in ("ir", "hr"):
        p = t + "_"
        pts += [Point(p + f"i_{ph}", t, _a(138 + k), "u16", 1000, "×In",
                      description=f"Corriente fase {ph.upper()} (CMMXU1)") for k, ph in enumerate("abc")]
        pts += [Point(p + "i_res", t, _a(141), "u16", 1000, "×In", description="Corriente residual")]
        pts += [Point(p + f"v_{ph}n", t, _a(152 + k), "u16", 1000, "×Un",
                      description=f"Tensión fase-tierra {ph.upper()} (VMMXU1)") for k, ph in enumerate("abc")]
        pts += [Point(p + f"v_{pp}", t, _a(155 + k), "u16", 1000, "×Un",
                      description=f"Tensión {pp.upper()} (VMMXU1)") for k, pp in enumerate(("ab", "bc", "ca"))]
        pts += [Point(p + "p", t, _a(161), "i32", 1, "kW", verify=True, description="P total (PEMMXU1), palabra alta primero"),
                Point(p + "q", t, _a(163), "i32", 1, "kvar", verify=True, description="Q total"),
                Point(p + "s", t, _a(165), "i32", 1, "kVA", verify=True, description="S total"),
                Point(p + "pf", t, _a(167), "i16", 1000, "", description="Factor de potencia medio")]
        pts += [Point(p + f"ind{r}", t, _a(r), "u16", description=f"Indicaciones empaquetadas reg {r}")
                for r in range(REG_BASE, REG_BASE + (BIT_LAST - BIT_BASE) // 16 + 1)]
        pts += [Point(p + "op_count", t, _a(2027), "u16", description="Contador de maniobras CBCSWI1")]
    return RegisterMap(pts)


class AbbRef615Profile(DeviceProfile):
    key = "abb_ref615"
    label = "ABB REF615 + VD4 (Modbus TCP/RTU, mapa 1MRS756581)"

    def __init__(self, device_id: str) -> None:
        super().__init__(build_map())
        self.bit_points = {
            "di": [(_a(a), n, d) for a, (n, d) in IND.items()]
                  + [(_a(a + 1), n + "_mcd", "MCD de " + n) for a, (n, _) in IND.items()],
            "co": [(_a(C_OPEN), "sel_open", "Seleccionar apertura (SBO)"),
                   (_a(C_CLOSE), "sel_close", "Seleccionar cierre (SBO)"),
                   (_a(C_CANCEL), "cancel", "Cancelar selección"),
                   (_a(C_OPERATE), "operate", "Ejecutar selección"),
                   (_a(C_DOPEN), "direct_open", "Apertura directa"),
                   (_a(C_DCLOSE), "direct_close", "Cierre directo"),
                   (_a(C_RESET), "reset_leds", "Reset indicaciones y LEDs (rearma disparo)")],
        }
        self.selected: bool | None = None
        self.prev: dict[int, bool] = {}
        self._at: datetime | None = None
        self._cur: dict[int, bool] = {}

    # ------------------------------------------------------------------ indications
    def _mom(self, rt: BreakerRuntime) -> dict[int, bool]:
        rd = rt.reading
        over = rd.tripped and rt.trip_cause == "overcurrent"
        return {2720: True, 2724: False, 2740: rd.tripped, 2742: rd.tripped,
                2834: rd.closed, 2836: False, 2838: rd.tripped,
                2880: over, 2888: over, 2898: False, 2918: False, 2934: False}

    def _bits(self, rt: BreakerRuntime, now: datetime) -> dict[int, bool]:
        """mom + MCD bits, computed once per refresh (registers and 1X share them)."""
        if now != self._at:
            mom = self._mom(rt)
            out = dict(mom)
            out.update({a + 1: self.prev.get(a, v) != v for a, v in mom.items()})
            self.prev, self._cur, self._at = mom, out, now
        return self._cur

    def bit_values(self, rt: BreakerRuntime, now: datetime) -> dict[str, list[bool]]:
        bits = self._bits(rt, now)
        di = [False] * BIT_LAST
        for plc, v in bits.items():
            di[_a(plc)] = v
        co = [False] * C_RESET
        co[_a(C_OPEN)] = self.selected is False
        co[_a(C_CLOSE)] = self.selected is True
        return {"di": di, "co": co}

    # ------------------------------------------------------------------ registers
    def values(self, rt: BreakerRuntime, now: datetime) -> dict[str, Any]:
        m = rt.meter
        i_pu = rt.reading.current_a / rt.cfg.rated_a if rt.cfg.rated_a else 0.0
        words: dict[int, int] = {}
        for plc, v in self._bits(rt, now).items():
            if v:
                r, b = divmod(plc - BIT_BASE, 16)
                words[r] = words.get(r, 0) | (1 << b)
        out: dict[str, Any] = {}
        for p in ("ir_", "hr_"):
            out.update({p + "i_a": i_pu, p + "i_b": i_pu, p + "i_c": i_pu, p + "i_res": 0.0,
                        p + "v_an": m["v_pu"], p + "v_bn": m["v_pu"], p + "v_cn": m["v_pu"],
                        p + "v_ab": m["v_pu"], p + "v_bc": m["v_pu"], p + "v_ca": m["v_pu"],
                        p + "p": m["p_kw"], p + "q": m["q_kvar"],
                        p + "s": math.hypot(m["p_kw"], m["q_kvar"]), p + "pf": m["pf"],
                        p + "op_count": rt.reading.operations % 65536})
            for r in range((BIT_LAST - BIT_BASE) // 16 + 1):
                out[p + f"ind{REG_BASE + r}"] = words.get(r, 0)
        return out

    # ------------------------------------------------------------------ controls
    def on_bit_write(self, address: int, values: list[bool], rt: BreakerRuntime, now: datetime) -> None:
        for k, v in enumerate(values):
            if v:
                self._control(address + k + 1, rt)

    def _control(self, plc: int, rt: BreakerRuntime) -> None:
        if plc in (C_OPEN, C_CLOSE):
            self.selected = plc == C_CLOSE
        elif plc == C_CANCEL:
            self.selected = None
        elif plc == C_OPERATE:
            if self.selected is None:
                raise WriteRejected("operar sin selección previa")
            close, self.selected = self.selected, None
            self._operate(close, rt)
        elif plc in (C_DOPEN, C_DCLOSE):
            self._operate(plc == C_DCLOSE, rt)
        elif plc == C_RESET:
            rt.reset()
        else:
            raise WriteRejected(f"coil {plc} no modelado")

    @staticmethod
    def _operate(close: bool, rt: BreakerRuntime) -> None:
        if close and rt.reading.tripped:
            raise WriteRejected("cierre bloqueado: disparo sin rearmar (coil 2060)")
        if close == rt.reading.closed:
            return
        try:
            rt.command(close, time.monotonic())
        except BreakerRejected as exc:
            raise WriteRejected(str(exc)) from exc
