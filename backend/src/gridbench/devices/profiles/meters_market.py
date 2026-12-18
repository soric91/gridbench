"""More market energy meters, each map taken from the maker's own Modbus document.

- Siemens SENTRON PAC3200 (manual A5E01168664B-04, 02/2008, table 3-6, p. 40-42):
  FC03 and FC04 on the same offsets, float32 in primary units; energies are Double (64-bit)
  in Wh / varh / VAh at 801..840. Modbus TCP port 502 (RTU only with the PAC RS485 module).
- Carlo Gavazzi EM24-DIN E1 (Communication protocol v0 rev 1.2, §2.3.1): FC03 and FC04,
  INT32 with word order LSW→MSW, weights V×10, A×1000, W/VA/var×10, PF×1000 (negative =
  lead/capacitive), Hz×10, kWh/kvarh×10.
- Janitza UMG 96RM (operating manual item 33.03.156, Modbus address list p. 90-91): FC03,
  float32 IEEE 754 big-endian at 19000..19120; energies in Wh / VAh / varh.
"""

from __future__ import annotations

from datetime import datetime

from ...domain.meter import MeterRuntime
from ..registers import Point, RegisterMap
from .base import DeviceProfile


def _both(points: list[Point]) -> list[Point]:
    """Same map answered on holding (FC03) and input (FC04) registers."""
    out = list(points)
    for p in points:
        out.append(Point(f"ir_{p.name}", "ir", p.address, p.dtype, p.gain, p.unit, "r",
                         p.description, p.length, p.little_words, p.verify))
    return out


def _mirror(v: dict) -> dict:
    return v | {f"ir_{k}": x for k, x in v.items()}


def _lag_lead(pf: float, q: float) -> float:
    """|PF| with the sign most meters use: + lag (inductive, Q>0), − lead (capacitive)."""
    return abs(pf) if q >= 0 else -abs(pf)


# ------------------------------------------------------------------ Siemens SENTRON PAC3200
_PAC_FLOATS = [
    (1, "va_n", "V", "Voltage Va-n"), (3, "vb_n", "V", "Voltage Vb-n"),
    (5, "vc_n", "V", "Voltage Vc-n"), (7, "va_b", "V", "Voltage Va-b"),
    (9, "vb_c", "V", "Voltage Vb-c"), (11, "vc_a", "V", "Voltage Vc-a"),
    (13, "ia", "A", "Current a"), (15, "ib", "A", "Current b"), (17, "ic", "A", "Current c"),
    (19, "sa", "VA", "Apparent Power a"), (21, "sb", "VA", "Apparent Power b"),
    (23, "sc", "VA", "Apparent Power c"), (25, "pa", "W", "Active Power a"),
    (27, "pb", "W", "Active Power b"), (29, "pc", "W", "Active Power c"),
    (31, "qa", "var", "Reactive Power a"), (33, "qb", "var", "Reactive Power b"),
    (35, "qc", "var", "Reactive Power c"), (37, "pfa", "", "Power Factor a"),
    (39, "pfb", "", "Power Factor b"), (41, "pfc", "", "Power Factor c"),
    (55, "freq", "Hz", "Frequency"), (57, "v_ln_avg", "V", "Average Voltage Vph-n"),
    (59, "v_ll_avg", "V", "Average Voltage Vph-ph"), (61, "i_avg", "A", "Average Current"),
    (63, "s_total", "VA", "Total Apparent Power"), (65, "p_total", "W", "Total Active Power"),
    (67, "q_total", "var", "Total Reactive Power"), (69, "pf_total", "", "Total Power Factor"),
]
_PAC_ENERGY = [
    (801, "ea_imp_t1", "Wh", "Active Energy Import Tariff 1"),
    (805, "ea_imp_t2", "Wh", "Active Energy Import Tariff 2"),
    (809, "ea_exp_t1", "Wh", "Active Energy Export Tariff 1"),
    (813, "ea_exp_t2", "Wh", "Active Energy Export Tariff 2"),
    (817, "er_imp_t1", "varh", "Reactive Energy Import Tariff 1"),
    (821, "er_imp_t2", "varh", "Reactive Energy Import Tariff 2"),
    (825, "er_exp_t1", "varh", "Reactive Energy Export Tariff 1"),
    (829, "er_exp_t2", "varh", "Reactive Energy Export Tariff 2"),
    (833, "es_t1", "VAh", "Apparent Energy Tariff 1"),
    (837, "es_t2", "VAh", "Apparent Energy Tariff 2"),
]


