"""Read models for the UI: plain dicts, rounded, JSON-ready."""

from __future__ import annotations

from typing import Any

from ..devices.registers import Point
from ..domain.inverter import FAULT_LABELS
from ..domain.pv import array_stc_power_w
from ..modbus.endpoint import DeviceEndpoint
from ..domain.breaker import ROLE_LABELS
from ..domain.battery import FAULT_LABELS as BESS_FAULT_LABELS, STATE_LABELS as BESS_STATE_LABELS
from ..devices.switchgear import SWITCHGEAR
from ..domain.remote_io import from_raw
from ..domain.transformer import loading_pct
from ..domain.consumer import quadrant
from .outages import outages
from .simulation import (BatterySlot, BreakerSlot, InverterSlot, MeterSlot, RemoteIoSlot,
                         Simulation, StationSlot)

STATE_LABELS = {
    "standby_no_irradiance": "Standby — sin irradiancia",
    "grid_check": "Verificando red",
    "starting": "Arrancando (rampa)",
    "running": "En red — MPPT",
    "limited": "En red — limitado",
    "derating_temp": "Derrateo por temperatura",
    "fault": "Falla",
    "shutdown_cmd": "Apagado por mando",
}


def _r(x: float, n: int = 2) -> float:
    return round(float(x), n)


SERVICE_KEYS = ("buses", "inverters", "meters", "breakers", "transformers", "batteries",
                "stations", "remote_io")


def snapshot(sim: Simulation) -> dict[str, Any]:
    snap = _snapshot(sim)
    for key in SERVICE_KEYS:                  # every item says whether it is in service
        cfgs = {c.id: c for c in getattr(sim.scenario, key)}
        for item in snap[key]:
            cfg = cfgs.get(item["id"])
            item["in_service"] = cfg.in_service if cfg is not None else True
    return snap


def _snapshot(sim: Simulation) -> dict[str, Any]:
    env = sim.env
    clock = sim.clock
    return {
        "clock": {"time": clock.now.isoformat(timespec="seconds"), "speed": clock.speed,
                  "paused": clock.paused},
        "site": sim.scenario.site.model_dump(),
        "weather": {**sim.scenario.weather.model_dump(), "csi": _r(env.csi, 3),
                    "ghi": _r(env.ghi, 1), "ghi_clear": _r(env.ghi_clear, 1),
                    "ambient_c": _r(env.ambient_c, 1), "sun_elevation": _r(env.sun_elevation, 1),
                    "sun_azimuth": _r(env.sun_azimuth, 1),
                    "active_clouds": sum(1 for c in sim.clouds.state.cells
                                         if c.start <= clock.now < c.end)},
        "buses": [_bus(sim, b) for b in sim.buses.values()],
        "inverters": [_inverter(sim, s) for s in sim.inverters.values()],
        "meters": [_meter(sim, m) for m in sim.meters.values()],
        "breakers": [_breaker(sim, b) for b in sim.breakers.values()],
        "stations": [_station(sim, s) for s in sim.stations.values()],
        "remote_io": [_remote_io(sim, r) for r in sim.remote_io.values()],
        "transformers": [_transformer(sim, t) for t in sim.transformers.values()],
        "batteries": [_battery(sim, b) for b in sim.batteries.values()],
        "consumers": [_consumer(sim, c) for c in sim.consumers.values()],
        "outages": outages(sim),
        "balance": sim.balance.view(),
        "totals": {
            "bess_kw": _r(sum(b.runtime.reading.p_kw for b in sim.batteries.values()), 3),
            "bess_soc_pct": _bess_soc(sim),
            "gen_kw": _r(sum(s.runtime.reading.ac_power_w for s in sim.inverters.values()) / 1000, 3),
            "load_kw": _r(sum(b.load_kw for b in sim.buses.values()), 3),
            "daily_kwh": _r(sum(s.runtime.reading.daily_kwh for s in sim.inverters.values()), 2),
        },
    }


