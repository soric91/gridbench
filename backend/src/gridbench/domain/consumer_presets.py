"""Ready-made consumers. Each one is defined at a reference demand `ref_kw` (its maximum) and is
scaled linearly to the power the user asks for: operating range, demand cap, motor ratings,
capacitor kvar and reactive windows all follow; PF and timings stay."""

from __future__ import annotations

import copy

ALL_DAY = dict(start="00:00", end="00:00")

PRESETS: dict[str, dict] = {
    # ------------------------------------------------------------------ residential / commercial
    "residencia_resistiva": dict(
        group="Residencial", label="Residencia resistiva",
        desc="Lo normal de una casa: FP 1, sin reactiva ni capacitiva, solo potencia activa.",
        ref_kw=4.0,
        cfg=dict(kind="residencial", min_kw=0.3, max_kw=4.0, peak_kw=6.0, pf_general=1.0)),
    "casa": dict(
        group="Residencial", label="Casa con electrodomésticos",
        desc="Perfil residencial FP 0,95 con nevera y bomba de agua: algo de reactiva inductiva.",
        ref_kw=3.5,
        cfg=dict(kind="residencial", min_kw=0.3, max_kw=3.5, peak_kw=6, pf_general=0.95,
                 motors=[dict(name="Nevera", count=1, kw=0.15, pf_full=0.75, efficiency=0.75,
                              load_min_pct=70, load_max_pct=100, on_s=900, off_s=1500, **ALL_DAY),
                         dict(name="Bomba de agua", count=1, kw=0.75, pf_full=0.8,
                              efficiency=0.8, load_min_pct=70, load_max_pct=95, on_s=180,
                              off_s=3600, start="06:00", end="22:00")])),
    "oficina_led": dict(
        group="Comercial", label="Oficina LED / cómputo",
        desc="Horario de oficina; de noche drivers LED, UPS y fuentes la dejan capacitiva (cuadrante IV).",
        ref_kw=20.0,
        cfg=dict(kind="comercial", min_kw=1.5, max_kw=20, peak_kw=30, pf_general=0.98,
                 windows=[dict(kind="capacitive", start="19:00", end="07:00",
                               kvar_min=1.0, kvar_max=2.5, change_s=300)])),
    "comercio": dict(
        group="Comercial", label="Comercio",
        desc="Local con aires acondicionados (arrancador suave) e iluminación; capacitivo de noche.",
        ref_kw=40.0,
        cfg=dict(kind="comercial", min_kw=5, max_kw=40, peak_kw=60, pf_general=0.92,
                 motors=[dict(name="Aire acondicionado", count=3, kw=5.5, pf_full=0.85,
                              efficiency=0.9, load_min_pct=60, load_max_pct=95, starter="soft",
                              on_s=1200, off_s=600, start="08:00", end="20:00")],
                 windows=[dict(kind="capacitive", start="20:00", end="07:00",
                               kvar_min=1, kvar_max=3, change_s=300)])),
    # ------------------------------------------------------------------ industrial
    "industria_resistiva": dict(
        group="Industrial", label="Industria resistiva (hornos)",
        desc="Hornos y calentadores por resistencia en turnos: FP ≈ 1, sin reactiva.",
        ref_kw=250.0,
        cfg=dict(kind="industrial", min_kw=30, max_kw=250, peak_kw=320, pf_general=1.0,
                 variation_s=60)),
    "industria": dict(
        group="Industrial", label="Industria general",
        desc="Turnos, compresores directos, bombas con variador, banco automático y soldadoras 9–12 h.",
        ref_kw=180.0,
        cfg=dict(kind="industrial", min_kw=40, max_kw=180, peak_kw=400, pf_general=0.9,
                 motors=[dict(name="Compresores", count=2, kw=37, pf_full=0.86, efficiency=0.93,
                              load_min_pct=55, load_max_pct=95, on_s=600, off_s=300,
                              start="06:00", end="22:00"),
                         dict(name="Bombas VFD", count=3, kw=15, starter="vfd",
                              load_min_pct=40, load_max_pct=90, off_s=0, **ALL_DAY)],
                 capacitors=dict(mode="auto", kvar=90, steps=6, target_pf=0.95, step_delay_s=30),
                 windows=[dict(kind="inductive", start="09:00", end="12:00",
                               kvar_min=10, kvar_max=40, change_s=20)])),
    "industria_sin_compensar": dict(
        group="Industrial", label="Industria sin compensar",
        desc="Motores directos sin banco de condensadores: FP 0,75–0,85, mucha reactiva inductiva (cuadrante I).",
        ref_kw=200.0,
        cfg=dict(kind="industrial", min_kw=30, max_kw=80, peak_kw=350, pf_general=0.9,
                 motors=[dict(name="Motores de proceso", count=6, kw=22, pf_full=0.85,
                              efficiency=0.92, load_min_pct=40, load_max_pct=85, on_s=900,
                              off_s=300, start="06:00", end="22:00")])),
    "industria_sobrecompensada": dict(
        group="Industrial", label="Industria sobrecompensada",
        desc="Banco fijo dimensionado a plena carga: fuera de turno, sin motores, queda capacitiva (cuadrante IV).",
        ref_kw=150.0,
        cfg=dict(kind="industrial", min_kw=20, max_kw=75, peak_kw=300, pf_general=0.88,
                 motors=[dict(name="Línea de producción", count=4, kw=18.5, pf_full=0.85,
                              efficiency=0.92, load_min_pct=60, load_max_pct=95, off_s=0,
                              start="06:00", end="18:00")],
                 capacitors=dict(mode="fixed", kvar=80, steps=4))),
    "planta_frio": dict(
        group="Industrial", label="Planta de frío",
        desc="Compresores de refrigeración 24 h con ciclos on/off y arranque suave; banco automático.",
        ref_kw=120.0,
        cfg=dict(kind="constante", min_kw=8, max_kw=12, peak_kw=200, pf_general=0.95,
                 motors=[dict(name="Compresores frío", count=3, kw=30, pf_full=0.86,
                              efficiency=0.93, load_min_pct=70, load_max_pct=100, starter="soft",
                              on_s=1200, off_s=600, **ALL_DAY)],
                 capacitors=dict(mode="auto", kvar=45, steps=3, target_pf=0.96, step_delay_s=45))),
    "bombeo": dict(
        group="Industrial", label="Estación de bombeo",
        desc="Solo motores con arranque directo: muy inductivo, FP bajo si trabajan a media carga.",
        ref_kw=60.0,
        cfg=dict(kind="constante", min_kw=0.5, max_kw=1.0, peak_kw=120, pf_general=0.95,
                 motors=[dict(name="Bombas", count=2, kw=30, pf_full=0.86, efficiency=0.93,
                              load_min_pct=45, load_max_pct=90, on_s=1800, off_s=900,
                              **ALL_DAY)])),
    "taller_soldadura": dict(
        group="Industrial", label="Taller de soldadura",
        desc="Soldadoras de arco: picos inductivos rápidos y variables en horario laboral.",
        ref_kw=60.0,
        cfg=dict(kind="comercial", min_kw=3, max_kw=35, peak_kw=90, pf_general=0.8,
                 variation_s=10, variability_pct=30,
                 windows=[dict(kind="inductive", start="07:00", end="17:00",
                               kvar_min=5, kvar_max=45, change_s=8)])),
}


