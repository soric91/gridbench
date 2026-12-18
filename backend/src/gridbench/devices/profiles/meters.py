"""Energy meter register maps.

- Chint DTSU666 / DTSU666-H: holding FC3, float32 ABCD, scaled (×0.1 V, ×0.001 A, ×0.1 W).
  Values on the secondary side; IrAt (CT) / UrAt (PT ×0.1) published at 0x0006/0x0007.
- Chint DDSU666: holding FC3 float32 in engineering units (V, A, kW).
- Eastron SDM630 / SDM120: input FC4 float32 ABCD, primary values; config in holding.
- Schneider PM5560: holding FC3 float32, doc base 1 (address − 1), primary values;
  energies in float kWh (2700..) and INT64 Wh (3204..).
"""

from __future__ import annotations

from datetime import datetime

from ...domain.meter import MeterRuntime
from ..registers import Point, RegisterMap
from .base import DeviceProfile, serial_for


def _f(table, addr, name, gain=1.0, unit="", desc="", access="r", verify=False):
    return Point(name, table, addr, "f32", gain, unit, access, desc, 0, False, verify)


# ------------------------------------------------------------------ Chint DTSU666
def _dtsu_map() -> RegisterMap:
    h = "hr"
    pts = [
        Point("rev", h, 0x0000, "u16", description="Software version (REV.)"),
        Point("ucode", h, 0x0001, "u16", access="rw", description="Programming password"),
        Point("clre", h, 0x0002, "u16", access="rw", description="Energy clear (write 0x000A)"),
        Point("net", h, 0x0003, "u16", access="rw", description="Wiring 0=3P4W, 1=3P3W"),
        Point("irat", h, 0x0006, "u16", access="rw", description="Current ratio IrAt (CT)"),
        Point("urat", h, 0x0007, "u16", 10, access="rw", description="Voltage ratio UrAt ×0.1 (PT)"),
        Point("protocol", h, 0x002C, "u16", access="rw", description="1 DL/T645, 2..: Modbus"),
        Point("addr", h, 0x002D, "u16", access="rw", description="Modbus address"),
        Point("baud", h, 0x002E, "u16", access="rw", description="0 1200, 1 2400, 2 4800, 3 9600"),
    ]
    for i, n in enumerate(["uab", "ubc", "uca", "ua", "ub", "uc"]):
        pts.append(_f(h, 0x2000 + 2 * i, n, 10, "V", f"{n.upper()} ×0.1 V"))
    for i, n in enumerate(["ia", "ib", "ic"]):
        pts.append(_f(h, 0x200C + 2 * i, n, 1000, "A", f"{n.upper()} ×0.001 A"))
    for i, n in enumerate(["pt", "pa", "pb", "pc"]):
        pts.append(_f(h, 0x2012 + 2 * i, n, 10, "W", f"{n.upper()} ×0.1 W"))
    for i, n in enumerate(["qt", "qa", "qb", "qc"]):
        pts.append(_f(h, 0x201A + 2 * i, n, 10, "var", f"{n.upper()} ×0.1 var"))
    for i, n in enumerate(["pft", "pfa", "pfb", "pfc"]):
        pts.append(_f(h, 0x202A + 2 * i, n, 1000, "", f"{n.upper()} ×0.001"))
    pts.append(_f(h, 0x2044, "freq", 100, "Hz", "Frequency ×0.01 Hz"))
    pts.append(_f(h, 0x401E, "imp_ep", 1, "kWh", "ImpEp total forward active energy"))
    for k in range(4):
        pts.append(_f(h, 0x4020 + 2 * k, f"imp_ep_t{k + 1}", 1, "kWh", f"ImpEp tariff {k + 1}"))
    pts.append(_f(h, 0x4028, "exp_ep", 1, "kWh", "ExpEp total reverse active energy"))
    for k in range(4):
        pts.append(_f(h, 0x402A + 2 * k, f"exp_ep_t{k + 1}", 1, "kWh", f"ExpEp tariff {k + 1}"))
    return RegisterMap(pts, fill=[("hr", 0x0000, 0x002E), ("hr", 0x2000, 0x2045)])