def _bus(sim: Simulation, slot) -> dict:
    g = slot.grid
    return {
        **slot.cfg.model_dump(),
        "grid": g.to_message() if g else None,
        "load_kw": _r(slot.load_kw, 3), "load_kvar": _r(slot.load_kvar, 3),
        "gen_kw": _r(slot.gen_kw, 3), "gen_kvar": _r(slot.gen_kvar, 3),
        "net_kw": _r(slot.load_kw + slot.trafo_kw - slot.gen_kw, 3),
        "trafo_kw": _r(slot.trafo_kw, 3),
        "pv_share": _r(slot.pv_share, 3),
        "consumers": [c.cfg.id for c in sim.consumers.values() if c.cfg.bus_id == slot.cfg.id],
        "fed_by": (lambda t: t.cfg.id if t else None)(sim.feeding_transformer(slot.cfg.id)),
        "meters": [m.cfg.id for m in sim.meters.values() if m.cfg.bus_id == slot.cfg.id],
        "inverters": [i.cfg.id for i in sim.inverters.values() if i.cfg.bus_id == slot.cfg.id],
        "breakers": [b.cfg.id for b in sim.breakers.values() if b.cfg.bus_id == slot.cfg.id],
        "batteries": [b.cfg.id for b in sim.batteries.values() if b.cfg.bus_id == slot.cfg.id],
        "bess_kw": _r(sum(b.runtime.reading.p_kw for b in sim.batteries.values()
                          if b.cfg.bus_id == slot.cfg.id), 3),
        "bess_feeder_closed": sim.bess_feeder_closed(slot.cfg.id),
        "live": sim.bus_live(slot.cfg.id),
        "pv_feeder_closed": sim.pv_feeder_closed(slot.cfg.id),
    }


def _endpoint(sim: Simulation, ep: DeviceEndpoint, transport) -> dict:
    st = ep.stats
    return {"transport": transport.model_dump(), "label": transport.endpoint_label,
            "status": sim.modbus.status(ep.device_id), "error": sim.modbus.errors.get(ep.device_id),
            "reads": st.reads, "writes": st.writes, "errors": st.errors,
            "last_access": st.last_access.isoformat(timespec="seconds") if st.last_access else None,
            "recent": st.recent[:8], "profile": ep.profile.label}


def _inverter(sim: Simulation, s: InverterSlot) -> dict:
    rd = s.runtime.reading
    conn = s.conn
    return {
        "id": s.cfg.id, "name": s.cfg.name, "bus_id": s.cfg.bus_id,
        "spec": s.spec.model_dump(), "mppts": [m.model_dump() for m in s.cfg.mppts],
        "spatial_offset_s": s.cfg.spatial_offset_s,
        "dc_ac_ratio": _r(array_stc_power_w(s.cfg.mppts) / (s.spec.rated_kw * 1000), 2),
        "connection": None if conn is None else {
            "mode": conn.mode, "terminal": conn.terminal,
            "terminal_nominal_v": _r(conn.terminal_nominal_v, 1), "ratio": _r(conn.ratio, 3),
            "trafo_kva": conn.trafo_kva, "phase_index": conn.phase_index, "problem": conn.problem},
        "state": rd.state.value, "state_label": STATE_LABELS[rd.state.value],
        "faults": [{"code": f.value, "label": FAULT_LABELS[f]} for f in sorted(rd.faults)],
        "grid_check_remaining_s": _r(rd.grid_check_remaining_s, 0),
        "ac_power_kw": _r(rd.ac_power_w / 1000, 3), "dc_power_kw": _r(rd.dc_power_w / 1000, 3),
        "reactive_kvar": _r(rd.reactive_var / 1000, 3), "power_factor": _r(rd.power_factor, 3),
        "v_ac": [_r(v, 1) for v in rd.v_ac], "i_ac": [_r(i, 2) for i in rd.i_ac],
        "frequency_hz": _r(rd.frequency_hz, 3), "efficiency_pct": _r(rd.efficiency * 100, 2),
        "temperature_c": _r(rd.temperature_c, 1), "insulation_mohm": _r(rd.insulation_mohm, 2),
        "daily_kwh": _r(rd.daily_kwh, 3), "total_kwh": _r(rd.total_kwh, 1),
        "limit_pct": _r(s.runtime.cmd.limit_pct, 1), "on": s.runtime.cmd.on,
        "pf_setpoint": s.runtime.cmd.pf_setpoint,
        "poa": [_r(p, 1) for p in s.poa],
        "mppt": [{"v": _r(m.voltage, 1), "i": _r(m.current, 2), "p_kw": _r(m.power / 1000, 3),
                  "voc": _r(m.voc, 1)} for m in rd.mppt],
        "modbus": _endpoint(sim, s.endpoint, s.cfg.transport),
    }


