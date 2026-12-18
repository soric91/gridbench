"""BESS Modbus profiles: read what the domain does, write setpoints and see them in P."""

from __future__ import annotations

import pytest
from pymodbus.client import AsyncModbusTcpClient

from gridbench.devices.registers import Point
from gridbench.domain.battery import BessFault, BessMode, BessState

from conftest import BessEnv
from gridbench.engine.plant_bess import BatteryCommand


async def _client(slot) -> AsyncModbusTcpClient:
    c = AsyncModbusTcpClient("127.0.0.1", port=slot.cfg.transport.tcp_port)
    assert await c.connect()
    return c


async def _read(c: AsyncModbusTcpClient, slot, name: str) -> float | str:
    p = slot.profile.map.point(name)
    fn = c.read_input_registers if p.table == "ir" else c.read_holding_registers
    rr = await fn(p.address, count=p.size, device_id=1)
    assert not rr.isError(), name
    return p.decode(rr.registers)


async def _write(c: AsyncModbusTcpClient, slot, name: str, value: float):
    p: Point = slot.profile.map.point(name)
    return await c.write_registers(p.address, p.encode(value), device_id=1)


PROFILES = [("sunspec_bess_1mwh", 500, 1000), ("huawei_luna2000_2mwh", 1000, 2000),
            ("sungrow_st2752ux", 1376, 2752)]


# ------------------------------------------------------------------ SunSpec
async def test_sunspec_model_chain_and_lengths(bess_env: BessEnv):
    slot = await bess_env.add("sunspec_bess_1mwh")
    pts = {p.name: p for p in slot.profile.map.points}
    chain = sorted((p.address, p.name.split(".")[0]) for p in pts.values()
                   if p.name.endswith(".ID"))
    assert [m for _, m in chain] == ["m1", "m701", "m713", "m802", "m704", "end"]
    values = slot.profile.values(slot.runtime, bess_env.sim.clock.now)
    for (addr, model), (nxt, _) in zip(chain, chain[1:]):
        assert nxt - addr - 2 == values[f"{model}.L"], model
    assert values["m802.L"] == 62


async def test_sunspec_reads_match_the_domain(bess_env: BessEnv):
    env = bess_env
    slot = await env.add("sunspec_bess_1mwh", soc=60)
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-150))
    env.run(5)
    c = await _client(slot)
    try:
        marker = await c.read_holding_registers(40000, count=2, device_id=1)
        assert marker.registers == [0x5375, 0x6E53]
        assert (await _read(c, slot, "m1.Md")) == slot.spec.model
        rd = slot.runtime.reading
        assert await _read(c, slot, "m802.SoC") == pytest.approx(rd.soc_pct, abs=0.02)
        assert await _read(c, slot, "m713.SoC") == pytest.approx(rd.soc_pct, abs=0.02)
        assert await _read(c, slot, "m701.W") == pytest.approx(-150000, abs=1000)  # + discharge
        assert await _read(c, slot, "m802.State") == 3
        assert await _read(c, slot, "m701.St") == 3
        assert await _read(c, slot, "m802.V") == pytest.approx(rd.v_dc, abs=0.2)
        assert await _read(c, slot, "m802.A") == pytest.approx(rd.i_dc, abs=0.2)
        assert await _read(c, slot, "m802.ModTmpMax") == pytest.approx(rd.t_max_c, abs=0.1)
        assert await _read(c, slot, "m802.WHRtg") == pytest.approx(1_000_000, abs=1000)
    finally:
        c.close()