class ChintDtsu666Profile(DeviceProfile):
    key = "chint_dtsu666"
    label = "Chint DTSU666 Modbus (holding float32)"

    def __init__(self, device_id: str, unit_id: int) -> None:
        super().__init__(_dtsu_map())
        self.unit_id = unit_id

    def values(self, rt: MeterRuntime, now: datetime) -> dict:
        rd, cfg = rt.reading, rt.cfg
        ki, kv = cfg.ct_ratio, cfg.pt_ratio
        kp = ki * kv
        v = {"rev": 0x0100, "ucode": 701, "clre": 0, "net": 0, "irat": round(ki),
             "urat": kv, "protocol": 3, "addr": self.unit_id, "baud": 3,
             "freq": rd.frequency_hz, "pt": rd.p_total / kp, "qt": rd.q_total / kp,
             "pft": rd.pf_total, "imp_ep": rd.import_kwh, "exp_ep": rd.export_kwh}
        for k, ph in enumerate("abc"):
            v[f"u{ph}"] = rd.v_ln[k] / kv
            v[f"i{ph}"] = rd.i[k] / ki
            v[f"p{ph}"] = rd.p[k] / kp
            v[f"q{ph}"] = rd.q[k] / kp
            v[f"pf{ph}"] = rd.pf[k]
        v.update({"uab": rd.v_ll[0] / kv, "ubc": rd.v_ll[1] / kv, "uca": rd.v_ll[2] / kv})
        for k in range(4):
            v[f"imp_ep_t{k + 1}"] = rd.tariff_import_kwh[k]
            v[f"exp_ep_t{k + 1}"] = rd.tariff_export_kwh[k]
        return v


# ------------------------------------------------------------------ Chint DDSU666
def _ddsu_map() -> RegisterMap:
    h = "hr"
    pts = [Point("irat", h, 0x0006, "u16", access="rw", description="Current ratio"),
           Point("addr", h, 0x002D, "u16", access="rw", description="Modbus address"),
           _f(h, 0x2000, "u", 1, "V", "Voltage"), _f(h, 0x2002, "i", 1, "A", "Current"),
           _f(h, 0x2004, "p", 1, "kW", "Active power"), _f(h, 0x2006, "q", 1, "kvar", "Reactive power"),
           _f(h, 0x2008, "s", 1, "kVA", "Apparent power"), _f(h, 0x200A, "pf", 1, "", "Power factor"),
           _f(h, 0x200E, "freq", 1, "Hz", "Frequency"),
           _f(h, 0x4000, "imp_ep", 1, "kWh", "Forward active energy"),
           _f(h, 0x400A, "exp_ep", 1, "kWh", "Reverse active energy")]
    return RegisterMap(pts, fill=[("hr", 0x2000, 0x200F), ("hr", 0x4000, 0x400B)])


class ChintDdsu666Profile(DeviceProfile):
    key = "chint_ddsu666"
    label = "Chint DDSU666 Modbus (holding float32)"

    def __init__(self, device_id: str, unit_id: int) -> None:
        super().__init__(_ddsu_map())
        self.unit_id = unit_id

    def values(self, rt: MeterRuntime, now: datetime) -> dict:
        rd = rt.reading
        return {"irat": 1, "addr": self.unit_id, "u": rd.v_ln[0], "i": rd.i[0],
                "p": rd.p_total / 1000, "q": rd.q_total / 1000, "s": rd.s_total / 1000,
                "pf": rd.pf_total, "freq": rd.frequency_hz, "imp_ep": rd.import_kwh,
                "exp_ep": rd.export_kwh}