def _meter(sim: Simulation, m: MeterSlot) -> dict:
    rd = m.runtime.reading
    return {
        "id": m.cfg.id, "name": m.cfg.name, "bus_id": m.cfg.bus_id, "spec": m.spec.model_dump(),
        "ct": f"{m.cfg.ct_primary_a:g}/{m.cfg.ct_secondary_a:g} A",
        "pt": f"{m.cfg.pt_primary_v:g}/{m.cfg.pt_secondary_v:g} V",
        "config": m.cfg.model_dump(),
        "v_ln": [_r(v, 1) for v in rd.v_ln], "v_ll": [_r(v, 1) for v in rd.v_ll],
        "i": [_r(i, 2) for i in rd.i], "i_n": _r(rd.i_n, 2),
        "p_kw": [_r(p / 1000, 3) for p in rd.p], "q_kvar": [_r(q / 1000, 3) for q in rd.q],
        "pf": [_r(x, 3) for x in rd.pf], "p_total_kw": _r(rd.p_total / 1000, 3),
        "q_total_kvar": _r(rd.q_total / 1000, 3), "s_total_kva": _r(rd.s_total / 1000, 3),
        "pf_total": _r(rd.pf_total, 3), "frequency_hz": _r(rd.frequency_hz, 3),
        "import_kwh": _r(rd.import_kwh, 2), "export_kwh": _r(rd.export_kwh, 2),
        "import_kvarh": _r(rd.import_kvarh, 2), "export_kvarh": _r(rd.export_kvarh, 2),
        "phases": rd.phases, "warnings": rd.warnings,
        "modbus": _endpoint(sim, m.endpoint, m.cfg.transport),
    }


def _bess_soc(sim: Simulation) -> float | None:
    """Energy-weighted SOC of every battery (None without batteries)."""
    total = sum(b.cfg.energy_kwh for b in sim.batteries.values())
    if not total:
        return None
    return _r(sum(b.runtime.reading.soc_pct * b.cfg.energy_kwh
                  for b in sim.batteries.values()) / total, 2)


