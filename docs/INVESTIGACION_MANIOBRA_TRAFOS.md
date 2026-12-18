# Equipos de maniobra y transformadores para el simulador

Fecha: 2026-12-14.

Objetivo: modelar equipos reales. Cada equipo usa **un solo** método de comunicación, el que permite su ficha técnica: señales digitales cableadas, Modbus RTU/TCP u otro protocolo. El método forma parte de la referencia comercial (la variante de mando o el accesorio de comunicación), no es un ajuste libre.

## 1. Regla de diseño: el método sale de la referencia

| Variante de ficha | Método | Qué expone |
|---|---|---|
| Mando motorizado estándar (sin módulo de comunicación) | Cableado (DO/DI vía E/S remota o PLC) | Órdenes de cierre y apertura; contactos de posición y disparo |
| Mando "comunicante" + módulo de comunicación | Modbus RTU o TCP, según el módulo | Mapa de registros del fabricante, sin bornes de orden cableados |
| Relé de protección de media tensión que maneja el interruptor | Protocolo del relé (Modbus, DNP3, IEC 61850) | El interruptor en sí se cablea al relé |
| Contactor | Solo cableado (bobina + contacto auxiliar) | — |

En el simulador, la ficha de catálogo declara `control: "hardwired" | "modbus_rtu" | "modbus_tcp"`. El formulario solo ofrece ese método: no se puede tener a la vez Modbus propio y cableado al EX-1130.

## 2. Baja tensión: interruptores motorizados (MCCB/ACB)

### Schneider ComPacT NSX100–630

Dos variantes.

**Mando MT estándar (cableado):**
- Bornes: A2 orden de cierre, A4 orden de apertura, B4–A1 alimentación del motor, L1 selector en manual, B2 enclavamiento SDE.
- Contactos: OF (posición), SD (disparo), SDE (disparo por falla eléctrica).
- Tiempos: cierre en menos de 80 ms; apertura en menos de 600 ms (otras fuentes dan menos de 700 ms); máximo 4 maniobras por minuto.
- Rearme: tras disparo por falla eléctrica (SDE) es manual. Tras push-to-trip, MN o MX puede ser automático, remoto o manual.

**Mando MTc comunicante + BSCM + IFM (Modbus RTU) o IFE (Modbus TCP):**
- Órdenes por buffer de comandos: escribir la palabra 0 = 904 (abrir) o 905 (cerrar) en el registro 8000 con FC16 (20 registros).
- El estado se lee en el registro 8021; 0x0003 significa en curso.
- Códigos de error: 151 disparado (hacer reset), 152 ya cerrado, 153 ya abierto, 158 comando previo en curso.
- Direcciones ULP: IFM = 3, BSCM = 17 (0x11), MicroLogic = 20, IFE = 21.
- Requisitos: candado remoto habilitado y selector en auto.