def _scale(value: float, f: float, digits: int = 3) -> float:
    return round(value * f, digits)


def scaled_preset(key: str, power_kw: float | None) -> dict:
    """Config fields of a preset, scaled so its maximum demand equals `power_kw`."""
    preset = PRESETS[key]
    cfg = copy.deepcopy(preset["cfg"])
    if not power_kw:
        return cfg
    f = power_kw / preset["ref_kw"]
    for k in ("min_kw", "max_kw", "peak_kw"):
        cfg[k] = _scale(cfg[k], f)
    for m in cfg.get("motors", []):
        m["kw"] = max(0.05, _scale(m["kw"], f))
    if "capacitors" in cfg and "kvar" in cfg["capacitors"]:
        cfg["capacitors"]["kvar"] = _scale(cfg["capacitors"]["kvar"], f)
    for w in cfg.get("windows", []):
        w["kvar_min"], w["kvar_max"] = _scale(w["kvar_min"], f), _scale(w["kvar_max"], f)
    return cfg


def catalog() -> dict:
    """For the UI: group, label, description, reference power and the unscaled config."""
    return {k: {"group": p["group"], "label": p["label"], "desc": p["desc"],
                "ref_kw": p["ref_kw"], "cfg": p["cfg"]} for k, p in PRESETS.items()}