def _battery(sim: Simulation, b: BatterySlot) -> dict:
    rd, cfg, spec = b.runtime.reading, b.cfg, b.spec
    bus = sim.buses.get(cfg.bus_id)
    note = None
    if bus and abs(bus.cfg.nominal_v - spec.ac_nominal_v) / spec.ac_nominal_v > 0.15:
        note = (f"PCS de {spec.ac_nominal_v:g} V sobre barraje de {bus.cfg.nominal_v:g} V: "
                "se asume transformador de acople (no simulado)")
    return {
        "id": cfg.id, "name": cfg.name, "bus_id": cfg.bus_id, "spec": spec.model_dump(),
        "config": cfg.model_dump(exclude={"transport"}),
        "state": rd.state.value, "state_label": BESS_STATE_LABELS[rd.state],
        "mode": cfg.mode.value, "on": cfg.on, "maintenance": cfg.maintenance,
        "setpoint_kw": cfg.setpoint_kw, "target_kw": _r(rd.target_kw, 2),
        "p_kw": _r(rd.p_kw, 3), "p_dc_kw": _r(rd.p_dc_kw, 3),
        "direction": "discharging" if rd.p_kw > 0 else "charging" if rd.p_kw < 0 else "idle",
        "soc_pct": _r(rd.soc_pct, 3), "soh_pct": _r(rd.soh_pct, 1),
        "energy_kwh": cfg.energy_kwh, "power_kw": cfg.power_kw,
        "usable_kwh": _r(rd.usable_kwh, 1), "cycles": _r(b.runtime.cycles, 1),
        "v_dc": _r(rd.v_dc, 1), "i_dc": _r(rd.i_dc, 1),
        "t_max_c": _r(rd.t_max_c, 1), "t_min_c": _r(rd.t_min_c, 1), "t_avg_c": _r(rd.t_avg_c, 1),
        "max_charge_kw": _r(rd.max_charge_kw, 1), "max_discharge_kw": _r(rd.max_discharge_kw, 1),
        "charged_kwh": _r(rd.charged_kwh, 2), "discharged_kwh": _r(rd.discharged_kwh, 2),
        "daily_charged_kwh": _r(rd.daily_charged_kwh, 2),
        "daily_discharged_kwh": _r(rd.daily_discharged_kwh, 2),
        "reconnect_remaining_s": _r(rd.reconnect_remaining_s, 0),
        "alarms": [{"code": f.value, "label": BESS_FAULT_LABELS[f]} for f in sorted(rd.alarms)],
        "faults": [f.value for f in sorted(rd.faults)],
        "injected": sorted(f.value for f in b.runtime.injected),
        "note": note,
        "modbus": _endpoint(sim, b.endpoint, cfg.transport),
    }


def _breaker(sim: Simulation, b: BreakerSlot) -> dict:
    rd = b.runtime.reading
    return {
        "id": b.cfg.id, "name": b.cfg.name, "bus_id": b.cfg.bus_id, "role": b.cfg.role.value,
        "role_label": ROLE_LABELS[b.cfg.role], "rated_a": b.cfg.rated_a,
        "closed": rd.closed, "tripped": rd.tripped, "spring_charged": rd.spring_charged,
        "operations": rd.operations, "current_a": _r(rd.current_a, 1),
        "load_pct": _r(rd.current_a / b.cfg.rated_a * 100, 1),
        "downstream_live": rd.downstream_live,
        "io": b.cfg.io.model_dump() if b.cfg.io else None,
        "spec": SWITCHGEAR[b.cfg.spec_key].model_dump(), "moving": b.runtime.pending is not None, "trip_cause": b.runtime.trip_cause,
        "contacts": {"52a": _r(rd.v_52a, 2), "52b": _r(rd.v_52b, 2), "trip": _r(rd.v_trip, 2)},
        "modbus": _endpoint(sim, b.endpoint, b.cfg.transport) if b.endpoint else None,
    }


def _station(sim: Simulation, s: StationSlot) -> dict:
    rd, m = s.runtime.reading, set(s.spec.measures)
    pick = lambda key, v, nd=1: _r(v, nd) if key in m else None  # noqa: E731
    return {
        "id": s.cfg.id, "name": s.cfg.name, "spec_key": s.spec.key,
        "spec": {"brand": s.spec.brand, "model": s.spec.model, "kind": s.spec.kind,
                 "measures": s.spec.measures, "irradiance_class": s.spec.irradiance_class,
                 "transports": s.spec.transports, "notes": s.spec.notes, "source": s.spec.source},
        "tilt_deg": s.cfg.tilt_deg, "azimuth_deg": s.cfg.azimuth_deg,
        "irradiance_wm2": pick("poa", s.runtime.poa_reported),
        "daily_kwh_m2": pick("poa", rd.daily_kwh_m2, 3),
        "ghi_wm2": pick("ghi", rd.ghi_wm2), "daily_ghi_kwh_m2": pick("ghi", rd.daily_ghi_kwh_m2, 3),
        "ambient_c": pick("ambient", rd.ambient_c), "module_c": pick("module", rd.module_c),
        "body_c": pick("body", rd.body_c), "rh_pct": pick("rh", rd.rh_pct),
        "wind_ms": pick("wind", rd.wind_ms), "wind_dir_deg": pick("wind", rd.wind_dir_deg, 0),
        "modbus": _endpoint(sim, s.endpoint, s.cfg.transport),
    }


