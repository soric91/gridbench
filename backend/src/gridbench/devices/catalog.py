"""Device catalog: datasheet parameters of inverters and meters.

Values come from public datasheets of each family (rounded). They are good enough for
realistic simulation; any address/number marked VERIFICAR in the register maps must be
checked against the manufacturer document of the exact firmware before field use.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class InverterSpec(BaseModel):
    key: str
    brand: str
    model: str
    profile: str  # register map: huawei | sungrow | solis | growatt | sunspec
    rated_kw: float
    max_kw: float
    max_kva: float
    ac_phases: int = Field(ge=1, le=3)
    ac_nominal_v: float  # L-L for three-phase, terminal voltage for single-phase
    neutral_required: bool = False
    mppt_count: int
    strings_per_mppt: int
    dc_max_v: float
    mppt_min_v: float
    mppt_max_v: float
    start_v: float
    max_input_current_a: float  # per MPPT
    eta_max: float  # fraction
    transports: list[str]  # "tcp" and/or "rtu" — TCP has priority when available
    default_unit_id: int = 1
    tcp_via: str = ""  # e.g. "SDongleA-05", "WiNet-S", "nativo"
    v_min_pu: float = 0.85
    v_max_pu: float = 1.10
    reconnect_s: float = 60.0
    notes: str = ""


class MeterSpec(BaseModel):
    key: str
    brand: str
    model: str
    profile: str
    systems: list[str]
    max_direct_v_ln: float
    max_direct_a: float
    supports_ct: bool
    supports_pt: bool
    transports: list[str]
    default_unit_id: int = 1
    default_baud: int = 9600
    default_parity: str = "N"
    notes: str = ""


def _inv(**kw) -> InverterSpec:
    return InverterSpec(**kw)


_HUAWEI = dict(brand="Huawei", profile="huawei", transports=["tcp", "rtu"])
_SUNGROW = dict(brand="Sungrow", profile="sungrow", transports=["tcp", "rtu"])
_SOLIS = dict(brand="Solis", profile="solis", transports=["rtu"],
              notes="El datalogger Solis no expone Modbus TCP: solo RS-485")
_GROWATT = dict(brand="Growatt", profile="growatt", transports=["rtu"],
                notes="ShineWiFi/ShineLAN son de nube: Modbus solo por RS-485")

_INV: list[InverterSpec] = [
    # ---------------- Huawei (P1, ~39 % LATAM) ----------------
    _inv(key="huawei_sun2000_5ktl_l1", model="SUN2000-5KTL-L1", rated_kw=5, max_kw=5.5,
         max_kva=5.5, ac_phases=1, ac_nominal_v=220, mppt_count=2, strings_per_mppt=1,
         dc_max_v=600, mppt_min_v=90, mppt_max_v=560, start_v=120, max_input_current_a=12.5,
         eta_max=0.984, tcp_via="SDongleA-05", **_HUAWEI),
    _inv(key="huawei_sun2000_76ktl_usl0", model="SUN2000-7.6KTL-USL0", rated_kw=7.6,
         max_kw=7.6, max_kva=7.6, ac_phases=1, ac_nominal_v=240, mppt_count=2,
         strings_per_mppt=2, dc_max_v=600, mppt_min_v=90, mppt_max_v=560, start_v=120,
         max_input_current_a=12.5, eta_max=0.983, tcp_via="SDongleA-05",
         notes="Split-phase 120/240 V, conexión L-L 240 V", **_HUAWEI),
    _inv(key="huawei_sun2000_10ktl_m1", model="SUN2000-10KTL-M1", rated_kw=10, max_kw=11,
         max_kva=11, ac_phases=3, ac_nominal_v=400, mppt_count=2, strings_per_mppt=1,
         dc_max_v=1100, mppt_min_v=140, mppt_max_v=980, start_v=200, max_input_current_a=11,
         eta_max=0.986, tcp_via="SDongleA-05", **_HUAWEI),
    _inv(key="huawei_sun2000_100ktl_m1", model="SUN2000-100KTL-M1", rated_kw=100,
         max_kw=110, max_kva=110, ac_phases=3, ac_nominal_v=400, mppt_count=10,
         strings_per_mppt=2, dc_max_v=1100, mppt_min_v=200, mppt_max_v=1000, start_v=200,
         max_input_current_a=26, eta_max=0.988, tcp_via="SmartLogger3000 / SDongle", **_HUAWEI),
    _inv(key="huawei_sun2000_100ktl_ush0", model="SUN2000-100KTL-USH0", rated_kw=100,
         max_kw=100, max_kva=100, ac_phases=3, ac_nominal_v=480, mppt_count=6,
         strings_per_mppt=3, dc_max_v=1100, mppt_min_v=200, mppt_max_v=1000, start_v=200,
         max_input_current_a=26, eta_max=0.988, tcp_via="SmartLogger3000",
         notes="Variante 480 V — ficha aproximada, VERIFICAR", **_HUAWEI),
    _inv(key="huawei_sun2000_330ktl_h1", model="SUN2000-330KTL-H1", rated_kw=300,
         max_kw=330, max_kva=330, ac_phases=3, ac_nominal_v=800, mppt_count=6,
         strings_per_mppt=4, dc_max_v=1500, mppt_min_v=500, mppt_max_v=1500, start_v=550,
         max_input_current_a=65, eta_max=0.990, tcp_via="SmartLogger3000", **_HUAWEI),
    # ---------------- Sungrow (P1, ~18 %) ----------------
    _inv(key="sungrow_sg5_0rs", model="SG5.0RS", rated_kw=5, max_kw=5, max_kva=5,
         ac_phases=1, ac_nominal_v=230, mppt_count=2, strings_per_mppt=1, dc_max_v=600,
         mppt_min_v=40, mppt_max_v=560, start_v=50, max_input_current_a=16, eta_max=0.977,
         tcp_via="WiNet-S", **_SUNGROW),
    _inv(key="sungrow_sg10rt", model="SG10RT", rated_kw=10, max_kw=11, max_kva=11,
         ac_phases=3, ac_nominal_v=400, mppt_count=2, strings_per_mppt=1, dc_max_v=1100,
         mppt_min_v=160, mppt_max_v=1000, start_v=180, max_input_current_a=25, eta_max=0.985,
         tcp_via="WiNet-S", **_SUNGROW),
    _inv(key="sungrow_sg110cx", model="SG110CX", rated_kw=110, max_kw=110, max_kva=110,
         ac_phases=3, ac_nominal_v=400, mppt_count=9, strings_per_mppt=2, dc_max_v=1100,
         mppt_min_v=200, mppt_max_v=1000, start_v=250, max_input_current_a=26, eta_max=0.987,
         tcp_via="Logger1000 / Ethernet", **_SUNGROW),
    _inv(key="sungrow_sg125hv", model="SG125HV", rated_kw=125, max_kw=125, max_kva=125,
         ac_phases=3, ac_nominal_v=600, mppt_count=1, strings_per_mppt=18, dc_max_v=1500,
         mppt_min_v=860, mppt_max_v=1450, start_v=900, max_input_current_a=148,
         eta_max=0.989, tcp_via="Logger1000", **_SUNGROW),
    _inv(key="sungrow_sg350hx", model="SG350HX", rated_kw=320, max_kw=352, max_kva=352,
         ac_phases=3, ac_nominal_v=800, mppt_count=12, strings_per_mppt=2, dc_max_v=1500,
         mppt_min_v=500, mppt_max_v=1500, start_v=550, max_input_current_a=30,
         eta_max=0.9901, tcp_via="Logger1000", **_SUNGROW),
    # ---------------- Solis (P1, ~11 %) ----------------
    _inv(key="solis_s6_gr1p5k", model="S6-GR1P5K", rated_kw=5, max_kw=5.5, max_kva=5.5,
         ac_phases=1, ac_nominal_v=220, mppt_count=2, strings_per_mppt=1, dc_max_v=600,
         mppt_min_v=90, mppt_max_v=520, start_v=120, max_input_current_a=16, eta_max=0.977,
         **_SOLIS),
    _inv(key="solis_s5_gc50k", model="S5-GC50K", rated_kw=50, max_kw=55, max_kva=55,
         ac_phases=3, ac_nominal_v=400, mppt_count=5, strings_per_mppt=2, dc_max_v=1100,
         mppt_min_v=180, mppt_max_v=1000, start_v=195, max_input_current_a=32, eta_max=0.987,
         **_SOLIS),
    _inv(key="solis_255k_ehv_5g", model="Solis-255K-EHV-5G", rated_kw=255, max_kw=255,
         max_kva=255, ac_phases=3, ac_nominal_v=800, mppt_count=12, strings_per_mppt=2,
         dc_max_v=1500, mppt_min_v=500, mppt_max_v=1500, start_v=550,
         max_input_current_a=30, eta_max=0.990, **_SOLIS),
    # ---------------- Growatt (P1, ~10 %) ----------------
    _inv(key="growatt_min_6000tl_x", model="MIN 6000TL-X", rated_kw=6, max_kw=6, max_kva=6,
         ac_phases=1, ac_nominal_v=230, mppt_count=2, strings_per_mppt=1, dc_max_v=550,
         mppt_min_v=80, mppt_max_v=550, start_v=100, max_input_current_a=13.5,
         eta_max=0.986, **_GROWATT),
    _inv(key="growatt_mid_30ktl3_x", model="MID 30KTL3-X", rated_kw=30, max_kw=33,
         max_kva=33, ac_phases=3, ac_nominal_v=400, mppt_count=3, strings_per_mppt=2,
         dc_max_v=1100, mppt_min_v=200, mppt_max_v=1000, start_v=250,
         max_input_current_a=25, eta_max=0.986, **_GROWATT),
    _inv(key="growatt_max_100ktl3_x_lv", model="MAX 100KTL3-X LV", rated_kw=100,
         max_kw=110, max_kva=110, ac_phases=3, ac_nominal_v=400, mppt_count=4,
         strings_per_mppt=4, dc_max_v=1100, mppt_min_v=200, mppt_max_v=1000, start_v=250,
         max_input_current_a=32, eta_max=0.988, **_GROWATT),
    # ---------------- SunSpec nativo: Fronius / SMA ----------------
    _inv(key="fronius_primo_76_1", brand="Fronius", model="Primo 7.6-1 208-240",
         profile="sunspec", rated_kw=7.6, max_kw=7.6, max_kva=7.6, ac_phases=1,
         ac_nominal_v=240, mppt_count=2, strings_per_mppt=2, dc_max_v=600, mppt_min_v=80,
         mppt_max_v=600, start_v=80, max_input_current_a=18, eta_max=0.968,
         transports=["tcp", "rtu"], tcp_via="nativo (Datamanager)"),
    _inv(key="fronius_symo_15_480", brand="Fronius", model="Symo 15.0-3 480",
         profile="sunspec", rated_kw=15, max_kw=15, max_kva=15, ac_phases=3,
         ac_nominal_v=480, mppt_count=2, strings_per_mppt=3, dc_max_v=1000, mppt_min_v=200,
         mppt_max_v=800, start_v=200, max_input_current_a=33, eta_max=0.981,
         transports=["tcp", "rtu"], tcp_via="nativo (Datamanager)"),
    _inv(key="fronius_tauro_100", brand="Fronius", model="Tauro 100-3-D", profile="sunspec",
         rated_kw=100, max_kw=100, max_kva=100, ac_phases=3, ac_nominal_v=400, mppt_count=3,
         strings_per_mppt=6, dc_max_v=1000, mppt_min_v=200, mppt_max_v=800, start_v=200,
         max_input_current_a=134, eta_max=0.986, transports=["tcp"], tcp_via="nativo"),
    _inv(key="sma_sb_60_us", brand="SMA", model="Sunny Boy 6.0-US", profile="sunspec",
         rated_kw=6, max_kw=6, max_kva=6, ac_phases=1, ac_nominal_v=240, mppt_count=3,
         strings_per_mppt=1, dc_max_v=600, mppt_min_v=100, mppt_max_v=550, start_v=125,
         max_input_current_a=10, eta_max=0.971, transports=["tcp"], default_unit_id=126,
         tcp_via="nativo"),
    _inv(key="sma_stp_110_60", brand="SMA", model="Sunny Tripower CORE2 STP 110-60",
         profile="sunspec", rated_kw=110, max_kw=110, max_kva=110, ac_phases=3,
         ac_nominal_v=400, mppt_count=12, strings_per_mppt=2, dc_max_v=1100, mppt_min_v=200,
         mppt_max_v=1000, start_v=250, max_input_current_a=26, eta_max=0.986,
         transports=["tcp"], default_unit_id=126, tcp_via="nativo"),
    _inv(key="sma_shp_150_20", brand="SMA", model="Sunny Highpower PEAK3 150-20",
         profile="sunspec", rated_kw=150, max_kw=150, max_kva=150, ac_phases=3,
         ac_nominal_v=600, mppt_count=1, strings_per_mppt=24, dc_max_v=1500, mppt_min_v=880,
         mppt_max_v=1450, start_v=880, max_input_current_a=180, eta_max=0.991,
         transports=["tcp"], default_unit_id=126, tcp_via="nativo"),
    # ---------------- Centrales utility-scale (MW, 1500 V CC, salida BT a trafo MT) ----------------
    # SMA Sunny Central UP: ficha SC4xxxUP-DS-en-33. 1 entrada MPPT central, 4750 A CC.
    # Comunicación de ficha: Ethernet, Modbus Server/Client. Mapa: perfil SunSpec de SMA
    # (unit ID SunSpec = SMA + 123 = 126) — modelos exactos del SC UP VERIFICAR.
    _inv(key="sma_sc4000up", brand="SMA", model="Sunny Central 4000 UP", profile="sunspec",
         rated_kw=4000, max_kw=4000, max_kva=4000, ac_phases=3, ac_nominal_v=600,
         mppt_count=1, strings_per_mppt=360, dc_max_v=1500, mppt_min_v=880, mppt_max_v=1325,
         start_v=1030, max_input_current_a=4750, eta_max=0.988, transports=["tcp"],
         default_unit_id=126, tcp_via="nativo", v_min_pu=0.80, v_max_pu=1.20,
         notes="Central. 4000 kVA a 35 °C (3600 a 50 °C). Mapa SunSpec VERIFICAR para SC UP."),
    _inv(key="sma_sc4200up", brand="SMA", model="Sunny Central 4200 UP", profile="sunspec",
         rated_kw=4200, max_kw=4200, max_kva=4200, ac_phases=3, ac_nominal_v=630,
         mppt_count=1, strings_per_mppt=360, dc_max_v=1500, mppt_min_v=921, mppt_max_v=1325,
         start_v=1071, max_input_current_a=4750, eta_max=0.988, transports=["tcp"],
         default_unit_id=126, tcp_via="nativo", v_min_pu=0.80, v_max_pu=1.20,
         notes="Central. 4200 kVA a 35 °C (3780 a 50 °C). Mapa SunSpec VERIFICAR para SC UP."),
    _inv(key="sma_sc4600up", brand="SMA", model="Sunny Central 4600 UP", profile="sunspec",
         rated_kw=4600, max_kw=4600, max_kva=4600, ac_phases=3, ac_nominal_v=690,
         mppt_count=1, strings_per_mppt=360, dc_max_v=1500, mppt_min_v=1003, mppt_max_v=1325,
         start_v=1153, max_input_current_a=4750, eta_max=0.989, transports=["tcp"],
         default_unit_id=126, tcp_via="nativo", v_min_pu=0.80, v_max_pu=1.10,
         notes="Central. 4600 kVA a 35 °C (4140 a 50 °C). Mapa SunSpec VERIFICAR para SC UP."),
    # Sungrow: fichas SG3125HV-31/32 V19 y SG3300UD/SG4400UD V21. Comunicación: RS485, Ethernet.
    # Mapa: protocolo Modbus Sungrow (familia string); el de centrales VERIFICAR.
    _inv(key="sungrow_sg3125hv_31", model="SG3125HV-31", rated_kw=3125, max_kw=3437,
         max_kva=3437, ac_phases=3, ac_nominal_v=630, mppt_count=2, strings_per_mppt=150,
         dc_max_v=1500, mppt_min_v=915, mppt_max_v=1300, start_v=915,
         max_input_current_a=1998, eta_max=0.99, tcp_via="nativo", **{**_SUNGROW,
         "notes": "Central. 3125 kVA a 50 °C, 3437 a 45 °C. 3997 A CC total (por MPPT VERIFICAR)."}),
    _inv(key="sungrow_sg3125hv_32", model="SG3125HV-32", rated_kw=3125, max_kw=3437,
         max_kva=3437, ac_phases=3, ac_nominal_v=660, mppt_count=2, strings_per_mppt=150,
         dc_max_v=1500, mppt_min_v=960, mppt_max_v=1300, start_v=960,
         max_input_current_a=1998, eta_max=0.99, tcp_via="nativo", **{**_SUNGROW,
         "notes": "Central. 3125 kVA a 50 °C, 3437 a 45 °C. 3997 A CC total (por MPPT VERIFICAR)."}),
    _inv(key="sungrow_sg3300ud", model="SG3300UD", rated_kw=3300, max_kw=3399, max_kva=3399,
         ac_phases=3, ac_nominal_v=630, mppt_count=3, strings_per_mppt=110, dc_max_v=1500,
         mppt_min_v=895, mppt_max_v=1500, start_v=915, max_input_current_a=1435,
         eta_max=0.99, tcp_via="nativo", **{**_SUNGROW,
         "notes": "Modular. 3300 kVA a 45 °C, 3399 a 40 °C. Arranque VERIFICAR."}),
    _inv(key="sungrow_sg4400ud", model="SG4400UD", rated_kw=4400, max_kw=4532, max_kva=4532,
         ac_phases=3, ac_nominal_v=630, mppt_count=4, strings_per_mppt=110, dc_max_v=1500,
         mppt_min_v=895, mppt_max_v=1500, start_v=915, max_input_current_a=1435,
         eta_max=0.99, tcp_via="nativo", **{**_SUNGROW,
         "notes": "Modular. 4400 kVA a 45 °C, 4532 a 40 °C. Arranque VERIFICAR."}),
]

_METERS: list[MeterSpec] = [
    MeterSpec(key="chint_dtsu666", brand="Chint", model="DTSU666 (y -H Huawei)",
              profile="chint_dtsu666", systems=["3P4W", "3P3W", "1P3W"],
              max_direct_v_ln=264, max_direct_a=80, supports_ct=True, supports_pt=True,
              transports=["rtu"],
              notes="Holding FC3 float32 escalado (×0,1 V; ×0,001 A; ×0,1 W). Valores en "
                    "secundario: el SCADA multiplica por IrAt/UrAt — VERIFICAR"),
    MeterSpec(key="chint_ddsu666", brand="Chint", model="DDSU666 (y -H Huawei)",
              profile="chint_ddsu666", systems=["1P2W"], max_direct_v_ln=264,
              max_direct_a=60, supports_ct=False, supports_pt=False, transports=["rtu"],
              notes="Holding FC3 float32 en unidades (V, A, kW) — VERIFICAR"),
    MeterSpec(key="eastron_sdm630", brand="Eastron", model="SDM630-Modbus V2 / MCT",
              profile="eastron_sdm630", systems=["3P4W", "3P3W", "1P3W", "1P2W"],
              max_direct_v_ln=289, max_direct_a=100, supports_ct=True, supports_pt=True,
              transports=["rtu"], notes="Input FC4 float32 ABCD; en primario (versión MCT)"),
    MeterSpec(key="eastron_sdm120", brand="Eastron", model="SDM120-Modbus",
              profile="eastron_sdm120", systems=["1P2W"], max_direct_v_ln=276,
              max_direct_a=45, supports_ct=False, supports_pt=False, transports=["rtu"]),
    MeterSpec(key="schneider_pm5560", brand="Schneider", model="PowerLogic PM5560",
              profile="schneider_pm5xxx", systems=["3P4W", "3P3W", "1P3W", "1P2W", "SWER"],
              max_direct_v_ln=400, max_direct_a=10, supports_ct=True, supports_pt=True,
              transports=["tcp", "rtu"], default_baud=19200, default_parity="E",
              notes="Holding FC3 float32, documentación base 1 (dirección−1). Valores en "
                    "primario (TP/TC configurados en el equipo)"),
    MeterSpec(key="emsitech_p2000d_160", brand="EmsiTech", model="P2000-D 160A (B2000)",
              profile="emsitech_b2000", systems=["3P4W", "1P3W", "1P2W"], max_direct_v_ln=277,
              max_direct_a=160, supports_ct=False, supports_pt=False, transports=["rtu"],
              notes="Emsi Technologies Colombia. 3 elementos: en 1P3W usa 2 elementos + neutro, en 1P2W uno. Directo 10(160) A, 65/112–277/480 V, clase 1. "
                    "Ficha: DLMS, IEC 62056-21 o MODBUS. Mapa 'MODBUS B2000 OBIS': holding "
                    "float32, direcciones hex (0x8010 energía, 0xA612 tiempo real). FC, orden de "
                    "palabras, unidades y parámetros serie no documentados — VERIFICAR"),
    MeterSpec(key="emsitech_p2000t", brand="EmsiTech", model="P2000-T (B2000, TC/TP)",
              profile="emsitech_b2000", systems=["3P4W", "1P3W", "1P2W"], max_direct_v_ln=277,
              max_direct_a=10, supports_ct=True, supports_pt=True, transports=["rtu"],
              notes="Semidirecto (TC) o indirecto (TC+TP), 1(10) A, 57,7/100–277/480 V, clase "
                    "0,2S/0,5S. La ficha solo declara DLMS: Modbus con el mapa B2000 es "
                    "suposición — VERIFICAR con el proveedor"),
    MeterSpec(key="siemens_pac3200", brand="Siemens", model="SENTRON PAC3200",
              profile="siemens_pac3200", systems=["3P4W", "3P3W", "1P3W", "1P2W"],
              max_direct_v_ln=400, max_direct_a=5, supports_ct=True, supports_pt=True,
              transports=["tcp", "rtu"], default_baud=19200, default_parity="E",
              notes="Manual A5E01168664B-04 tabla 3-6: FC03/FC04, offset = dirección, float32 "
                    "en primario; energías Double 64 bit en Wh (801…840). TCP 502 nativo; RTU "
                    "con módulo PAC RS485. Se reporta todo en tarifa 1"),
    MeterSpec(key="gavazzi_em24_e1", brand="Carlo Gavazzi", model="EM24-DIN AV5 E1 (Ethernet)",
              profile="gavazzi_em24", systems=["3P4W", "3P3W", "1P2W"], max_direct_v_ln=277,
              max_direct_a=5, supports_ct=True, supports_pt=True, transports=["tcp"],
              notes="Protocolo EM24_E1 rev 1.2: FC03/FC04, INT32 con palabras LSW→MSW; V×10, "
                    "A×1000, W×10, PF×1000 (− = capacitivo), Hz×10, kWh×10. Valores en primario"),
    MeterSpec(key="janitza_umg96rm", brand="Janitza", model="UMG 96RM",
              profile="janitza_umg96rm", systems=["3P4W", "3P3W", "1P3W", "1P2W"],
              max_direct_v_ln=277, max_direct_a=5, supports_ct=True, supports_pt=True,
              transports=["rtu", "tcp"], default_baud=115200, default_parity="N",
              notes="Manual 33.03.156: FC03 float32 big-endian 19000…19120 (energías en Wh); "
                    "RS485 8N2 de fábrica 115,2 kbps. TCP en las variantes -E/-PN (puerto 502)"),
]

INVERTERS: dict[str, InverterSpec] = {s.key: s for s in _INV}
METERS: dict[str, MeterSpec] = {s.key: s for s in _METERS}


class SensorSpec(BaseModel):
    """Weather / irradiance sensor. `measures`: poa, ambient, module, body, rh, wind."""

    key: str
    brand: str
    model: str
    kind: str            # "Piranómetro", "Celda de referencia", "Sonda T/HR", ...
    profile: str
    measures: list[str]
    transports: list[str]
    default_unit_id: int = 1
    default_baud: int = 9600
    default_parity: str = "N"
    irradiance_class: str = ""   # ISO 9060:2018 / IEC 61724-1 class
    notes: str = ""
    source: str = ""             # document the register map was taken from


_SENSORS = [
    SensorSpec(key="kipp_smp10", brand="Kipp & Zonen (OTT HydroMet)", model="SMP10",
               kind="Piranómetro termopila", profile="kipp_smp",
               measures=["poa", "body"], transports=["rtu"], default_baud=19200,
               default_parity="E", irradiance_class="ISO 9060 Spectrally flat Class A",
               notes="Estándar en plantas utility. Input FC4: PDU 5 irradiancia compensada "
                     "W/m² (int16, ÷10^IO_SCALE_FACTOR, reg 4 = 0), PDU 8 temperatura del "
                     "cuerpo 0,1 °C. No mide temperatura ambiente: se instala con una sonda.",
               source="Kipp & Zonen SMP Modbus manual / SMP12 Modbus appendix V230731"),
    SensorSpec(key="kipp_smp3", brand="Kipp & Zonen (OTT HydroMet)", model="SMP3",
               kind="Piranómetro termopila", profile="kipp_smp",
               measures=["poa", "body"], transports=["rtu"], default_baud=19200,
               default_parity="E", irradiance_class="ISO 9060 Class C",
               notes="Mismo mapa Modbus que SMP10 (familia SMP), clase menor y más económico.",
               source="Kipp & Zonen SMP Modbus manual"),
    SensorSpec(key="seven_3s_is_at", brand="SEVEN Sensor", model="3S-IS + 3S-AT + 3S-MT",
               kind="Celda de referencia + T ambiente + T módulo", profile="seven_3s",
               measures=["poa", "body", "ambient", "module", "rh", "wind"],
               transports=["rtu"], irradiance_class="IEC 61724-1 Class A (celda Si)",
               notes="La que integra Huawei SmartLogger como EMI. Input FC4: 12 irradiancia "
                     "0,1 W/m², 15 T celda, 21 T externa 1 (ambiente), 29 T externa 2 (módulo) "
                     "0,1 °C int16, 33 HR %, 52 dir. viento °, 53 viento 0,01 m/s.",
               source="SEVEN Sensor — Setting Instructions for Huawei Weather Station, tabla 2"),
    SensorSpec(key="huawei_emi", brand="Huawei", model="EMI vía SmartLogger3000",
               kind="Estación EMI (Environmental Monitoring Instrument)", profile="huawei_emi",
               measures=["poa", "ghi", "ambient", "module", "wind"], transports=["tcp"],
               default_unit_id=1,
               notes="Leída a través del SmartLogger por Modbus TCP (puerto 502): unit id = "
                     "dirección RS-485 de la EMI. Holding FC03: 40031 viento ×10 m/s, 40032 "
                     "dirección °, 40033 T módulo ×10 °C, 40034 T ambiente ×10 °C, 40035 "
                     "irradiancia ×10 W/m² (I16), 40036 irradiación diaria U32 ×1000 MJ/m², "
                     "40038 irradiancia 2, 40039 irradiación 2 MJ/m², 40041-40042 custom, "
                     "40043/40045 irradiación diaria U32 ×1000 kWh/m². Irradiancia 2 = sensor "
                     "horizontal (GHI). Comparte puerto con los inversores Huawei si se le da "
                     "el mismo puerto TCP y otro unit id.",
               source="Huawei SmartLogger ModBus Interface Definitions, Issue 35 (2020-02-20), "
                      "§2.3 tabla 2-4"),
    SensorSpec(key="renke_rs_ra_n01", brand="Renke (RS)", model="RS-RA-N01-AL",
               kind="Piranómetro fotoeléctrico (bajo costo)", profile="renke_ra",
               measures=["poa"], transports=["rtu"], default_baud=4800,
               irradiance_class="Sin clase ISO (±5 %)",
               notes="Muy usado en plantas pequeñas/C&I. FC03/04 reg 0x0000 irradiancia W/m² "
                     "(uint16 sin escala), 0x0052 desviación W/m² (R/W), 0x07D0 dirección, "
                     "0x07D1 baudios. 4800 8N1 por defecto.",
               source="Renke PR-300/RS-RA-N01 manual, §4.3 register addresses"),
    SensorSpec(key="renke_rs_ws_n01", brand="Renke (RS)", model="RS-WS-N01-2",
               kind="Sonda temperatura ambiente + humedad", profile="renke_ws",
               measures=["ambient", "rh"], transports=["rtu"], default_baud=4800,
               notes="Pareja típica del RS-RA. FC03/04 reg 0 humedad 0,1 %HR, reg 1 "
                     "temperatura 0,1 °C (int16 complemento a 2) — VERIFICAR con el manual "
                     "del lote; 4800 8N1.",
               source="Mapa habitual de transmisores Renke RS-WS (no verificado en manual)"),
]

SENSORS: dict[str, SensorSpec] = {s.key: s for s in _SENSORS}


class BessSpec(BaseModel):
    """Utility-scale BESS container (battery + PCS). Public datasheet figures, rounded."""

    key: str
    brand: str
    model: str
    profile: str  # register map: sunspec_bess | huawei_luna2000 | sungrow_powertitan
    chemistry: str = "LFP"
    energy_kwh: float          # nameplate DC energy (new, SOH 100 %)
    power_kw: float            # rated AC charge / discharge power (PCS)
    max_kva: float
    ac_nominal_v: float        # PCS terminal voltage, line-to-line
    ac_phases: int = 3
    cells_series: int          # LFP cells in series per rack (3.2 V nominal each)
    eta_roundtrip: float = 0.90
    transports: list[str]
    default_unit_id: int = 1
    tcp_via: str = ""
    illustrative: bool = True  # register map not checked against the vendor manual
    notes: str = ""


_ILLUSTRATIVE = ("Mapa ilustrativo, VERIFICAR contra el manual del fabricante. Capacidad y "
                 "potencia redondeadas de fichas públicas.")

_BESS: list[BessSpec] = [
    BessSpec(key="sunspec_bess_1mwh", brand="Genérico SunSpec", model="BESS 1 MWh / 500 kW",
             profile="sunspec_bess", energy_kwh=1000, power_kw=500, max_kva=550,
             ac_nominal_v=400, cells_series=260, transports=["tcp"], tcp_via="nativo",
             notes="Modelos SunSpec 1, 701, 713, 802 y control 704. " + _ILLUSTRATIVE),
    BessSpec(key="sunspec_bess_4mwh", brand="Genérico SunSpec", model="BESS 4 MWh / 2 MW",
             profile="sunspec_bess", energy_kwh=4000, power_kw=2000, max_kva=2200,
             ac_nominal_v=690, cells_series=416, transports=["tcp"], tcp_via="nativo",
             notes="Modelos SunSpec 1, 701, 713, 802 y control 704. " + _ILLUSTRATIVE),
    BessSpec(key="huawei_luna2000_2mwh", brand="Huawei", model="LUNA2000-2.0MWH (Smart String ESS)",
             profile="huawei_luna2000", energy_kwh=2000, power_kw=1000, max_kva=1100,
             ac_nominal_v=800, cells_series=416, transports=["tcp"],
             tcp_via="SmartLogger3000 (Modbus TCP 502)", notes=_ILLUSTRATIVE),
    BessSpec(key="huawei_luna2000_5mwh", brand="Huawei", model="LUNA2000-5.0MWH (Smart String ESS)",
             profile="huawei_luna2000", energy_kwh=5000, power_kw=2500, max_kva=2750,
             ac_nominal_v=800, cells_series=416, transports=["tcp"],
             tcp_via="SmartLogger3000 (Modbus TCP 502)", notes=_ILLUSTRATIVE),
    BessSpec(key="sungrow_st2752ux", brand="Sungrow", model="PowerTitan 2.0 ST2752UX",
             profile="sungrow_powertitan", energy_kwh=2752, power_kw=1376, max_kva=1510,
             ac_nominal_v=690, cells_series=416, transports=["tcp"], tcp_via="nativo (COM100E)",
             notes=_ILLUSTRATIVE),
    BessSpec(key="sungrow_st5015ux", brand="Sungrow", model="PowerTitan 3.0 ST5015UX",
             profile="sungrow_powertitan", energy_kwh=5015, power_kw=2507, max_kva=2760,
             ac_nominal_v=690, cells_series=416, transports=["tcp"], tcp_via="nativo (COM100E)",
             notes=_ILLUSTRATIVE),
]

BESS: dict[str, BessSpec] = {s.key: s for s in _BESS}


def preferred_transport(transports: list[str]) -> str:
    """TCP has priority when the device offers it (datasheet), otherwise RTU."""
    return "tcp" if "tcp" in transports else "rtu"