# ------------------------------------------------------------------ Eastron SDM630 / SDM120
def _sdm_map(three_phase: bool) -> RegisterMap:
    i = "ir"
    pts = []
    phases = "123" if three_phase else "1"
    for k, ph in enumerate(phases):
        pts += [_f(i, 0x0000 + 2 * k, f"v{ph}", 1, "V", f"Phase {ph} line to neutral volts"),
                _f(i, 0x0006 + 2 * k, f"i{ph}", 1, "A", f"Phase {ph} current"),
                _f(i, 0x000C + 2 * k, f"p{ph}", 1, "W", f"Phase {ph} active power"),
                _f(i, 0x0012 + 2 * k, f"s{ph}", 1, "VA", f"Phase {ph} apparent power"),
                _f(i, 0x0018 + 2 * k, f"q{ph}", 1, "var", f"Phase {ph} reactive power"),
                _f(i, 0x001E + 2 * k, f"pf{ph}", 1, "", f"Phase {ph} power factor")]
    if three_phase:
        pts += [_f(i, 0x002A, "v_avg", 1, "V", "Average line to neutral volts"),
                _f(i, 0x002E, "i_avg", 1, "A", "Average line current"),
                _f(i, 0x0030, "i_sum", 1, "A", "Sum of line currents"),
                _f(i, 0x0034, "p_total", 1, "W", "Total system power"),
                _f(i, 0x0038, "s_total", 1, "VA", "Total system VA"),
                _f(i, 0x003C, "q_total", 1, "var", "Total system VAr"),
                _f(i, 0x003E, "pf_total", 1, "", "Total system power factor"),
                _f(i, 0x00C8, "v12", 1, "V", "Line 1 to line 2 volts"),
                _f(i, 0x00CA, "v23", 1, "V", "Line 2 to line 3 volts"),
                _f(i, 0x00CC, "v31", 1, "V", "Line 3 to line 1 volts"),
                _f(i, 0x00CE, "v_ll_avg", 1, "V", "Average line to line volts"),
                _f(i, 0x00E0, "i_n", 1, "A", "Neutral current")]
    pts += [_f(i, 0x0046, "freq", 1, "Hz", "Frequency"),
            _f(i, 0x0048, "imp_kwh", 1, "kWh", "Import active energy"),
            _f(i, 0x004A, "exp_kwh", 1, "kWh", "Export active energy"),
            _f(i, 0x004C, "imp_kvarh", 1, "kvarh", "Import reactive energy"),
            _f(i, 0x004E, "exp_kvarh", 1, "kvarh", "Export reactive energy"),
            _f(i, 0x0156, "total_kwh", 1, "kWh", "Total active energy"),
            _f(i, 0x0158, "total_kvarh", 1, "kvarh", "Total reactive energy"),
            _f("hr", 0x000A, "system_type", 1, "", "1=1P2W 2=3P3W 3=3P4W", "rw"),
            _f("hr", 0x0014, "node_address", 1, "", "Modbus node address", "rw"),
            _f("hr", 0x001C, "baud_rate", 1, "", "0=2400 1=4800 2=9600 3=19200 4=38400", "rw")]
    fill = [("ir", 0x0000, 0x004F)] + ([("ir", 0x00C8, 0x00E1)] if three_phase else [])
    return RegisterMap(pts, fill=fill)


class EastronSdmProfile(DeviceProfile):
    def __init__(self, device_id: str, unit_id: int, three_phase: bool) -> None:
        super().__init__(_sdm_map(three_phase))
        self.three = three_phase
        self.unit_id = unit_id
        self.key = "eastron_sdm630" if three_phase else "eastron_sdm120"
        self.label = "Eastron SDM630 Modbus" if three_phase else "Eastron SDM120 Modbus"

    def values(self, rt: MeterRuntime, now: datetime) -> dict:
        rd = rt.reading
        v = {"freq": rd.frequency_hz, "imp_kwh": rd.import_kwh, "exp_kwh": rd.export_kwh,
             "imp_kvarh": rd.import_kvarh, "exp_kvarh": rd.export_kvarh,
             "total_kwh": rd.import_kwh + rd.export_kwh,
             "total_kvarh": rd.import_kvarh + rd.export_kvarh,
             "system_type": {1: 1, 2: 1}.get(rd.phases, 3) if self.three else 1,
             "node_address": self.unit_id, "baud_rate": 2}
        for k, ph in enumerate("123" if self.three else "1"):
            v.update({f"v{ph}": rd.v_ln[k], f"i{ph}": rd.i[k], f"p{ph}": rd.p[k],
                      f"s{ph}": rd.s[k], f"q{ph}": rd.q[k], f"pf{ph}": rd.pf[k]})
        if self.three:
            n = max(1, rd.phases)
            v.update({"v_avg": sum(rd.v_ln) / n, "i_avg": sum(rd.i) / n, "i_sum": sum(rd.i),
                      "p_total": rd.p_total, "s_total": rd.s_total, "q_total": rd.q_total,
                      "pf_total": rd.pf_total, "v12": rd.v_ll[0], "v23": rd.v_ll[1],
                      "v31": rd.v_ll[2], "v_ll_avg": sum(rd.v_ll) / max(1, sum(1 for x in rd.v_ll if x)),
                      "i_n": rd.i_n})
        return v