def _transformer(sim: Simulation, t) -> dict:
    hv, lv = sim.buses.get(t.cfg.hv_bus_id), sim.buses.get(t.cfg.lv_bus_id)
    live = sim.bus_live(t.cfg.lv_bus_id)
    return {
        "id": t.cfg.id, "name": t.cfg.name, "spec": t.spec.model_dump(), "kva": t.cfg.kva,
        "hv_bus_id": t.cfg.hv_bus_id, "lv_bus_id": t.cfg.lv_bus_id, "tap": t.cfg.tap,
        "z_pct": t.cfg.impedance_pct, "z_from_nameplate": t.cfg.z_pct is not None,
        "hv_v": hv.cfg.nominal_v if hv else None, "lv_v": lv.cfg.nominal_v if lv else None,
        "energized": live, "p_kw": _r(t.p_kw, 1), "q_kvar": _r(t.q_kvar, 1),
        "loading_pct": _r(loading_pct(t.cfg, t.p_kw, t.q_kvar), 1),
        "lv_v_pu": _r(lv.grid.v_pu, 4) if lv and lv.grid else None,
        "monitor": _monitor(sim, t),
    }


def _monitor(sim: Simulation, t) -> dict | None:
    m = t.monitor
    if m is None:
        return None
    return {
        "model": "Tecsystem NT935 AD", "mode": m.cfg.mode,
        "modbus": _endpoint(sim, t.monitor_endpoint, m.cfg.transport),
        "settings": m.settings.model_dump(),
        "channels": [{"ch": i + 1, "temp_c": _r(m.temps[i], 1), "max_c": _r(m.tmax[i], 1),
                      "alarm": m.alarm[i], "trip": m.trip[i], "fault": m.fault[i],
                      "override_c": m.override[i],
                      "enabled": i < 3 or m.settings.ch4_enabled} for i in range(4)],
        "fan1": m.fan1, "fan2": m.fan2, "alarm": m.any_alarm, "trip": m.any_trip,
        "fault": m.any_fault, "relays": m.relay_status(), "out_ma": _r(m.out_ma(), 2),
        "wrong_datum": m.last_error,
    }


def _remote_io(sim: Simulation, r: RemoteIoSlot) -> dict:
    rt = r.runtime
    wired: dict[str, str] = {}
    for b in sim.breakers.values():
        io = b.cfg.io
        if io and io.rio_id == r.cfg.id:
            single = io.open_do is None
            sp = SWITCHGEAR[b.cfg.spec_key]
            close = f"{sp.order_close} cerrar" + (f" / NC→{sp.order_open} abrir"
                                                  if single and sp.order_open else "")
            for key, what in ((io.close_do, close), (io.open_do, f"{sp.order_open} abrir"),
                              (io.closed_di, f"{sp.contact_closed} cerrado"),
                              (io.tripped_di, f"{sp.contact_tripped} disparo")):
                if key:
                    wired[key] = f"{b.cfg.name}: {what}"
    slots = []
    for s in rt.layout:
        sp = s.spec
        if sp.kind in ("di", "ai"):
            vals = [_r(rt.input_value(s, c), 2) for c in range(sp.channels)]
        elif sp.kind == "do":
            vals = list(rt.outputs[s.slot])
        else:
            vals = [_r(from_raw(sp, v), 2) for v in rt.outputs[s.slot]]
        slots.append({"slot": s.slot, "key": sp.key, "kind": sp.kind, "label": sp.label,
                      "unit": sp.unit, "lo": sp.lo, "hi": sp.hi, "word": s.word,
                      "words": sp.words, "bit": s.bit, "values": vals,
                      "wired": {str(c): wired[f"{s.slot}:{c}"] for c in range(sp.channels)
                                if f"{s.slot}:{c}" in wired},
                      "raw": [r.endpoint.image["ir" if sp.kind in ("di", "ai") else "hr"]
                              .get(s.word + w, 0) for w in range(sp.words)]})
    return {"id": r.cfg.id, "name": r.cfg.name, "modules": r.cfg.modules, "slots": slots,
            "watchdog_10ms": r.cfg.watchdog_10ms, "timeout_s": r.cfg.timeout_s,
            "fail_action": r.cfg.fail_action, "tripped": rt.tripped,
            "modbus": _endpoint(sim, r.endpoint, r.cfg.transport)}


