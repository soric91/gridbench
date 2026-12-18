"""SunSpec BESS (generic, illustrative): 'SunS' at 40000 + models 1, 701, 713, 802, 704.

Integer + scale-factor models like sunspec.py (value = raw × 10^SF). Layout is ILLUSTRATIVE
(field order follows the SunSpec names as remembered): VERIFICAR against the SunSpec model
definitions (701 DER AC measurement, 713 DER storage capacity, 802 battery base model, 704 DER
AC controls) before using it against a real master.

Sign: W > 0 = discharge, W < 0 = charge (SunSpec DER convention: generation positive).
Controls (model 704-like, all writable):
  Conn      1 connect / 0 disconnect (start / stop the PCS)
  WSetEna   1 = follow WSet (manual), 0 = setpoint 0
  WSetMod   1 = WSet in W, 2 = WSetPct in % of rated
  WSet      i32 W, + discharge / − charge, |WSet| <= WRtg else exception 03
  WSetPct   i16 % of rated power
  AutoEna   vendor: 1 = automatic mode (PV self-consumption / peak shaving)
"""

from __future__ import annotations

from datetime import datetime

from ...domain.battery import BatteryRuntime, BessFault, BessMode, BessState
from ..catalog import BessSpec
from ..registers import Point, RegisterMap
from .base import DeviceProfile, WriteRejected, serial_for
from .bess_common import alarm_bits, apply_setpoint, is_connected, set_mode
from .sunspec import _Builder, _sf_for

M802_LEN, M713_LEN, M701_LEN, M704_LEN = 62, 9, 21, 9

# 802 State: 1 DISCONNECTED 2 INITIALIZING 3 CONNECTED 4 STANDBY 5 SOC_PROTECTION 6 FAULT
# 701 St: 0 off 2 starting 3 running 6 fault 7 standby
EVT1 = {BessFault.OVER_TEMP: 1, BessFault.SOC_LOW: 13, BessFault.SOC_HIGH: 15,
        BessFault.LOW_INSULATION: 22, BessFault.PCS_FAULT: 25, BessFault.GRID_FAULT: 25}
ALRM_701 = {BessFault.LOW_INSULATION: 0, BessFault.GRID_FAULT: 5, BessFault.OVER_TEMP: 7,
            BessFault.PCS_FAULT: 9, BessFault.SOC_HIGH: 10, BessFault.SOC_LOW: 11}
TYP_LITHIUM_ION = 4


