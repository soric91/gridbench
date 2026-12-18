"""Switching devices (motorized breakers, contactors) by datasheet.

Each catalogue entry has ONE control method, the one its order reference provides:
  - "hardwired": orders and contacts are wires (DO/DI of a remote I/O or PLC); no Modbus.
  - "modbus":    a communication module is part of the reference (e.g. NSX MTc + BSCM + IFM/IFE);
                 orders and status only through its register map, no wired orders.
Sources: simuladores/docs/INVESTIGACION_MANIOBRA_TRAFOS.md.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class SwitchgearSpec(BaseModel):
    key: str
    brand: str
    model: str
    kind: str                                   # "MCCB + mando motorizado", "Contactor"
    control: Literal["hardwired", "modbus"]
    transports: list[str] = []                  # only for control == "modbus"
    default_unit_id: int = 1
    default_baud: int = 19200
    default_parity: Literal["N", "E", "O"] = "E"
    profile: str = ""                           # register map, only for "modbus"
    rated_a: list[float]                        # catalogue ratings In
    close_s: float = 0.0                        # order → contacts closed
    open_s: float = 0.0                         # order → contacts open
    min_cycle_s: float = 0.0                    # min time between closings (ops/min limit)
    maintained_only: bool = False               # coil: DO must stay on (contactor)
    can_trip: bool = True                       # has a protection / trip contact
    order_close: str = "Cierre"                 # terminal names on the datasheet
    order_open: str = "Apertura"
    contact_closed: str = "Aux"
    contact_tripped: str = ""
    voltage_class: Literal["lv", "mv"] = "lv"   # LV (≤1 kV) or MV busbar only
    legacy: bool = False                        # kept only for old scenarios
    notes: str = ""
    source: str = ""


_NSX_NOTES = ("Cierre < 80 ms, apertura < 600 ms (otras fuentes < 700 ms), máx. 4 maniobras/min. "
              "Tras disparo por falla eléctrica (SDE) el rearme es manual.")

_SWITCHGEAR = [
    SwitchgearSpec(
        key="schneider_nsx_mt", brand="Schneider Electric", model="ComPacT NSX100–630 + mando MT",
        kind="MCCB + mando motorizado", control="hardwired", rated_a=[100, 160, 250, 400, 630],
        close_s=0.08, open_s=0.6, min_cycle_s=15.0, order_close="A2", order_open="A4",
        contact_closed="OF", contact_tripped="SD",
        notes="Mando MT estándar: órdenes y contactos cableados (B4–A1 alimentación, L1 manual). "
              + _NSX_NOTES,
        source="Schneider ComPacT NSX catálogo, esquemas mando MT (A2, A4, B4, A1, L1, SDE); "
               "LV432641 tiempos de respuesta"),
    SwitchgearSpec(
        key="schneider_nsx_mtc_bscm", brand="Schneider Electric",
        model="ComPacT NSX100–630 + mando MTc + BSCM (IFM RTU / IFE TCP)",
        kind="MCCB + mando motorizado comunicante", control="modbus", transports=["rtu", "tcp"],
        profile="schneider_bscm", rated_a=[100, 160, 250, 400, 630],
        close_s=0.08, open_s=0.6, min_cycle_s=15.0, contact_closed="OF", contact_tripped="SD",
        notes="Órdenes solo por Modbus: buffer de comandos registro 8000 (904 abrir, 905 cerrar), "
              "estado del comando 8021, estado OF/SD/SDE registro 32001. IFM = Modbus RTU, "
              "IFE = Modbus TCP. " + _NSX_NOTES,
        source="Schneider DOCA0384 PacT Modbus guide (command interface, BSCM); "
               "Compact NSX Modbus guide, standard dataset 32001"),
    SwitchgearSpec(
        key="abb_tmax_xt_moe", brand="ABB", model="SACE Tmax XT2–XT5 + mando MOE",
        kind="MCCB + mando motorizado", control="hardwired", rated_a=[160, 250, 400, 630],
        contact_closed="Q (aux)", contact_tripped="SY (disparo)",
        notes="MOE estándar: mando cableado. La variante MOE-E + Ekip Com (Modbus TCP 502) "
              "exige Ekip Touch en Remote; su mapa no se ha obtenido. Tiempos de maniobra no "
              "publicados en lo revisado.",
        source="ABB Tmax XT catálogo y manual 1SDH001456R0002"),
    SwitchgearSpec(
        key="siemens_3va_seo520", brand="Siemens", model="SENTRON 3VA + mando SEO520",
        kind="MCCB + mando motorizado", control="hardwired", rated_a=[160, 250, 400, 630],
        contact_closed="HS (aux)", contact_tripped="AS (alarma)",
        notes="SEO520 estándar: mando cableado. La variante comunicante (SEO-COM → COM060 → "
              "COM800/COM100, Modbus TCP) no está modelada: mapa no obtenido.",
        source="Siemens manual de comunicación 3VA (2015-11)"),
    SwitchgearSpec(
        key="schneider_mtz2_xf_mx", brand="Schneider Electric",
        model="MasterPacT MTZ2/MTZ3 (ACB) + MCH + XF + MX",
        kind="ACB totalizador + mando eléctrico", control="hardwired",
        rated_a=[800, 1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, 6300],
        close_s=0.08, open_s=0.055, min_cycle_s=4.0,
        order_close="XF (bobina de cierre)", order_open="MX (bobina de apertura)",
        contact_closed="OF (aux)", contact_tripped="SDE (disparo)",
        notes="Cierre XF 70–80 ms, apertura MX 55 ms, motor MCH recarga el resorte en 3–4 s: "
              "Schneider pide esperar ≥ 4 s tras abrir antes de mandar XF. Tras disparo (SDE) "
              "rearme manual. La versión comunicante (MicroLogic X + IFM/IFE, Modbus) no está "
              "modelada: mapa no obtenido.",
        source="Schneider catálogo MasterPacT MTZ 0614CT1701 (accesorios de mando); guía MTZ1 "
               "0614IB1702"),
    SwitchgearSpec(
        key="abb_emax2_yc_yo", brand="ABB", model="SACE Emax 2 E2.2–E6.2 (ACB) + M + YC + YO",
        kind="ACB totalizador + mando eléctrico", control="hardwired",
        rated_a=[800, 1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, 6300],
        close_s=0.05, open_s=0.055, min_cycle_s=10.0,
        order_close="YC (bobina de cierre)", order_open="YO (bobina de apertura)",
        contact_closed="Q/1 (aux)", contact_tripped="S51 (disparo)",
        notes="YC 50 ms; YO 55 ms en E2.2–E6.2 (35 ms en E1.2); pulso mínimo 100 ms. Motor M "
              "carga resortes en 5–10 s (contacto S33 M/1). Ekip Com Modbus no modelado: mapa no "
              "obtenido.",
        source="ABB SACE Emax 2 manual de accesorios eléctricos (YC/YO/M); catálogo "
               "1SDC200023D0209"),
    SwitchgearSpec(
        key="schneider_tesys_lc1d", brand="Schneider Electric",
        model="TeSys D/Deca LC1D (bobina 24 VDC)", kind="Contactor", control="hardwired",
        rated_a=[9, 12, 18, 25, 32, 40, 50, 65, 80, 95, 115, 150], maintained_only=True,
        can_trip=False, order_close="A1–A2 (bobina)", order_open="", contact_closed="13–14 (NA)",
        notes="Bobina mantenida: con la salida en 1 cierra, en 0 abre. Sin protección ni disparo "
              "(va con relé térmico o interruptor aguas arriba). Contactos aux 1NA+1NC.",
        source="Schneider LC1D40ABD / LC1D256BD fichas"),
    SwitchgearSpec(
        key="gridbench_generic", brand="GridBench", model="Genérico (coils + DI 24 V)",
        kind="Interruptor genérico", control="modbus", transports=["tcp", "rtu"],
        default_baud=9600, default_parity="N", profile="gridbench_breaker",
        rated_a=[250], legacy=True,
        notes="Solo para escenarios anteriores: elige una referencia real.", source="GridBench"),
    SwitchgearSpec(
        key="abb_vd4_ref615", brand="ABB", model="VD4 12/17,5 kV + relé REF615 (Modbus TCP/RTU)",
        kind="Interruptor de vacío MT + relé de protección", control="modbus",
        transports=["tcp", "rtu"], default_unit_id=1, profile="abb_ref615", voltage_class="mv",
        rated_a=[630, 1250, 1600, 2000, 2500, 3150], close_s=0.06, open_s=0.045,
        min_cycle_s=10.0,
        notes="El SCADA manda y lee a través del REF615 (el VD4 se cablea al relé). Mapa oficial "
              "1MRS756581 C: coils 2052/2053 directo, 2048/2049+2051 SBO, 2060 reset. 51P-1 "
              "simulado a 1,2 × In, 2 s (ajuste de usuario VERIFICAR). Tiempos VD4: cierre ≈ 60 ms, "
              "apertura ≈ 45 ms, recarga resorte ≤ 10 s (VERIFICAR por variante).",
        source="ABB REF615 Modbus Point List Manual 1MRS756581 C; catálogo VD4"),
]

SWITCHGEAR: dict[str, SwitchgearSpec] = {s.key: s for s in _SWITCHGEAR}
DEFAULT_SWITCHGEAR = "schneider_nsx_mt"