def register_table(ep: DeviceEndpoint) -> list[dict]:
    """Register map with live raw words and decoded values (for the map viewer)."""
    rows = []
    blocks = ep.profile.read_blocks
    for p in ep.profile.map.points:
        words = [ep.image[p.table].get(p.address + k, 0) for k in range(p.size)]
        row = _row(p, words)
        row["block"] = _block_of(blocks, p) if blocks is not None else None
        rows.append(row)
    fcs = {"co": "FC1/5/15", "di": "FC2"}
    for table, points in ep.profile.bit_points.items():
        live = ep.bits.get(table, [])
        for addr, name, desc in points:
            value = int(live[addr]) if addr < len(live) else 0
            rows.append({"name": name, "table": table, "fc": fcs[table], "address": addr,
                         "address_hex": f"0x{addr:04X}", "dtype": "bit", "size": 1, "gain": 1,
                         "unit": "", "access": "rw" if table == "co" else "r",
                         "description": desc, "word_order": "-", "verify": False,
                         "raw": [value], "value": value, "block": None})
    return rows


def _block_of(blocks: dict[str, list[tuple[int, int]]], p: Point) -> str:
    for first, last in blocks.get(p.table, []):
        if first <= p.address <= last:
            return f"0x{first:04X}–0x{last:04X} ({last - first + 1})"
    return "fuera de bloque"


def _row(p: Point, words: list[int]) -> dict:
    fc = "FC4" if p.table == "ir" else "FC3"
    value = p.decode(words)
    return {"name": p.name, "table": p.table, "fc": fc, "address": p.address,
            "address_hex": f"0x{p.address:04X}", "dtype": p.dtype, "size": p.size,
            "gain": p.gain, "unit": p.unit, "access": p.access, "description": p.description,
            "word_order": "CDAB" if p.little_words else "ABCD", "verify": p.verify,
            "raw": words, "value": value if isinstance(value, str) else round(value, 4)}


def _consumer(sim: Simulation, c) -> dict:
    bus = sim.buses.get(c.cfg.bus_id)
    share = bus.pv_share if bus else 0.0
    return {
        **c.cfg.model_dump(),
        "p_kw": _r(c.p_kw, 3), "q_kvar": _r(c.q_kvar, 3),
        "s_kva": _r((c.p_kw ** 2 + c.q_kvar ** 2) ** 0.5, 3),
        "pf": _r(c.pf, 3), "quadrant": quadrant(c.p_kw, c.q_kvar),
        "character": "inductivo" if c.q_kvar > 1e-3 else "capacitivo" if c.q_kvar < -1e-3 else "resistivo",
        "parts": {k: {"p_kw": _r(p, 3), "q_kvar": _r(q, 3)} for k, (p, q) in c.parts.items()},
        "motors_running": c.motors_running, "caps_on": c.caps_on, "limited": c.limited,
        "pv_kw": _r(c.p_kw * share, 3), "grid_kw": _r(c.p_kw * (1 - share), 3),
    }