def _pac_map() -> RegisterMap:
    pts = [Point(n, "hr", a, "f32", 1, u, "r", d) for a, n, u, d in _PAC_FLOATS]
    pts += [Point(n, "hr", a, "f64", 1, u, "r", d) for a, n, u, d in _PAC_ENERGY]
    return RegisterMap(_both(pts), fill=[("hr", 1, 72), ("ir", 1, 72)])


class SiemensPacProfile(DeviceProfile):
    key = "siemens_pac3200"
    label = "Siemens SENTRON PAC3200 Modbus (float / double)"

    def __init__(self, device_id: str, unit_id: int) -> None:
        super().__init__(_pac_map())

    def values(self, rt: MeterRuntime, now: datetime) -> dict:
        rd = rt.reading
        n = max(1, rd.phases)
        live_ll = max(1, sum(1 for x in rd.v_ll if x))
        # tariff 2 only counts when switched by digital input / command: all energy in tariff 1
        v = {"freq": rd.frequency_hz, "v_ln_avg": sum(rd.v_ln) / n,
             "v_ll_avg": sum(rd.v_ll) / live_ll, "i_avg": sum(rd.i) / n,
             "s_total": rd.s_total, "p_total": rd.p_total, "q_total": rd.q_total,
             "pf_total": abs(rd.pf_total),
             "va_b": rd.v_ll[0], "vb_c": rd.v_ll[1], "vc_a": rd.v_ll[2],
             "ea_imp_t1": rd.import_kwh * 1000, "ea_imp_t2": 0.0,
             "ea_exp_t1": rd.export_kwh * 1000, "ea_exp_t2": 0.0,
             "er_imp_t1": rd.import_kvarh * 1000, "er_imp_t2": 0.0,
             "er_exp_t1": rd.export_kvarh * 1000, "er_exp_t2": 0.0,
             "es_t1": (rd.import_kwh + rd.export_kwh) * 1000, "es_t2": 0.0}
        for k, ph in enumerate("abc"):
            v.update({f"v{ph}_n": rd.v_ln[k], f"i{ph}": rd.i[k], f"s{ph}": rd.s[k],
                      f"p{ph}": rd.p[k], f"q{ph}": rd.q[k], f"pf{ph}": abs(rd.pf[k])})
        return _mirror(v)


# ------------------------------------------------------------------ Carlo Gavazzi EM24
def _i32(addr: int, name: str, gain: float, unit: str, desc: str) -> Point:
    return Point(name, "hr", addr, "i32", gain, unit, "r", desc, 0, True)


def _i16(addr: int, name: str, gain: float, unit: str, desc: str, dtype="i16") -> Point:
    return Point(name, "hr", addr, dtype, gain, unit, "r", desc)


