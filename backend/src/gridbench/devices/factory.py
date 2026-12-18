"""Profile factory: catalog profile key → register-map profile instance."""

from __future__ import annotations

from .catalog import BessSpec, InverterSpec, MeterSpec
from .profiles.base import DeviceProfile
from .profiles.huawei_luna2000 import HuaweiLunaProfile
from .profiles.emsitech import EmsiTechB2000Profile
from .profiles.growatt import GrowattProfile
from .profiles.huawei import HuaweiProfile
from .profiles.meters import (
    ChintDdsu666Profile,
    ChintDtsu666Profile,
    EastronSdmProfile,
    SchneiderPm5xxxProfile,
)
from .profiles.meters_market import GavazziEm24Profile, JanitzaUmgProfile, SiemensPacProfile
from .profiles.solis import SolisProfile
from .profiles.sungrow import SungrowProfile
from .profiles.sungrow_powertitan import SungrowPowerTitanProfile
from .profiles.sunspec import SunSpecProfile
from .profiles.sunspec_bess import SunSpecBessProfile


def inverter_profile(spec: InverterSpec, device_id: str, unit_id: int) -> DeviceProfile:
    match spec.profile:
        case "huawei":
            return HuaweiProfile(spec, device_id)
        case "sungrow":
            return SungrowProfile(spec, device_id)
        case "solis":
            return SolisProfile(spec, device_id)
        case "growatt":
            return GrowattProfile(spec, device_id, unit_id)
        case "sunspec":
            return SunSpecProfile(spec, device_id)
    raise ValueError(f"Perfil de inversor desconocido: {spec.profile}")


def meter_profile(spec: MeterSpec, device_id: str, unit_id: int) -> DeviceProfile:
    match spec.profile:
        case "chint_dtsu666":
            return ChintDtsu666Profile(device_id, unit_id)
        case "chint_ddsu666":
            return ChintDdsu666Profile(device_id, unit_id)
        case "eastron_sdm630":
            return EastronSdmProfile(device_id, unit_id, three_phase=True)
        case "eastron_sdm120":
            return EastronSdmProfile(device_id, unit_id, three_phase=False)
        case "schneider_pm5xxx":
            return SchneiderPm5xxxProfile(device_id, unit_id)
        case "emsitech_b2000":
            return EmsiTechB2000Profile(device_id, unit_id)
        case "siemens_pac3200":
            return SiemensPacProfile(device_id, unit_id)
        case "gavazzi_em24":
            return GavazziEm24Profile(device_id, unit_id)
        case "janitza_umg96rm":
            return JanitzaUmgProfile(device_id, unit_id)
    raise ValueError(f"Perfil de medidor desconocido: {spec.profile}")


def battery_profile(spec: BessSpec, device_id: str, unit_id: int) -> DeviceProfile:
    match spec.profile:
        case "sunspec_bess":
            return SunSpecBessProfile(spec, device_id)
        case "huawei_luna2000":
            return HuaweiLunaProfile(spec, device_id)
        case "sungrow_powertitan":
            return SungrowPowerTitanProfile(spec, device_id)
    raise ValueError(f"Perfil de batería desconocido: {spec.profile}")
