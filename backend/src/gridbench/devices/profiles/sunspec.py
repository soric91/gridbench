"""SunSpec (Fronius, SMA): 'SunS' at 40000 + model chain 1, 101/103, 120, 123, 160, end.

Integer + scale-factor models. Scale factors are chosen from the inverter rating so
int16 values never overflow (like real devices). Model 123 controls are live:
WMaxLimPct/WMaxLim_Ena limit power, RvrtTms reverts the limit (fail-safe),
Conn=0 disconnects, OutPFSet/OutPFSet_Ena sets the power factor.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from ...domain.inverter import Fault, InverterRuntime, InvState
from ..catalog import InverterSpec
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected, serial_for

BASE = 40000
ST = {
    InvState.STANDBY_NO_IRRADIANCE: 2, InvState.GRID_CHECK: 8, InvState.STARTING: 3,
    InvState.RUNNING: 4, InvState.LIMITED: 5, InvState.DERATING_TEMP: 5,
    InvState.FAULT: 7, InvState.SHUTDOWN_CMD: 1,
}
EVT1 = {
    Fault.DC_OVERVOLTAGE: 1, Fault.GRID_LOSS: 4, Fault.GRID_OVERFREQ: 8,
    Fault.GRID_UNDERFREQ: 9, Fault.GRID_OVERVOLTAGE: 10, Fault.GRID_UNDERVOLTAGE: 11,
    Fault.LOW_INSULATION: 0, Fault.WIRING: 4,
}
CONTROL_FIELDS = ["Conn_WinTms", "Conn_RvrtTms", "Conn", "WMaxLimPct", "WMaxLimPct_WinTms",
                  "WMaxLimPct_RvrtTms", "WMaxLimPct_RmpTms", "WMaxLim_Ena", "OutPFSet",
                  "OutPFSet_WinTms", "OutPFSet_RvrtTms", "OutPFSet_RmpTms", "OutPFSet_Ena",
                  "VArWMaxPct", "VArMaxPct", "VArAvalPct", "VArPct_WinTms", "VArPct_RvrtTms",
                  "VArPct_RmpTms", "VArPct_Mod", "VArPct_Ena"]


def _sf_for(max_value: float) -> int:
    sf = -2
    while max_value / 10 ** sf > 32000:
        sf += 1
    return sf


class _Builder:
    def __init__(self) -> None:
        self.addr = BASE
        self.points: list[Point] = []

    def add(self, name, dtype, gain=1.0, unit="", access="r", desc="", length=0):
        self.points.append(Point(name, "hr", self.addr, dtype, gain, unit, access, desc, length))
        self.addr += length if dtype == "str" else (2 if dtype in ("u32", "i32") else 1)

    def header(self, prefix: str, model_id: int, length: int) -> None:
        self.add(f"{prefix}.ID", "u16", desc=f"Model {model_id} ID")
        self.add(f"{prefix}.L", "u16", desc=f"Model {model_id} length ({length})")


class SunSpecProfile(DeviceProfile):
    key = "sunspec"
    label = "SunSpec Modbus (int + SF) — modelos 1/101-103/120/123/160"

    def __init__(self, spec: InverterSpec, device_id: str) -> None:
        self.spec = spec
        self.sn = serial_for("3", device_id, 10)
        self.inv_model = 103 if spec.ac_phases == 3 else 101
        self.n_mppt = min(spec.mppt_count, 4)
        imax = spec.max_kva * 1000 / (spec.ac_nominal_v * (math.sqrt(3) if spec.ac_phases == 3 else 1))
        self.sf = {"A": _sf_for(imax * 1.3), "V": -1, "W": _sf_for(spec.max_kva * 1300),
                   "Hz": -2, "PF": -2, "WH": 0, "DCA": _sf_for(spec.max_input_current_a * spec.mppt_count * 1.3),
                   "DCV": -1, "Tmp": -1, "WMaxLimPct": -2, "OutPFSet": -3, "VArPct": 0}
        self.ctrl = {f: 0 for f in CONTROL_FIELDS}
        self.ctrl.update(Conn=1, WMaxLimPct=100, OutPFSet=1.0, VArWMaxPct=100, VArMaxPct=100,
                         VArAvalPct=100)
        super().__init__(self._build())

    def _g(self, key: str) -> float:
        return 10 ** -self.sf[key]

    def _build(self) -> RegisterMap:
        b = _Builder()
        b.add("SunS", "u32", desc="SunSpec marker 0x53756E53")
        b.header("m1", 1, 66)
        for name, n in (("Mn", 16), ("Md", 16), ("Opt", 8), ("Vr", 8), ("SN", 16)):
            b.add(f"m1.{name}", "str", length=n, desc=f"Common {name}")
        b.add("m1.DA", "u16", access="rw", desc="Device address")
        b.add("m1.Pad", "u16")
        m = self.inv_model
        b.header("inv", m, 50)
        g = self._g
        for name, dt, key, unit in (("A", "u16", "A", "A"), ("AphA", "u16", "A", "A"),
                                    ("AphB", "u16", "A", "A"), ("AphC", "u16", "A", "A")):
            b.add(f"inv.{name}", dt, g(key), unit, desc=f"{name}")
        b.add("inv.A_SF", "i16", desc="Current scale factor")
        for name in ("PPVphAB", "PPVphBC", "PPVphCA", "PhVphA", "PhVphB", "PhVphC"):
            b.add(f"inv.{name}", "u16", g("V"), "V", desc=name)
        b.add("inv.V_SF", "i16")
        for name, key, unit, dt in (("W", "W", "W", "i16"), ("Hz", "Hz", "Hz", "u16"),
                                    ("VA", "W", "VA", "i16"), ("VAr", "W", "var", "i16"),
                                    ("PF", "PF", "%", "i16")):
            b.add(f"inv.{name}", dt, g(key), unit, desc=name)
            b.add(f"inv.{name}_SF", "i16")
        b.add("inv.WH", "u32", g("WH"), "Wh", desc="AC lifetime energy (acc32)")
        b.add("inv.WH_SF", "i16")
        for name, key, unit, dt in (("DCA", "DCA", "A", "u16"), ("DCV", "DCV", "V", "u16"),
                                    ("DCW", "W", "W", "i16")):
            b.add(f"inv.{name}", dt, g(key), unit, desc=name)
            b.add(f"inv.{name}_SF", "i16")
        for name in ("TmpCab", "TmpSnk", "TmpTrns", "TmpOt"):
            b.add(f"inv.{name}", "i16", g("Tmp"), "°C", desc=name)
        b.add("inv.Tmp_SF", "i16")
        b.add("inv.St", "u16", desc="1 OFF 2 SLEEPING 3 STARTING 4 MPPT 5 THROTTLED 7 FAULT 8 STANDBY")
        b.add("inv.StVnd", "u16", desc="Vendor state")
        b.add("inv.Evt1", "u32", desc="Event bitfield 1")
        b.add("inv.Evt2", "u32")
        for k in range(1, 5):
            b.add(f"inv.EvtVnd{k}", "u32")
        b.header("m120", 120, 26)
        for name in ("DERTyp", "WRtg", "WRtg_SF", "VARtg", "VARtg_SF", "VArRtgQ1", "VArRtgQ2",
                     "VArRtgQ3", "VArRtgQ4", "VArRtg_SF", "ARtg", "ARtg_SF", "PFRtgQ1",
                     "PFRtgQ2", "PFRtgQ3", "PFRtgQ4", "PFRtg_SF", "WHRtg", "WHRtg_SF",
                     "AhrRtg", "AhrRtg_SF", "MaxChaRte", "MaxChaRte_SF", "MaxDisChaRte",
                     "MaxDisChaRte_SF", "Pad"):
            b.add(f"m120.{name}", "i16" if name.endswith("_SF") or name.startswith("PF") else "u16")
        b.header("m123", 123, 24)
        for name in CONTROL_FIELDS:
            gain = {"WMaxLimPct": g("WMaxLimPct"), "OutPFSet": g("OutPFSet")}.get(name, 1.0)
            dt = "i16" if name in ("OutPFSet", "VArWMaxPct", "VArMaxPct", "VArAvalPct") else "u16"
            b.add(f"m123.{name}", dt, gain, access="rw", desc=f"Immediate control {name}")
        for name in ("WMaxLimPct_SF", "OutPFSet_SF", "VArPct_SF"):
            b.add(f"m123.{name}", "i16")
        n = self.n_mppt
        b.header("m160", 160, 8 + 20 * n)
        for name in ("DCA_SF", "DCV_SF", "DCW_SF", "DCWH_SF"):
            b.add(f"m160.{name}", "i16")
        b.add("m160.Evt", "u32")
        b.add("m160.N", "u16")
        b.add("m160.TmsPer", "u16")
        for k in range(1, n + 1):
            p = f"m160.{k}"
            b.add(f"{p}.ID", "u16")
            b.add(f"{p}.IDStr", "str", length=8)
            b.add(f"{p}.DCA", "u16", g("DCA"), "A", desc=f"MPPT {k} current")
            b.add(f"{p}.DCV", "u16", g("DCV"), "V", desc=f"MPPT {k} voltage")
            b.add(f"{p}.DCW", "u16", g("W"), "W", desc=f"MPPT {k} power")
            b.add(f"{p}.DCWH", "u32", desc="MPPT energy (acc32)")
            b.add(f"{p}.Tms", "u32")
            b.add(f"{p}.Tmp", "i16", g("Tmp"), "°C")
            b.add(f"{p}.DCSt", "u16")
            b.add(f"{p}.DCEvt", "u32")
        b.add("end.ID", "u16", desc="End marker 0xFFFF")
        b.add("end.L", "u16")
        return RegisterMap(b.points)

    def values(self, rt: InverterRuntime, now: datetime) -> dict:
        rd, spec, sf = rt.reading, self.spec, self.sf
        brand = spec.brand
        v: dict = {"SunS": 0x53756E53, "m1.ID": 1, "m1.L": 66, "m1.Mn": brand, "m1.Md": spec.model,
                   "m1.Opt": "", "m1.Vr": "1.28.7-1" if brand == "Fronius" else "4.01.15.R",
                   "m1.SN": self.sn, "m1.DA": rt.cfg.transport.unit_id, "m1.Pad": 0x8000,
                   "inv.ID": self.inv_model, "inv.L": 50}
        three = spec.ac_phases == 3 and len(rd.v_ac) == 3
        amps = rd.i_ac + [0.0] * (3 - len(rd.i_ac))
        v.update({"inv.A": sum(amps),
                  "inv.AphA": amps[0], "inv.AphB": amps[1] if three else None,
                  "inv.AphC": amps[2] if three else None, "inv.A_SF": sf["A"]})
        if three:
            v.update({"inv.PPVphAB": rd.v_ac[0], "inv.PPVphBC": rd.v_ac[1], "inv.PPVphCA": rd.v_ac[2],
                      "inv.PhVphA": rd.v_ln[0], "inv.PhVphB": rd.v_ln[1], "inv.PhVphC": rd.v_ln[2]})
        else:
            v0 = rd.v_ac[0] if rd.v_ac else 0.0
            v.update({"inv.PPVphAB": v0, "inv.PPVphBC": None, "inv.PPVphCA": None,
                      "inv.PhVphA": v0, "inv.PhVphB": None, "inv.PhVphC": None})
        v.update({"inv.V_SF": sf["V"], "inv.W": rd.ac_power_w, "inv.W_SF": sf["W"],
                  "inv.Hz": rd.frequency_hz, "inv.Hz_SF": sf["Hz"], "inv.VA": rd.apparent_va,
                  "inv.VA_SF": sf["W"], "inv.VAr": rd.reactive_var, "inv.VAr_SF": sf["W"],
                  "inv.PF": rd.power_factor * 100, "inv.PF_SF": sf["PF"],
                  "inv.WH": rd.total_kwh * 1000, "inv.WH_SF": sf["WH"],
                  "inv.DCA": sum(m.current for m in rd.mppt), "inv.DCA_SF": sf["DCA"],
                  "inv.DCV": max((m.voltage for m in rd.mppt), default=0.0), "inv.DCV_SF": sf["DCV"],
                  "inv.DCW": rd.dc_power_w, "inv.DCW_SF": sf["W"],
                  "inv.TmpCab": rd.temperature_c, "inv.TmpSnk": rd.temperature_c + 6,
                  "inv.TmpTrns": None, "inv.TmpOt": None, "inv.Tmp_SF": sf["Tmp"],
                  "inv.St": ST[rd.state], "inv.StVnd": ST[rd.state],
                  "inv.Evt1": sum(1 << EVT1[f] for f in {f for f in rd.faults if f in EVT1}
                                  ) | ((1 << 6) if rd.state == InvState.SHUTDOWN_CMD else 0),
                  "inv.Evt2": 0, "inv.EvtVnd1": 0, "inv.EvtVnd2": 0, "inv.EvtVnd3": 0,
                  "inv.EvtVnd4": 0})
        v.update(self._nameplate())
        v.update(self._controls(rt, now))
        v.update(self._mppt(rt))
        v.update({"end.ID": 0xFFFF, "end.L": 0})
        return v

    def _nameplate(self) -> dict:
        s, sf = self.spec, self.sf
        g = lambda key, x: x / 10 ** sf[key]  # noqa: E731 - raw value with SF
        imax = s.max_kva * 1000 / (s.ac_nominal_v * (math.sqrt(3) if s.ac_phases == 3 else 1))
        return {"m120.ID": 120, "m120.L": 26, "m120.DERTyp": 4,
                "m120.WRtg": g("W", s.max_kw * 1000), "m120.WRtg_SF": sf["W"],
                "m120.VARtg": g("W", s.max_kva * 1000), "m120.VARtg_SF": sf["W"],
                "m120.VArRtgQ1": g("W", s.max_kva * 600), "m120.VArRtgQ2": 0, "m120.VArRtgQ3": 0,
                "m120.VArRtgQ4": g("W", s.max_kva * 600), "m120.VArRtg_SF": sf["W"],
                "m120.ARtg": g("A", imax), "m120.ARtg_SF": sf["A"],
                "m120.PFRtgQ1": -80, "m120.PFRtgQ2": 0, "m120.PFRtgQ3": 0, "m120.PFRtgQ4": 80,
                "m120.PFRtg_SF": -2, "m120.WHRtg": None, "m120.WHRtg_SF": None,
                "m120.AhrRtg": None, "m120.AhrRtg_SF": None, "m120.MaxChaRte": None,
                "m120.MaxChaRte_SF": None, "m120.MaxDisChaRte": None,
                "m120.MaxDisChaRte_SF": None, "m120.Pad": 0x8000}

    def _controls(self, rt: InverterRuntime, now: datetime) -> dict:
        c = self.ctrl
        if c["WMaxLim_Ena"] and rt.cmd.limit_revert_at is None and rt.cmd.limit_pct >= 100 \
                and c["WMaxLimPct_RvrtTms"]:
            c["WMaxLim_Ena"] = 0  # limit reverted by timeout
        if rt.cmd.q_revert_at is None and rt.cmd.q_pct is None and rt.cmd.pf_setpoint == 1.0:
            if c["OutPFSet_Ena"] and c["OutPFSet_RvrtTms"]:
                c["OutPFSet_Ena"] = 0  # PF reverted by timeout
            if c["VArPct_Ena"] and c["VArPct_RvrtTms"]:
                c["VArPct_Ena"] = 0    # VAr % reverted by timeout
        out = {"m123.ID": 123, "m123.L": 24}
        out.update({f"m123.{k}": c[k] for k in CONTROL_FIELDS})
        out.update({"m123.WMaxLimPct_SF": self.sf["WMaxLimPct"],
                    "m123.OutPFSet_SF": self.sf["OutPFSet"], "m123.VArPct_SF": self.sf["VArPct"]})
        return out

    def _mppt(self, rt: InverterRuntime) -> dict:
        n, sf = self.n_mppt, self.sf
        out = {"m160.ID": 160, "m160.L": 8 + 20 * n, "m160.DCA_SF": sf["DCA"],
               "m160.DCV_SF": sf["DCV"], "m160.DCW_SF": sf["W"], "m160.DCWH_SF": 0,
               "m160.Evt": 0, "m160.N": n, "m160.TmsPer": 0}
        for k in range(1, n + 1):
            m = rt.reading.mppt[k - 1] if k - 1 < len(rt.reading.mppt) else None
            p = f"m160.{k}"
            out.update({f"{p}.ID": k, f"{p}.IDStr": f"MPPT{k}",
                        f"{p}.DCA": m.current if m else 0, f"{p}.DCV": m.voltage if m else 0,
                        f"{p}.DCW": m.power if m else 0, f"{p}.DCWH": None, f"{p}.Tms": 0,
                        f"{p}.Tmp": rt.reading.temperature_c,
                        f"{p}.DCSt": 4 if m and m.power > 0 else 2, f"{p}.DCEvt": 0})
        return out

    def on_write(self, point: Point, value: float, rt: InverterRuntime, now: datetime) -> None:
        field = point.name.split(".", 1)[1] if point.name.startswith("m123.") else None
        if field is None:
            return
        c, cmd = self.ctrl, rt.cmd
        if field == "WMaxLimPct" and not 0 <= value <= 100:
            raise WriteRejected("0..100 %")
        if field == "OutPFSet" and not 0.8 <= abs(value) <= 1:
            raise WriteRejected("|PF| 0.8..1")
        if field in ("VArWMaxPct", "VArMaxPct", "VArAvalPct") and not -100 <= value <= 100:
            raise WriteRejected("±100 %")
        if field == "VArPct_Mod" and int(value) not in (0, 1, 2, 3):
            raise WriteRejected("0..3")
        c[field] = value
        if field == "Conn":
            cmd.on = int(value) == 1
        if field in ("WMaxLimPct", "WMaxLim_Ena", "WMaxLimPct_RvrtTms"):
            enabled = int(c["WMaxLim_Ena"]) == 1
            cmd.limit_pct = float(c["WMaxLimPct"]) if enabled else 100.0
            rv = c["WMaxLimPct_RvrtTms"]
            cmd.limit_revert_at = now + timedelta(seconds=rv) if enabled and rv else None
        if field in ("OutPFSet", "OutPFSet_Ena", "OutPFSet_RvrtTms"):
            enabled = int(c["OutPFSet_Ena"]) == 1
            cmd.pf_setpoint = float(c["OutPFSet"]) if enabled else 1.0
            if enabled:
                cmd.q_pct = None          # PF mode replaces a VAr percentage
            rv = c["OutPFSet_RvrtTms"]
            cmd.q_revert_at = now + timedelta(seconds=rv) if enabled and rv else None
        if field.startswith("VAr"):
            self._var_pct(cmd, now)

    def _var_pct(self, cmd, now: datetime) -> None:
        """Model 123 VArPct: % of WMax (Mod 1), VArMax (Mod 2) or available VAr (Mod 3).
        Mod 3 is approximated with VArMax (VERIFICAR: depends on the operating point)."""
        c = self.ctrl
        mod, enabled = int(c["VArPct_Mod"]), int(c["VArPct_Ena"]) == 1
        if not enabled or mod not in (1, 2, 3):
            cmd.q_pct = None
            return
        var_max = self.spec.max_kva * 0.6            # VArRtgQ1 published in model 120
        base, pct = {1: (self.spec.max_kw, c["VArWMaxPct"]), 2: (var_max, c["VArMaxPct"]),
                     3: (var_max, c["VArAvalPct"])}[mod]
        if not -100 <= pct <= 100:
            raise WriteRejected("±100 %")
        cmd.q_pct = base * pct / 100 / self.spec.max_kva * 100
        rv = c["VArPct_RvrtTms"]
        cmd.q_revert_at = now + timedelta(seconds=rv) if rv else None