# ------------------------------------------------------------------ Schneider PM5560
def _pm_map() -> RegisterMap:
    h = "hr"

    def f(doc, name, unit, desc):
        return _f(h, doc - 1, name, 1, unit, f"{desc} (doc {doc})")

    pts = [Point("meter_name", h, 29, "str", description="Meter name (doc 30)", length=20),
           Point("meter_model", h, 49, "str", description="Meter model (doc 50)", length=20),
           Point("serial", h, 129, "u32", description="Serial number (doc 130)"),
           f(3000, "ia", "A", "Current A"), f(3002, "ib", "A", "Current B"),
           f(3004, "ic", "A", "Current C"), f(3006, "in", "A", "Current N"),
           f(3010, "i_avg", "A", "Current avg"),
           f(3020, "vab", "V", "Voltage A-B"), f(3022, "vbc", "V", "Voltage B-C"),
           f(3024, "vca", "V", "Voltage C-A"), f(3026, "vll_avg", "V", "Voltage L-L avg"),
           f(3028, "van", "V", "Voltage A-N"), f(3030, "vbn", "V", "Voltage B-N"),
           f(3032, "vcn", "V", "Voltage C-N"), f(3036, "vln_avg", "V", "Voltage L-N avg"),
           f(3054, "pa", "kW", "Active power A"), f(3056, "pb", "kW", "Active power B"),
           f(3058, "pc", "kW", "Active power C"), f(3060, "p_total", "kW", "Active power total"),
           f(3062, "qa", "kVAR", "Reactive power A"), f(3064, "qb", "kVAR", "Reactive power B"),
           f(3066, "qc", "kVAR", "Reactive power C"), f(3068, "q_total", "kVAR", "Reactive power total"),
           f(3070, "sa", "kVA", "Apparent power A"), f(3072, "sb", "kVA", "Apparent power B"),
           f(3074, "sc", "kVA", "Apparent power C"), f(3076, "s_total", "kVA", "Apparent power total"),
           f(3084, "pf_total", "", "Power factor total (4Q: >1 / <-1 codificado)"),
           f(3110, "freq", "Hz", "Frequency"),
           f(2700, "e_del", "kWh", "Active energy delivered (into load)"),
           f(2702, "e_rec", "kWh", "Active energy received (out of load)"),
           f(2704, "e_del_plus_rec", "kWh", "Active energy delivered + received"),
           f(2706, "e_del_minus_rec", "kWh", "Active energy delivered − received"),
           f(2708, "eq_del", "kVARh", "Reactive energy delivered"),
           f(2710, "eq_rec", "kVARh", "Reactive energy received"),
           Point("e_del_wh", h, 3203, "u64", unit="Wh", description="Active energy delivered INT64 (doc 3204)"),
           Point("e_rec_wh", h, 3207, "u64", unit="Wh", description="Active energy received INT64 (doc 3208)")]
    return RegisterMap(pts, fill=[("hr", 2699, 2711), ("hr", 2999, 3111)])


class SchneiderPm5xxxProfile(DeviceProfile):
    key = "schneider_pm5xxx"
    label = "Schneider PowerLogic PM5500 Modbus"

    def __init__(self, device_id: str, unit_id: int) -> None:
        super().__init__(_pm_map())
        self.sn = int(serial_for("", device_id, 8)) % 4_000_000_000

    def values(self, rt: MeterRuntime, now: datetime) -> dict:
        rd = rt.reading
        n = max(1, rd.phases)
        v = {"meter_name": rt.cfg.name, "meter_model": "PM5560", "serial": self.sn,
             "in": rd.i_n, "i_avg": sum(rd.i) / n, "vab": rd.v_ll[0], "vbc": rd.v_ll[1],
             "vca": rd.v_ll[2], "vll_avg": sum(rd.v_ll) / max(1, sum(1 for x in rd.v_ll if x)),
             "vln_avg": sum(rd.v_ln) / n, "p_total": rd.p_total / 1000,
             "q_total": rd.q_total / 1000, "s_total": rd.s_total / 1000,
             "pf_total": _pf_4q(rd.pf_total, rd.q_total), "freq": rd.frequency_hz,
             "e_del": rd.import_kwh, "e_rec": rd.export_kwh,
             "e_del_plus_rec": rd.import_kwh + rd.export_kwh,
             "e_del_minus_rec": rd.import_kwh - rd.export_kwh,
             "eq_del": rd.import_kvarh, "eq_rec": rd.export_kvarh,
             "e_del_wh": rd.import_kwh * 1000, "e_rec_wh": rd.export_kwh * 1000}
        for k, ph in enumerate("abc"):
            v.update({f"i{ph}": rd.i[k], f"v{ph}n": rd.v_ln[k], f"p{ph}": rd.p[k] / 1000,
                      f"q{ph}": rd.q[k] / 1000, f"s{ph}": rd.s[k] / 1000})
        return v


def _pf_4q(pf: float, q: float) -> float:
    """PM5xxx four-quadrant PF encoding (VERIFICAR): Q1 0..1, Q4 1..2, Q2 −2..−1, Q3 −1..0."""
    mag = abs(pf)
    if pf >= 0:
        return mag if q >= 0 else 2 - mag
    return -mag if q < 0 else -2 + mag