async def test_sunspec_setpoint_write_reaches_power_and_is_validated(bess_env: BessEnv):
    env = bess_env
    slot = await env.add("sunspec_bess_1mwh", power_kw=500, soc=50)
    rd, cfg = slot.runtime.reading, slot.cfg
    c = await _client(slot)
    try:
        assert not (await _write(c, slot, "m704.WSetEna", 1)).isError()
        assert not (await _write(c, slot, "m704.WSet", 120000)).isError()      # + discharge
        env.run(5)
        assert cfg.setpoint_kw == pytest.approx(120, abs=1) and cfg.mode == BessMode.MANUAL
        assert rd.p_kw == pytest.approx(120, abs=1) and rd.state == BessState.DISCHARGING
        assert await _read(c, slot, "m704.WSet") == pytest.approx(120000, abs=1000)
        # percent mode
        assert not (await _write(c, slot, "m704.WSetMod", 2)).isError()
        assert not (await _write(c, slot, "m704.WSetPct", -20)).isError()
        env.run(5)
        assert rd.p_kw == pytest.approx(-100, abs=1)                           # 20 % of 500 kW
        # out of range → exception 03, domain unchanged
        assert (await _write(c, slot, "m704.WSetPct", 150)).isError()
        assert (await _write(c, slot, "m704.WSetMod", 1)).isError() is False
        assert (await _write(c, slot, "m704.WSet", 900000)).isError()
        assert cfg.setpoint_kw == pytest.approx(120, abs=1)    # WSetMod=1 re-applied the stored WSet
        # disable → 0; disconnect / connect; auto
        assert not (await _write(c, slot, "m704.WSetEna", 0)).isError()
        env.run(5)
        assert abs(rd.p_kw) < 1
        assert not (await _write(c, slot, "m704.Conn", 0)).isError()
        env.run(3)
        assert rd.state == BessState.OFF and await _read(c, slot, "m802.State") == 1
        assert not (await _write(c, slot, "m704.Conn", 1)).isError()
        assert not (await _write(c, slot, "m704.AutoEna", 1)).isError()
        assert cfg.mode == BessMode.AUTO and cfg.on
        assert (await _write(c, slot, "m704.Conn", 7)).isError()
    finally:
        c.close()


async def test_sunspec_alarm_events_follow_injected_faults(bess_env: BessEnv):
    env = bess_env
    slot = await env.add("sunspec_bess_1mwh")
    slot.runtime.inject_fault(BessFault.LOW_INSULATION)
    env.run(2)
    c = await _client(slot)
    try:
        assert await _read(c, slot, "m802.State") == 6
        assert await _read(c, slot, "m802.Evt1") == 1 << 22
        assert await _read(c, slot, "m701.Alrm") == 1
        assert await _read(c, slot, "m713.Sta") == 2
    finally:
        c.close()


# ------------------------------------------------------------------ Huawei
async def test_huawei_reads_and_sign_convention(bess_env: BessEnv):
    env = bess_env
    slot = await env.add("huawei_luna2000_2mwh", power_kw=1000, energy_kwh=2000, soc=55)
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-80))   # charging
    env.run(5)
    rd = slot.runtime.reading
    c = await _client(slot)
    try:
        assert await _read(c, slot, "running_status") == 2
        assert await _read(c, slot, "charge_discharge_power") == pytest.approx(80, abs=0.1)  # + charging
        assert await _read(c, slot, "bus_current") == pytest.approx(-rd.i_dc, abs=0.2)
        assert await _read(c, slot, "soc") == pytest.approx(rd.soc_pct, abs=0.1)
        assert await _read(c, slot, "bus_voltage") == pytest.approx(rd.v_dc, abs=0.2)
        assert await _read(c, slot, "total_charge") == pytest.approx(rd.charged_kwh, abs=0.02)
        assert await _read(c, slot, "cell_temp_max") == pytest.approx(rd.t_max_c, abs=0.1)
        assert await _read(c, slot, "rated_capacity") == pytest.approx(2000, abs=0.1)
        assert await _read(c, slot, "alarm1") == 0
    finally:
        c.close()


async def test_huawei_setpoint_run_stop_mode_roundtrip(bess_env: BessEnv):
    env = bess_env
    slot = await env.add("huawei_luna2000_2mwh", power_kw=1000, energy_kwh=2000, soc=50)
    rd, cfg = slot.runtime.reading, slot.cfg
    c = await _client(slot)
    try:
        assert not (await _write(c, slot, "power_setpoint", 200)).isError()   # + charging
        env.run(5)
        assert cfg.setpoint_kw == pytest.approx(-200, abs=0.1) and rd.p_kw == pytest.approx(-200, abs=1)
        assert await _read(c, slot, "power_setpoint") == pytest.approx(200, abs=0.1)
        assert not (await _write(c, slot, "power_setpoint", -300)).isError()  # discharging
        env.run(5)
        assert rd.p_kw == pytest.approx(300, abs=1)
        assert (await _write(c, slot, "power_setpoint", 1500)).isError()
        assert (await _write(c, slot, "working_mode", 5)).isError()
        assert not (await _write(c, slot, "shutdown_cmd", 0)).isError()
        env.run(3)
        assert rd.state == BessState.OFF and await _read(c, slot, "running_status") == 0
        assert not (await _write(c, slot, "startup_cmd", 0)).isError()
        assert not (await _write(c, slot, "working_mode", 1)).isError()
        assert cfg.on and cfg.mode == BessMode.AUTO
        assert not (await _write(c, slot, "maintenance_mode", 1)).isError()
        env.run(3)
        assert rd.state == BessState.MAINTENANCE
    finally:
        c.close()