def _em24_map() -> RegisterMap:
    pts = []
    for k, ph in enumerate("123"):
        pts += [_i32(0x0000 + 2 * k, f"v{ph}n", 10, "V", f"V L{ph}-N (Volt×10)"),
                _i32(0x000C + 2 * k, f"a{ph}", 1000, "A", f"A L{ph} (Ampere×1000)"),
                _i32(0x0012 + 2 * k, f"w{ph}", 10, "W", f"W L{ph} (Watt×10)"),
                _i32(0x0018 + 2 * k, f"va{ph}", 10, "VA", f"VA L{ph} (VA×10)"),
                _i32(0x001E + 2 * k, f"var{ph}", 10, "var", f"VAR L{ph} (var×10)"),
                _i16(0x002E + k, f"pf{ph}", 1000, "", f"PF L{ph} (×1000, − = lead)")]
    pts += [_i32(0x0006, "v12", 10, "V", "V L1-L2 (Volt×10)"),
            _i32(0x0008, "v23", 10, "V", "V L2-L3 (Volt×10)"),
            _i32(0x000A, "v31", 10, "V", "V L3-L1 (Volt×10)"),
            _i32(0x0024, "v_ln_sys", 10, "V", "V L-N sys (Volt×10)"),
            _i32(0x0026, "v_ll_sys", 10, "V", "V L-L sys (Volt×10)"),
            _i32(0x0028, "w_sys", 10, "W", "W sys (Watt×10)"),
            _i32(0x002A, "va_sys", 10, "VA", "VA sys (VA×10)"),
            _i32(0x002C, "var_sys", 10, "var", "VAR sys (var×10)"),
            _i16(0x0031, "pf_sys", 1000, "", "PF sys (×1000)"),
            _i16(0x0032, "phase_seq", 1, "", "Phase sequence (0 = L1-L2-L3, −1 = L1-L3-L2)"),
            _i16(0x0033, "hz", 10, "Hz", "Hz (×10)", "u16"),
            _i32(0x0034, "kwh_imp", 10, "kWh", "kWh(+) TOT (kWh×10)"),
            _i32(0x0036, "kvarh_imp", 10, "kvarh", "kvarh(+) TOT (kvarh×10)"),
            _i32(0x004E, "kwh_exp", 10, "kWh", "kWh(−) TOT (kWh×10)"),
            _i32(0x0050, "kvarh_exp", 10, "kvarh", "kvarh(−) TOT (kvarh×10)")]
    return RegisterMap(_both(pts), fill=[("hr", 0x0000, 0x0051), ("ir", 0x0000, 0x0051)])


class GavazziEm24Profile(DeviceProfile):
    key = "gavazzi_em24"
    label = "Carlo Gavazzi EM24 Modbus (INT32 LSW primero)"

    def __init__(self, device_id: str, unit_id: int) -> None:
        super().__init__(_em24_map())

    def values(self, rt: MeterRuntime, now: datetime) -> dict:
        rd = rt.reading
        n = max(1, rd.phases)
        live_ll = max(1, sum(1 for x in rd.v_ll if x))
        v = {"v12": rd.v_ll[0], "v23": rd.v_ll[1], "v31": rd.v_ll[2],
             "v_ln_sys": sum(rd.v_ln) / n, "v_ll_sys": sum(rd.v_ll) / live_ll,
             "w_sys": rd.p_total, "va_sys": rd.s_total, "var_sys": rd.q_total,
             "pf_sys": _lag_lead(rd.pf_total, rd.q_total), "phase_seq": 0,
             "hz": rd.frequency_hz, "kwh_imp": rd.import_kwh, "kvarh_imp": rd.import_kvarh,
             "kwh_exp": rd.export_kwh, "kvarh_exp": rd.export_kvarh}
        for k, ph in enumerate("123"):
            v.update({f"v{ph}n": rd.v_ln[k], f"a{ph}": rd.i[k], f"w{ph}": rd.p[k],
                      f"va{ph}": rd.s[k], f"var{ph}": rd.q[k],
                      f"pf{ph}": _lag_lead(rd.pf[k], rd.q[k])})
        return _mirror(v)


