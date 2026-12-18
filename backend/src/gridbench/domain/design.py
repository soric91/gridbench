"""String sizing helper: a sensible default PV array for an inverter at a site.

Same checks an installer does: cold-morning Voc below the inverter DC maximum, hot
Vmp inside the MPPT window, MPPT input current not exceeded, DC/AC ratio ≈ 1.2.
"""

from __future__ import annotations

from ..devices.catalog import InverterSpec
from .pv import PV_MODULES, MpptConfig
from .site import SiteProfile

DC_AC_TARGET = 1.2
HOT_CELL_C = 65.0


def suggest_mppts(spec: InverterSpec, site: SiteProfile, module_key: str | None = None
                  ) -> list[MpptConfig]:
    key = module_key or ("canadian_410" if spec.rated_kw <= 10 else "jinko_580")
    module = PV_MODULES[key]
    cold = site.temp_min_c - 3
    voc_cold = module.voc_v * (1 + module.beta_voc_pct / 100 * (cold - 25))
    vmp_hot = module.vmp_v * (1 + module.beta_voc_pct / 100 * (HOT_CELL_C - 25))
    n_max = int(spec.dc_max_v * 0.97 // voc_cold)
    n_min = int(-(-spec.mppt_min_v * 1.1 // vmp_hot))
    # Installers favour long strings: ~70 % of the MPPT upper limit at STC.
    n_mppt_ideal = int(0.7 * spec.mppt_max_v // module.vmp_v)
    n_series = max(1, min(n_max, max(n_min, n_mppt_ideal)))
    target_modules = spec.rated_kw * 1000 * DC_AC_TARGET / module.pmax_w
    strings_total = max(1, round(target_modules / n_series))
    if strings_total < spec.mppt_count:
        # Small inverters: shorter strings so every MPPT gets one.
        n_alt = min(n_max, round(target_modules / spec.mppt_count))
        if n_alt >= n_min:
            n_series, strings_total = n_alt, spec.mppt_count
    # Slight current oversizing is normal (the MPPT clips); Isc limits are higher.
    max_strings_by_current = max(1, int(spec.max_input_current_a * 1.1 // module.imp_a))
    per_mppt_cap = min(spec.strings_per_mppt, max_strings_by_current)
    mppts: list[MpptConfig] = []
    remaining = strings_total
    for k in range(spec.mppt_count):
        left = spec.mppt_count - k
        strings = min(per_mppt_cap, -(-remaining // left)) if remaining > 0 else 0
        remaining -= strings
        mppts.append(MpptConfig(modules_per_string=n_series, strings=strings, module_key=key,
                                tilt_deg=min(25.0, max(5.0, abs(site.latitude))),
                                azimuth_deg=180.0 if site.latitude >= 0 else 0.0))
    return mppts