async def test_huawei_alarm_bitfield_and_fault_code(bess_env: BessEnv):
    env = bess_env
    slot = await env.add("huawei_luna2000_2mwh", power_kw=1000, energy_kwh=2000)
    slot.runtime.inject_fault(BessFault.PCS_FAULT)
    env.run(2)
    c = await _client(slot)
    try:
        assert await _read(c, slot, "running_status") == 3
        assert int(await _read(c, slot, "alarm1")) & (1 << 4)
        assert await _read(c, slot, "fault_code") == 3001
    finally:
        c.close()


# ------------------------------------------------------------------ Sungrow
async def test_sungrow_reads_input_registers(bess_env: BessEnv):
    env = bess_env
    slot = await env.add("sungrow_st2752ux", power_kw=1376, energy_kwh=2752, soc=65)
    env.svc.command_battery(slot.cfg.id, BatteryCommand(setpoint_kw=-100))
    env.run(5)
    rd = slot.runtime.reading
    c = await _client(slot)
    try:
        assert await _read(c, slot, "system_state") == 2
        assert await _read(c, slot, "active_power") == pytest.approx(-100, abs=0.2)   # + discharge
        assert await _read(c, slot, "soc") == pytest.approx(rd.soc_pct, abs=0.1)
        assert await _read(c, slot, "dc_voltage") == pytest.approx(rd.v_dc, abs=0.2)
        assert await _read(c, slot, "dc_current") == pytest.approx(rd.i_dc, abs=0.2)
        assert await _read(c, slot, "total_discharge") == pytest.approx(rd.discharged_kwh, abs=1)
        assert await _read(c, slot, "rated_power") == pytest.approx(1376, abs=0.1)
        assert await _read(c, slot, "rated_energy") == pytest.approx(2752, abs=1)
        assert await _read(c, slot, "sn") == slot.profile.sn
    finally:
        c.close()


async def test_sungrow_setpoint_start_stop_roundtrip(bess_env: BessEnv):
    env = bess_env
    slot = await env.add("sungrow_st2752ux", power_kw=1376, energy_kwh=2752, soc=50)
    rd, cfg = slot.runtime.reading, slot.cfg
    c = await _client(slot)
    try:
        assert not (await _write(c, slot, "power_setpoint", 250)).isError()
        env.run(5)
        assert cfg.setpoint_kw == pytest.approx(250, abs=0.1) and rd.p_kw == pytest.approx(250, abs=1)
        assert rd.state == BessState.DISCHARGING and await _read(c, slot, "system_state") == 3
        assert (await _write(c, slot, "power_setpoint", 2000)).isError()
        assert (await _write(c, slot, "start_stop", 0x1234)).isError()
        assert not (await _write(c, slot, "start_stop", 0xCE)).isError()
        env.run(3)
        assert rd.state == BessState.OFF and await _read(c, slot, "start_stop") == 0xCE
        assert not (await _write(c, slot, "start_stop", 0xCF)).isError()
        assert not (await _write(c, slot, "control_mode", 1)).isError()
        assert cfg.mode == BessMode.AUTO and cfg.on
        assert not (await _write(c, slot, "maintenance", 1)).isError()
        env.run(3)
        assert await _read(c, slot, "system_state") == 5
    finally:
        c.close()


@pytest.mark.parametrize(("key", "power", "energy"), PROFILES)
async def test_vendor_maps_are_flagged_verificar_and_have_writable_controls(
        bess_env: BessEnv, key: str, power: float, energy: float):
    slot = await bess_env.add(key, power_kw=power, energy_kwh=energy)
    real = [p for p in slot.profile.map.points if not p.name.startswith("reserved_")]
    assert any(p.access != "r" for p in real)
    if not key.startswith("sunspec"):
        assert all(p.verify for p in real)          # illustrative: VERIFICAR in the register viewer