# ------------------------------------------------------------------ Janitza UMG 96RM
_UMG = [
    (19000, "u1", "V", "Voltage L1-N"), (19002, "u2", "V", "Voltage L2-N"),
    (19004, "u3", "V", "Voltage L3-N"), (19006, "u12", "V", "Voltage L1-L2"),
    (19008, "u23", "V", "Voltage L2-L3"), (19010, "u31", "V", "Voltage L3-L1"),
    (19012, "i1", "A", "Current, L1"), (19014, "i2", "A", "Current, L2"),
    (19016, "i3", "A", "Current, L3"), (19018, "i_sum", "A", "Vector sum; IN=I1+I2+I3"),
    (19020, "p1", "W", "Real power L1"), (19022, "p2", "W", "Real power L2"),
    (19024, "p3", "W", "Real power L3"), (19026, "p_sum", "W", "Sum; Psum3=P1+P2+P3"),
    (19028, "s1", "VA", "Apparent power S L1"), (19030, "s2", "VA", "Apparent power S L2"),
    (19032, "s3", "VA", "Apparent power S L3"), (19034, "s_sum", "VA", "Sum; Ssum3=S1+S2+S3"),
    (19036, "q1", "var", "Fund. reactive power Q L1"),
    (19038, "q2", "var", "Fund. reactive power Q L2"),
    (19040, "q3", "var", "Fund. reactive power Q L3"),
    (19042, "q_sum", "var", "Sum; Qsum3=Q1+Q2+Q3"),
    (19044, "cos1", "", "Fund. power factor CosPhi L1"),
    (19046, "cos2", "", "Fund. power factor CosPhi L2"),
    (19048, "cos3", "", "Fund. power factor CosPhi L3"),
    (19050, "freq", "Hz", "Measured frequency"),
    (19052, "rotation", "", "Rotation field; 1=right, 0=none, -1=left"),
    (19054, "wh1", "Wh", "Real energy L1"), (19056, "wh2", "Wh", "Real energy L2"),
    (19058, "wh3", "Wh", "Real energy L3"), (19060, "wh_sum", "Wh", "Real energy L1..L3"),
    (19062, "wh1_cons", "Wh", "Real energy L1, consumed"),
    (19064, "wh2_cons", "Wh", "Real energy L2, consumed"),
    (19066, "wh3_cons", "Wh", "Real energy L3, consumed"),
    (19068, "wh_cons", "Wh", "Real energy L1..L3, consumed, rate 1"),
    (19070, "wh1_del", "Wh", "Real energy L1, delivered"),
    (19072, "wh2_del", "Wh", "Real energy L2, delivered"),
    (19074, "wh3_del", "Wh", "Real energy L3, delivered"),
    (19076, "wh_del", "Wh", "Real energy L1..L3, delivered"),
    (19084, "vah_sum", "VAh", "Apparent energy L1..L3"),
    (19092, "varh_sum", "varh", "Reactive energy L1..L3"),
    (19100, "varh_ind", "varh", "Reactive energy L1..L3, ind."),
    (19108, "varh_cap", "varh", "Reactive energy L1..L3, cap."),
]


def _umg_map() -> RegisterMap:
    pts = [Point(n, "hr", a, "f32", 1, u, "r", d) for a, n, u, d in _UMG]
    return RegisterMap(pts, fill=[("hr", 19000, 19121)])


class JanitzaUmgProfile(DeviceProfile):
    key = "janitza_umg96rm"
    label = "Janitza UMG 96RM Modbus (float 19000…)"

    def __init__(self, device_id: str, unit_id: int) -> None:
        super().__init__(_umg_map())

    def values(self, rt: MeterRuntime, now: datetime) -> dict:
        rd = rt.reading
        n = max(1, rd.phases)
        imp, exp = rd.import_kwh * 1000, rd.export_kwh * 1000
        v = {"u12": rd.v_ll[0], "u23": rd.v_ll[1], "u31": rd.v_ll[2], "i_sum": rd.i_n,
             "p_sum": rd.p_total, "s_sum": rd.s_total, "q_sum": rd.q_total,
             "freq": rd.frequency_hz, "rotation": 1.0 if rd.phases == 3 else 0.0,
             "wh_sum": imp - exp, "wh_cons": imp, "wh_del": exp,
             "vah_sum": imp + exp, "varh_sum": (rd.import_kvarh - rd.export_kvarh) * 1000,
             "varh_ind": rd.import_kvarh * 1000, "varh_cap": rd.export_kvarh * 1000}
        for k in range(3):
            ph = k + 1
            live = k < rd.phases
            v.update({f"u{ph}": rd.v_ln[k], f"i{ph}": rd.i[k], f"p{ph}": rd.p[k],
                      f"s{ph}": rd.s[k], f"q{ph}": rd.q[k], f"cos{ph}": rd.pf[k],
                      f"wh{ph}": (imp - exp) / n if live else 0.0,
                      f"wh{ph}_cons": imp / n if live else 0.0,
                      f"wh{ph}_del": exp / n if live else 0.0})
        return v