class SunSpecBessProfile(DeviceProfile):
    key = "sunspec_bess"
    label = "SunSpec BESS (ilustrativo) — modelos 1/701/713/802/704"

    def __init__(self, spec: BessSpec, device_id: str) -> None:
        self.spec = spec
        self.sn = serial_for("5", device_id, 10)
        energy, power = spec.energy_kwh, spec.power_kw
        v_max = spec.cells_series * 3.65
        self.sf = {"W": _sf_for(power * 1000 * 1.3), "WH": _sf_for(energy * 1000),
                   "AH": _sf_for(energy * 1000 / (spec.cells_series * 3.2) * 1.3),
                   "A": _sf_for(power * 1000 / (spec.cells_series * 2.9) * 1.3),
                   "V": -1, "CV": -3, "T": -1, "PCT": -2, "PF": -3, "HZ": -2, "VLL": -1}
        self.ctrl = {"WSetEna": 0, "WSetMod": 1, "WSet": 0.0, "WSetPct": 0.0}
        self.v_max = v_max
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
        self._m701(b)
        self._m713(b)
        self._m802(b)
        self._m704(b)
        b.add("end.ID", "u16", desc="End marker 0xFFFF")
        b.add("end.L", "u16")
        return RegisterMap(b.points)

    def _m701(self, b: _Builder) -> None:
        g = self._g
        b.header("m701", 701, M701_LEN)
        b.add("m701.St", "u16", desc="Operating state 0 off 2 starting 3 running 6 fault 7 standby")
        b.add("m701.ConnSt", "u16", desc="1 connected to the grid")
        b.add("m701.Alrm", "u32", desc="Alarm bitfield (ilustrativo)")
        for name, unit in (("W", "W"), ("VA", "VA"), ("Var", "var")):
            b.add(f"m701.{name}", "i32", g("W"), unit, desc=f"AC {name}, + discharge")
        b.add("m701.PF", "i16", g("PF"), desc="Power factor")
        b.add("m701.A", "u16", g("A"), "A", desc="AC current")
        b.add("m701.LLV", "u16", g("VLL"), "V", desc="AC line voltage")
        b.add("m701.Hz", "u16", g("HZ"), "Hz", desc="Frequency")
        for name in ("W_SF", "VA_SF", "Var_SF", "PF_SF", "A_SF", "V_SF", "Hz_SF"):
            b.add(f"m701.{name}", "i16", desc=f"{name}")

    def _m713(self, b: _Builder) -> None:
        g = self._g
        b.header("m713", 713, M713_LEN)
        b.add("m713.WHRtg", "u16", g("WH"), "Wh", desc="Nameplate energy")
        b.add("m713.WHAvail", "u16", g("WH"), "Wh", desc="Available (dischargeable) energy")
        b.add("m713.SoC", "u16", g("PCT"), "%", desc="State of charge")
        b.add("m713.SoH", "u16", g("PCT"), "%", desc="State of health")
        b.add("m713.Sta", "u16", desc="Storage status 0 ok 1 warning 2 alarm")
        for name in ("WHRtg_SF", "WHAvail_SF", "SoC_SF", "SoH_SF"):
            b.add(f"m713.{name}", "i16", desc=name)

    def _m802(self, b: _Builder) -> None:
        g = self._g
        b.header("m802", 802, M802_LEN)
        add = b.add
        add("m802.AHRtg", "u16", g("AH"), "Ah", desc="Nameplate charge capacity")
        add("m802.WHRtg", "u16", g("WH"), "Wh", desc="Nameplate energy capacity")
        add("m802.WChaRteMax", "u16", g("W"), "W", desc="Max charge power")
        add("m802.WDisChaRteMax", "u16", g("W"), "W", desc="Max discharge power")
        add("m802.DisChaRte", "u16", g("PCT"), "%/day", desc="Self-discharge rate")
        add("m802.SoC", "u16", g("PCT"), "%", desc="State of charge")
        add("m802.SoH", "u16", g("PCT"), "%", desc="State of health")
        add("m802.NCyc", "u32", desc="Equivalent full cycles")
        add("m802.Typ", "u16", desc="4 = lithium-ion")
        add("m802.State", "u16", desc="1 disconnected 2 initializing 3 connected 4 standby "
                                     "5 SOC protection 6 fault")
        add("m802.StateVnd", "u16", desc="Vendor state = BessState index")
        add("m802.WarrDt", "u32", desc="Warranty date")
        for name in ("Evt1", "Evt2", "EvtVnd1", "EvtVnd2"):
            add(f"m802.{name}", "u32", desc=f"Event bitfield {name}")
        add("m802.V", "u16", g("V"), "V", desc="DC pack voltage")
        add("m802.VMax", "u16", g("V"), "V", desc="Max pack voltage (charge limit)")
        add("m802.VMin", "u16", g("V"), "V", desc="Min pack voltage (discharge limit)")
        for name in ("CellVMax", "CellVMaxStr", "CellVMaxMod", "CellVMin", "CellVMinStr",
                     "CellVMinMod", "CellVAvg"):
            scaled = name.startswith("CellV") and not name.endswith(("Str", "Mod"))
            add(f"m802.{name}", "u16", g("CV") if scaled else 1.0, "V" if scaled else "",
                desc=name)
        for name in ("NCellBal", "NStr", "NStrCon"):
            add(f"m802.{name}", "u16", desc=name)
        for name in ("ModTmpMax", "ModTmpMaxStr", "ModTmpMaxMod", "ModTmpMin", "ModTmpMinStr",
                     "ModTmpMinMod", "ModTmpAvg"):
            temp = name in ("ModTmpMax", "ModTmpMin", "ModTmpAvg")
            add(f"m802.{name}", "i16", g("T") if temp else 1.0, "°C" if temp else "", desc=name)
        add("m802.A", "i16", g("A"), "A", desc="DC current, + discharge")
        add("m802.AChaMax", "u16", g("A"), "A", desc="Max charge current")
        add("m802.ADisChaMax", "u16", g("A"), "A", desc="Max discharge current")
        add("m802.W", "i16", g("W"), "W", desc="DC power, + discharge")
        add("m802.ReqInvState", "u16", desc="Requested PCS state")
        add("m802.ReqW", "i16", g("W"), "W", desc="Requested power")
        add("m802.SetOp", "u16", access="rw", desc="Battery operation 1 connect 2 disconnect")
        add("m802.SetInvState", "u16", desc="Set PCS state")
        for name in ("AHRtg_SF", "WHRtg_SF", "WChaMax_SF", "DisChaRte_SF", "SoC_SF", "SoH_SF",
                     "V_SF", "CellV_SF", "Tmp_SF", "A_SF", "AMax_SF", "W_SF"):
            add(f"m802.{name}", "i16", desc=name)

    def _m704(self, b: _Builder) -> None:
        g = self._g
        b.header("m704", 704, M704_LEN)
        b.add("m704.Conn", "u16", access="rw", desc="1 connect / 0 disconnect")
        b.add("m704.WSetEna", "u16", access="rw", desc="1 = follow WSet (manual)")
        b.add("m704.WSetMod", "u16", access="rw", desc="1 = W, 2 = % of rated")
        b.add("m704.WSet", "i32", g("W"), "W", "rw", "Active power setpoint, + discharge")
        b.add("m704.WSetPct", "i16", g("PCT"), "%", "rw", "Setpoint % of rated")
        b.add("m704.AutoEna", "u16", access="rw", desc="Vendor: 1 = auto mode")
        b.add("m704.WSet_SF", "i16", desc="WSet scale factor")
        b.add("m704.WSetPct_SF", "i16", desc="WSetPct scale factor")

    # ------------------------------------------------------------------ values
    def values(self, rt: BatteryRuntime, now: datetime) -> dict:
        rd, cfg, spec = rt.reading, rt.cfg, self.spec
        w = rd.p_kw * 1000
        v: dict = {"SunS": 0x53756E53, "m1.ID": 1, "m1.L": 66, "m1.Mn": spec.brand,
                   "m1.Md": spec.model, "m1.Opt": "", "m1.Vr": "1.0.0", "m1.SN": self.sn,
                   "m1.DA": cfg.transport.unit_id, "m1.Pad": 0x8000,
                   "end.ID": 0xFFFF, "end.L": 0}
        v.update(self._ac(rt, w))
        v.update(self._capacity(rt))
        v.update(self._battery(rt, w))
        v.update(self._controls(rt))
        return v

    def _ac(self, rt: BatteryRuntime, w: float) -> dict:
        rd, sf = rt.reading, self.sf
        st = {BessState.OFF: 0, BessState.MAINTENANCE: 0, BessState.STANDBY: 7,
              BessState.CHARGING: 3, BessState.DISCHARGING: 3, BessState.FAULT: 6}[rd.state]
        if rd.state == BessState.STANDBY and rd.reconnect_remaining_s > 0:
            st = 2
        amps = abs(w) / (1.732 * self.spec.ac_nominal_v)
        return {"m701.ID": 701, "m701.L": M701_LEN, "m701.St": st,
                "m701.ConnSt": int(is_connected(rt)), "m701.Alrm": alarm_bits(rd.faults, ALRM_701),
                "m701.W": w, "m701.VA": abs(w), "m701.Var": 0, "m701.PF": 1.0, "m701.A": amps,
                "m701.LLV": self.spec.ac_nominal_v if rd.state != BessState.FAULT else 0.0,
                "m701.Hz": 60.0, "m701.W_SF": sf["W"], "m701.VA_SF": sf["W"],
                "m701.Var_SF": sf["W"], "m701.PF_SF": sf["PF"], "m701.A_SF": sf["A"],
                "m701.V_SF": sf["VLL"], "m701.Hz_SF": sf["HZ"]}

    def _capacity(self, rt: BatteryRuntime) -> dict:
        rd, sf = rt.reading, self.sf
        sta = 2 if rd.faults else 1 if rd.alarms else 0
        return {"m713.ID": 713, "m713.L": M713_LEN, "m713.WHRtg": rt.cfg.energy_kwh * 1000,
                "m713.WHAvail": rd.usable_kwh * 1000, "m713.SoC": rd.soc_pct,
                "m713.SoH": rd.soh_pct, "m713.Sta": sta, "m713.WHRtg_SF": sf["WH"],
                "m713.WHAvail_SF": sf["WH"], "m713.SoC_SF": sf["PCT"], "m713.SoH_SF": sf["PCT"]}

    def _battery(self, rt: BatteryRuntime, w: float) -> dict:
        rd, cfg, spec, sf = rt.reading, rt.cfg, self.spec, self.sf
        n = spec.cells_series
        cell_avg = rd.v_dc / n
        state = {BessState.OFF: 1, BessState.MAINTENANCE: 1, BessState.CHARGING: 3,
                 BessState.DISCHARGING: 3, BessState.FAULT: 6}.get(rd.state, 4)
        if rd.state == BessState.STANDBY:
            state = 2 if rd.reconnect_remaining_s > 0 else \
                5 if rd.alarms & {BessFault.SOC_HIGH, BessFault.SOC_LOW} else 4
        i_cha = cfg.power_kw * 1000 / (n * 2.9)
        evt = alarm_bits(rd.alarms, EVT1)
        out = {"m802.ID": 802, "m802.L": M802_LEN, "m802.AHRtg": cfg.energy_kwh * 1000 / (n * 3.2),
               "m802.WHRtg": cfg.energy_kwh * 1000, "m802.WChaRteMax": cfg.power_kw * 1000,
               "m802.WDisChaRteMax": cfg.power_kw * 1000, "m802.DisChaRte": 0.03,
               "m802.SoC": rd.soc_pct, "m802.SoH": rd.soh_pct, "m802.NCyc": rt.cycles,
               "m802.Typ": TYP_LITHIUM_ION, "m802.State": state, "m802.StateVnd": list(BessState).index(rd.state),
               "m802.WarrDt": 0, "m802.Evt1": evt, "m802.Evt2": 0, "m802.EvtVnd1": 0,
               "m802.EvtVnd2": 0, "m802.V": rd.v_dc, "m802.VMax": self.v_max,
               "m802.VMin": n * 2.8, "m802.CellVMax": cell_avg + 0.004,
               "m802.CellVMaxStr": 1, "m802.CellVMaxMod": 1, "m802.CellVMin": cell_avg - 0.004,
               "m802.CellVMinStr": 1, "m802.CellVMinMod": 1, "m802.CellVAvg": cell_avg,
               "m802.NCellBal": 0, "m802.NStr": 1, "m802.NStrCon": int(is_connected(rt)),
               "m802.ModTmpMax": rd.t_max_c, "m802.ModTmpMaxStr": 1, "m802.ModTmpMaxMod": 1,
               "m802.ModTmpMin": rd.t_min_c, "m802.ModTmpMinStr": 1, "m802.ModTmpMinMod": 1,
               "m802.ModTmpAvg": rd.t_avg_c, "m802.A": rd.i_dc, "m802.AChaMax": i_cha,
               "m802.ADisChaMax": i_cha, "m802.W": rd.p_dc_kw * 1000, "m802.ReqInvState": 0,
               "m802.ReqW": rd.target_kw * 1000, "m802.SetOp": 1 if cfg.on else 2,
               "m802.SetInvState": 0}
        out.update({"m802.AHRtg_SF": sf["AH"], "m802.WHRtg_SF": sf["WH"],
                    "m802.WChaMax_SF": sf["W"], "m802.DisChaRte_SF": sf["PCT"],
                    "m802.SoC_SF": sf["PCT"], "m802.SoH_SF": sf["PCT"], "m802.V_SF": sf["V"],
                    "m802.CellV_SF": sf["CV"], "m802.Tmp_SF": sf["T"], "m802.A_SF": sf["A"],
                    "m802.AMax_SF": sf["A"], "m802.W_SF": sf["W"]})
        return out

    def _controls(self, rt: BatteryRuntime) -> dict:
        c, cfg = self.ctrl, rt.cfg
        manual = cfg.mode == BessMode.MANUAL
        return {"m704.ID": 704, "m704.L": M704_LEN, "m704.Conn": int(cfg.on),
                "m704.WSetEna": c["WSetEna"] if manual else 0, "m704.WSetMod": c["WSetMod"],
                "m704.WSet": cfg.setpoint_kw * 1000 if manual else c["WSet"],
                "m704.WSetPct": cfg.setpoint_kw / cfg.power_kw * 100 if manual else c["WSetPct"],
                "m704.AutoEna": int(not manual), "m704.WSet_SF": self.sf["W"],
                "m704.WSetPct_SF": self.sf["PCT"]}

    # ------------------------------------------------------------------ writes
    def on_write(self, point: Point, value: float, rt: BatteryRuntime, now: datetime) -> None:
        name = point.name
        if name == "m802.SetOp":
            if int(value) not in (1, 2):
                raise WriteRejected("1 conectar / 2 desconectar")
            rt.command_run(int(value) == 1)
            return
        if not name.startswith("m704."):
            return
        field, c = name[5:], self.ctrl
        rated_w = rt.cfg.power_kw * 1000
        if field == "Conn":
            if int(value) not in (0, 1):
                raise WriteRejected("Conn 0/1")
            rt.command_run(int(value) == 1)
        elif field == "WSetMod":
            if int(value) not in (1, 2):
                raise WriteRejected("WSetMod 1 (W) o 2 (%)")
            c["WSetMod"] = int(value)
        elif field == "WSet":
            if abs(value) > rated_w * 1.0001:
                raise WriteRejected(f"|WSet| <= {rated_w:g} W")
            c["WSet"] = value
        elif field == "WSetPct":
            if abs(value) > 100.0001:
                raise WriteRejected("|WSetPct| <= 100 %")
            c["WSetPct"] = value
        elif field == "AutoEna":
            set_mode(rt, int(value) == 1)
            return
        elif field == "WSetEna":
            if int(value) not in (0, 1):
                raise WriteRejected("WSetEna 0/1")
            c["WSetEna"] = int(value)
        else:
            return
        self._apply_setpoint(rt, field)

    def _apply_setpoint(self, rt: BatteryRuntime, field: str) -> None:
        c = self.ctrl
        if field not in ("WSet", "WSetPct", "WSetMod", "WSetEna"):
            return
        if not c["WSetEna"]:
            if field == "WSetEna":
                apply_setpoint(rt, 0.0)
            return
        kw = c["WSet"] / 1000 if c["WSetMod"] == 1 else c["WSetPct"] / 100 * rt.cfg.power_kw
        apply_setpoint(rt, kw)