Fuentes: [cableado MT](https://storage.electrika.com/flips/1176-schn-pwr-compact-nsx-08/files/assets/basic-html/page-168.html), [MT400/630 LV432641](https://eshop.se.com/id/compact-nsx-less630-motor-mechanism-mt400-630-208-277-v-60hz-220-240-v-50-60hz-lv432641.html), [ejemplo de comando PacT Modbus](https://www.productinfo.schneider-electric.com/pact_modbusguide/doca0384-pact-modbus-guide/English/DOCA0384_PacT_ModbusGuide_DD01055081.XML.xml/$/PacT_Modbus_CMD_Ex_DD01000644.XML), [interfaz de comandos BSCM](https://www.productinfo.schneider-electric.com/pact_modbusguide/doca0384-pact-modbus-guide/English/DOCA0384_PacT_ModbusGuide_DD01055081.XML.xml/$/TPC_DOCA0213_BSCM_CircuitBreakerControlCommands_DD00713927).

### ABB SACE Tmax XT (XT2–XT7)

- **MOD / MOE estándar:** cableado.
- **MOE-E + Ekip Com Modbus TCP (puerto 502) o RTU:** las órdenes remotas exigen que el Ekip Touch esté en configuración Remote, con el módulo Ekip Com Actuator.
- Limitación: un módulo de cada tipo por relé.
- Fuentes: [MOE-E](https://shop.in.abb.com/1sda066473r1/moe-e-xt2-xt4-380-440v-ac-x-rem-contr.html), [manual Tmax XT (Ekip Com)](https://library.e.abb.com/public/06987f333eed43faa2bea49afaa4d6f8/1SDH001456R0002.pdf), [comunicación por bus con interruptores ABB](https://library.e.abb.com/public/b7f148ca3e552dddc1257aca003530c4/CT13-Comunicacion%20via%20bus%20con%20los%20interruptores%20ABB_ES-OK.pdf).

### Siemens SENTRON 3VA

- **SEO520 estándar:** cableado. El manual dice que el mando remoto no es posible sin la variante comunicante.
- **SEO520 comunicante:** adaptador SEO-COM → COM060 → servidor de datos COM800/COM100, con Modbus TCP. Los firmwares de COM060 y COM800 deben coincidir.
- Fuentes: [manual de comunicación 3VA](https://assets.new.siemens.com/siemens/assets/api/uuid:217e80a7-854a-4da3-a020-18d6a3e30d51/manual-de-comunicacao-disjuntores-3va-2015-11-en.pdf), [SEO520](https://www.scribd.com/document/633631344/Motor-operator-SEO520).

## 3. Baja tensión: contactores

### Schneider TeSys D / Deca (LC1D)

- Solo cableado.
- Bobina de 24 VDC (por ejemplo LC1D40ABD, LC1D18BD).
- Contactos auxiliares integrados 1 NA + 1 NC. En LC1D256BD el NC es espejo certificado, útil para confirmar la posición.
- Sin protección propia: abre si se quita la bobina, sin disparo ni resorte. Por eso la salida DO es mantenida.
- Fuentes: [LC1D40ABD](https://www.se.com/il/en/product/LC1D40ABD/tesys-d-contactor-3p3-no-ac3-440-v-40-a-24-v-dc-standard-coil), [LC1D256BD](https://www.se.com/il/en/product/LC1D256BD/tesys-d-contactor-3p3-no-ac3-440-v-25-a-24-v-dc-coil).

## 4. Media tensión (13,2 kV, clase 15 kV)

### Reconectador NOJA Power OSM15 + controlador RC10

- Versiones de 15, 27 y 38 kV; se usa mucho en Colombia.
- RC10: DNP3, IEC 60870-5-101/104, IEC 61850 (certificado TÜV) y Modbus.
- Para el simulador: Modbus TCP. El mapa de registros está en el manual del RC10 y no se ha obtenido todavía: VERIFICAR.
- Fuentes: [Modbus en reconectadores](https://www.energize.co.za/article/modbus-in-reclosers), [IEC 61850 en OSM](https://www.tdworld.com/test-and-measurement/article/20964523/support-for-iec-61850-on-osm-series-automatic-circuit-reclosers), [OSM 15/27/38](https://www.scribd.com/document/388822103/Noja-OSM15-27-38-pdf).

### Interruptor de vacío ABB VD4 (17,5 kV) + relé ABB REF615

- El interruptor se cablea al relé (bobinas de cierre y apertura, contactos 52a/52b, resorte cargado).
- El SCADA habla con el relé por Modbus TCP/RTU, DNP3 o IEC 61850.
- Mando: objeto CTRL.CBXCBR1 con select-before-operate, por FC06, FC16 o FC23; solo un bit de control a la vez.
- Fuentes: [puntos Modbus REF615](https://library.e.abb.com/public/21cc721d1161d5edc1257b130056a4fe/REF615_modbuspoint_756581_ENc.pdf), [manual 615 ANSI](https://manualshive.com/en/manual/abb/615-series-ansi/3320215?page=28), [eVD4 RBX615 Modbus](https://naic.nrao.edu/arecibo/phil/hardware/sitePower/evd4/MA_eVD4-RBX615-modbusprot(EN(EN)B_1MRS757103-1112.pdf).

### Alta tensión (más de 36 kV)

Los interruptores de alta tensión no se comunican por sí mismos. Se manejan a través del relé de protección, igual que el VD4. Se pueden simular reutilizando el modelo "interruptor + relé" con otra tensión nominal. No se investigó un equipo específico.

## 5. Transformadores de media a baja tensión (13,2 kV)

### Siemens Colombia, aceite, serie ≤ 15 kV (NTC 819)

- Grupo de conexión **Dyn5**, 60 Hz.
- Taps:
  - 15–225 kVA (poste): +1/−3 × 2,5 %.
  - 630–2500 kVA: ±2 × 2,5 %.
- Primario 13 200 V o 11 400 V. Secundarios ofrecidos: 214/124, 226/130, 228/132, 456/263 y 460/266 V.
- Eficiencia según NTC 819 (quinta revisión, columna D).
- La ficha remite a NTC 819 para pérdidas e impedancia y no las trae. La referencia de Enel ET-013 da Uz = 6 % para 75 kVA (máximos NTC 3445). Las pérdidas e impedancia por potencia están pendientes: VERIFICAR contra NTC 819.
- Fuentes: [Siemens 630–2500 kVA](https://assets.new.siemens.com/siemens/assets/api/uuid:491b4415-0fc7-43b4-b654-1bdc013f61ae/ptf-mdt-co-3f-630kva-2000kva-s15kv.pdf), [Siemens 15–225 kVA](https://assets.new.siemens.com/siemens/assets/api/uuid:4148bf13-7f9f-4d76-b5a6-db702ae93145/ptf-sdt-co-3f-poste-15kva-225kva-s-15kv.pdf), [Siemens pedestal 225–500 kVA](https://assets.new.siemens.com/siemens/assets/api/uuid:89df585c-878d-4a72-9de7-07038e728845/ptf-sdt-co-3f-pmr-225kva-500kva-s-15kv.pdf), [Enel ET-013](https://www.enel.com.co/content/dam/enel-co/español/2-1-6-normas-tecnicas/especificaciones-tecnicas-para-materiales-y-equipos-de-media-tension/ET-013.pdf).

### Transformadores elevadores FV (inversores de 800 V CA)

- Inversores como el Huawei SUN2000-330KTL salen a 800 V CA y necesitan un transformador 13,2 kV / 0,8 kV a medida.
- Eaton Envirotran Solar: 45–12 000 kVA, 2,4–46 kV, bidireccional.
- Fuente: [Eaton Envirotran Solar](https://www.eaton.com/sg/en-us/catalog/medium-voltage-power-distribution-control-systems/envirotran-solar-three-phase-pad-mounted-transformer.html).

### Monitoreo térmico (transformador seco): Tecsystem NT935 AD

- 4 entradas PT100: 3 fases + núcleo o ambiente.
- Relés ALARM, TRIP, FAN1, FAN2 y FAULT (10 A, 250 VCA).
- Salida 4–20 mA y RS-485 con Modbus RTU. La variante NT935 ETH usa Ethernet.
- Mismo criterio de un solo método: o se leen sus relés como DI, o se lee por Modbus RTU.
- Fuente: [NT935 AD](https://pdf.directindustry.com/pdf/tecsystem-srl/nt935-ad/37310-947893.html).

## 6. Pendiente de confirmar (VERIFICAR)

- Mapa Modbus del RC10 (NOJA) y direcciones exactas de CBXCBR1 en el REF615.
- Tabla NTC 819 de pérdidas e impedancia por potencia.
- Mapa Modbus del NT935 AD.
- Mapas de Ekip Com (ABB) y COM800 (Siemens) para abrir y cerrar.
