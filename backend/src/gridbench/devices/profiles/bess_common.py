"""Pieces shared by the BESS register maps (sign, alarm bitfields, command guards)."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from ...domain.battery import BatteryRuntime, BessFault, BessMode, BessRejected, BessState
from .base import WriteRejected

NO_BIT: Mapping[BessFault, int] = {}


def alarm_bits(alarms: set[BessFault], table: Mapping[BessFault, int]) -> int:
    """Alarm set → bitfield (several alarms may share a bit)."""
    word = 0
    for alarm in alarms:
        if alarm in table:
            word |= 1 << table[alarm]
    return word


def first_alarm_code(alarms: set[BessFault], codes: Mapping[BessFault, int]) -> int:
    for alarm in codes:             # dict order = priority
        if alarm in alarms:
            return codes[alarm]
    return 0


def guarded(action: Callable[..., None], *args) -> None:
    """Run a domain command; a refusal becomes Modbus exception 03."""
    try:
        action(*args)
    except BessRejected as exc:
        raise WriteRejected(str(exc)) from exc


def apply_setpoint(rt: BatteryRuntime, kw: float) -> None:
    guarded(rt.command_setpoint, kw)


def set_mode(rt: BatteryRuntime, auto: bool) -> None:
    rt.command_mode(BessMode.AUTO if auto else BessMode.MANUAL)


def is_connected(rt: BatteryRuntime) -> bool:
    rd = rt.reading
    return rd.state in (BessState.CHARGING, BessState.DISCHARGING, BessState.STANDBY)
