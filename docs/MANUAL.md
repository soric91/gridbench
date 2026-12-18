# GridBench — manual técnico

Referencia completa: equipos, mapas Modbus, API y pruebas. Resumen y arranque rápido en el [README](../README.md).

GridBench simula torres de energía. Cada torre es un barraje con su medidor, N inversores en paralelo de cualquier marca y, opcionalmente, baterías BESS de gran escala. El sol depende de la hora y la ubicación; también hay nubes, temperatura y una red con deriva y fallas. Cada equipo expone **su propio servidor Modbus** con el mapa de registros del fabricante.

## Arranque (Docker, recomendado)

Un solo contenedor liviano (~160 MB, ~45 MB RAM): UI compilada + API + servidores Modbus.

```bash
cd gridbench
docker compose up -d --build     # http://<ipc>:8095  (dashboard, API y /ws)
docker compose logs -f           # ver logs
docker compose restart           # reiniciar
docker compose down              # detener (el escenario queda en el volumen gridbench-data)
docker compose down -v           # detener y borrar el escenario
```

- Red `host` (Linux): cada equipo abre su puerto Modbus TCP (5021+) en caliente y queda accesible desde la LAN
  sin mapear rangos. Puerto web: variable `GRIDBENCH_PORT` en `docker-compose.yml`.
- RTU por puerto serie real: descomentar `devices:` en `docker-compose.yml` (el usuario del contenedor está en
  el grupo `dialout`).

## Arranque para desarrollo (sin Docker)

```bash
# backend (FastAPI + pymodbus): puerto 8095 (el 8090 lo ocupa otro contenedor en este equipo)
cd backend
uv sync
uv run gridbench                 # --host 0.0.0.0 --port 8095
# escenario persistido en backend/data/scenario.json (otra carpeta: GRIDBENCH_DATA=/ruta)

# frontend (rsbuild + React + TS + Tailwind): http://localhost:3000
cd frontend
npm install
npm run dev                     # proxy /api y /ws -> GRIDBENCH_BACKEND (por defecto http://127.0.0.1:8095)
npm run build                   # el backend sirve dist/ en http://<ipc>:8095/
```

Tests: `cd backend && uv run pytest`. Tipos: `cd frontend && npm run typecheck`.

## Flujo en el dashboard

1. **+ Barraje**:
   - Tensión: 13,2 kV, 800, 480, 240 o 120 V, o un valor libre.
   - Conexión: 1P2W monofásico bifilar, 1P3W split-phase trifilar, 3P3W o 3P4W trifásico, SWER.
   - Carga del sitio: perfil diario y FP.
2. El paso 2 abre el **medidor** del barraje:
   - Solo aparecen los modelos que miden ese sistema.
   - TC y TP. El TP es obligatorio si la tensión supera la entrada directa del medidor (13,2 kV, por ejemplo, va con 13200/120).
   - Protocolo TCP o RTU según la ficha, con prioridad TCP.
   - Unit id y puerto: serie real o RTU-over-TCP.
3. **+ Inversores**:
   - Marca y modelo, cantidad en paralelo y barraje.
   - Strings por MPPT, con el botón "Sugerir strings".
   - Transporte Modbus.
   - En media tensión (> 1 kV) cada inversor se conecta mediante un transformador elevador automático.
3b. **+ Batería** (BESS): modelo del catálogo (SunSpec genérico, Huawei LUNA2000, Sungrow PowerTitan), energía y potencia (por defecto las de ficha), SOC y SOH iniciales y transporte Modbus. Ver [Baterías (BESS)](#baterías-bess).
4. Interruptor **Energizar**:
   - Sin tensión, los inversores quedan en falla "pérdida de red".
   - Al energizar esperan unos 60 s simulados de verificación de red. Después hacen una rampa de arranque y pasan a MPPT.
5. **⚡ Red**: fuerza sobretensión, subtensión o un desvío de frecuencia para probar las protecciones.
6. Barra superior: hora simulada, velocidad de 1× a 3600×, pausa, saltos (amanecer, mediodía…) y sitio.
7. **Sol y nubes**:
   - Modos: clima del sitio, cobertura fija o despejado.
   - "Simular nube" pasa una nube que recorre los inversores con desfase espacial.

### Valores dentro de rangos, nunca fijos

Cada **sitio** define:
- Latitud y altitud.
- Rango diario de temperatura.
- Nubosidad típica y turbidez.
- Frecuencia nominal, banda de tensión (±%) y σ de frecuencia.

Hay sitios predefinidos (Bogotá, Medellín, Cali, Barranquilla, Valledupar, La Guajira, Quito, Lima, Panamá, CDMX, Monterrey, Calama, Santiago). Con ⚙ Sitio se crea uno propio.

A partir del sitio se calcula:
- Irradiancia: posición solar, cielo claro según altitud y turbidez Linke, y POA según la inclinación y el azimut de cada MPPT.
- Nubes: celdas aleatorias según la nubosidad del sitio, con realce de borde. El índice de cielo claro nunca baja de 0,05.
- Temperatura: el ambiente recorre el rango diario. La celda se calcula por NOCT y aplica pérdidas por temperatura.
- Red:
  - Tensión y frecuencia derivan con procesos Ornstein-Uhlenbeck dentro de la banda.
  - Hay desbalance por fase.
  - La tensión sube al exportar, según el MVA de cortocircuito.
  - La carga lleva ruido sobre su perfil.
- Inversor:
  - Eficiencia según una curva de pérdidas.
  - Derrateo térmico.
  - El aislamiento baja en las mañanas húmedas.
  - Contadores de energía diaria y total.

## Enlace interno de energía: `gridbench.link.v1` (WebSocket `/ws/link`)

Los mensajes son JSON, un objeto por mensaje:

```jsonc
// barraje -> inversores (cada tick de 0,5 s)
{"type":"grid.state","bus":"bus-xxxx","energized":true,"system":"3P4W","nominal_v":480,
 "v_ln":[277.9,278.4,276.8],"v_ll":[481.2,480.1,479.5],"frequency_hz":60.004,"v_pu":1.002}

// inversor -> barraje / medidor
{"type":"inverter.output","inverter":"inv-xxxx","bus":"bus-xxxx","p_kw":42.1,"q_kvar":0.0,
 "phases":3,"phase_index":null,"terminal":"LL3","external":false,"kind":"inverter"}
```

Una batería publica el mismo mensaje con `"kind":"battery"`; su `p_kw` es **negativo mientras carga** (se comporta como carga) y positivo al descargar.

- Con `energized:false`, o con tensión o frecuencia fuera de ventana, el inversor entra en falla de red ("ausencia de energía").
- Un simulador externo puede **publicar** `inverter.output` por el mismo socket:
  - Obligatorios: `inverter`, `bus`, `p_kw`. Opcionales: `q_kvar`, `phases`, `phase_index`.
  - Cuenta en el balance del barraje y en el medidor.
  - Expira a los 5 s si no se refresca.
  - Los errores vuelven como `{"type":"error","error":"…"}`.

## Interruptores motorizados (antes y después del barraje)

Cada barraje admite hasta tres interruptores motorizados, cada uno con su propio servidor Modbus
(TCP recomendado, también RTU):

- **Entrada** (antes del barraje): abierto → barraje sin tensión, carga y generación fuera.
- **Totalizador FV** (después del barraje): agrupa todos los inversores del barraje. Abierto →
  inversores en falla "ausencia de red" (anti-isla); la carga sigue alimentada por la red.
- **Alimentador BESS** (después del barraje): agrupa todas las baterías del barraje. Abierto → el
  PCS de cada batería pierde la red: P = 0, estado Falla con alarma de red; inversores y carga no
  se afectan. Al cerrar, el PCS espera 30 s simulados antes de reconectar.

Sin interruptor, el circuito se considera puenteado. Tras cerrar, el resorte tarda 4 s (reales)
en recargarse: un cierre en ese lapso se rechaza con excepción 03. Disparado → hay que hacer
reset antes de cerrar. Posición, disparo y contador de maniobras persisten.

Contactos auxiliares simulados como señal digital 24 VDC (~24 V cerrado, ~0 V abierto, con rizado).

| Tabla | Dir. | Nombre | Uso |
|---|---|---|---|
| Coil (FC01/05/15) | 0 | close | 1 cerrar / 0 abrir; lee la posición |
| Coil | 1 | reset | escribir 1 = reset de disparo |
| Coil | 2 | trip_test | escribir 1 = disparo |
| DI (FC02) | 0-5 | 52a, 52b, disparo, resorte cargado, tensión aguas abajo, remoto | |
| IR (FC04) | 0 | state | 0 abierto, 1 cerrado, 2 disparado |
| IR | 1-3 | v_52a, v_52b, v_trip | ×0,01 V |
| IR | 4 | current | ×0,1 A |
| IR | 5-6 | operations | U32 |
| IR | 7 | rated | A |
| HR (FC03/06) | 0 | command | alternativa por registro: 1 cerrar / 0 abrir |
| HR | 1 | reset | escribir 1 = reset |

```bash
# abrir el totalizador (coil 0 = 0); mbpoll: -t 0 coil, -t 1 entrada discreta, -0 base 0
mbpoll -0 -m tcp -p <puerto> -a 1 -t 0 -r 0 -1 <ip> 0
# leer contactos 52a/52b/disparo/resorte/aguas abajo/remoto
mbpoll -0 -m tcp -p <puerto> -a 1 -t 1 -r 0 -c 6 -1 <ip>
# tensiones de contactos (×0,01 V)
mbpoll -0 -m tcp -p <puerto> -a 1 -t 3 -r 0 -c 4 -1 <ip>
```

## Baterías (BESS)

BESS de gran escala (LFP en contenedor, 1–5 MWh) acoplado **en AC** al barraje mediante su PCS.
Se agrega con **+ Batería** en la tarjeta del barraje o por la API. Cada batería expone su propio
servidor Modbus (TCP).

### Modelo

- **Convención de signo (en todo el simulador): P > 0 = descarga** (la batería inyecta al barraje,
  como un generador) y **P < 0 = carga** (es una carga para el medidor). El medidor de frontera ve
  la carga como importación y la descarga como generación. Los mapas de fabricante pueden invertirlo
  (Huawei: + = carga); está documentado en cada tabla.
- **Energía y eficiencia**: la eficiencia de ida y vuelta de ficha (0,90) se reparte en carga y descarga
  (η = √0,90 ≈ 0,949 por sentido). Con P en el lado AC, las celdas reciben `P·η` al cargar y entregan
  `P/η` al descargar; el SOC integra esa energía sobre la capacidad útil (`energía nominal × SOH`).
- **BMS**: ventana de SOC (por defecto 5–95 %). La integración se recorta para que el SOC caiga
  exactamente en el límite. En los últimos 5 puntos de SOC la potencia se reduce linealmente
  (piso del 20 % de la nominal). Deratea por temperatura desde 40 °C y dispara a 50 °C (histéresis: rearma bajo 45 °C).
- **PCS**: limitado por rampa (`ramp_pct_per_s`, 10 %/s de la nominal por defecto). Necesita barraje con
  tensión (0,85–1,10 p.u.) y su alimentador cerrado; si no, **P = 0 y estado Falla (falla de red)**, como un inversor.
  Al volver la red espera 30 s simulados (estado Standby, "reconexión").
- **Eléctrico**: tensión DC = celdas en serie × curva OCV de LFP (plana ~3,3 V, extremos pronunciados) menos
  caída por resistencia interna (~0,4 % a corriente nominal); Idc con signo (+ descarga). Temperaturas de
  celda máx/mín/prom con modelo térmico de primer orden (τ = 900 s) sobre ambiente + pérdidas.
- **Contadores**: energía cargada y descargada (AC, kWh, monotónicos, totales y del día), ciclos equivalentes.
  SOC y contadores se persisten cada 30 s y al editar.
- **Estados**: off, standby, charging, discharging, fault, maintenance.
- **Alarmas / fallas inyectables**: SOC alto (BMS), SOC bajo (BMS), sobretemperatura, baja aislación DC, falla del PCS
  y falla de red. Las de SOC alto/bajo aparecen solas como aviso al llegar al límite (no disparan); inyectadas y
  las demás sí disparan (P = 0, Falla).

### Modos de control

| Modo | Comportamiento |
|---|---|
| `manual` | Sigue la consigna `setpoint_kw` (+ descarga / − carga), limitada a ±potencia nominal y a los límites del BMS en cada instante. Una consigna fuera de rango se rechaza (HTTP 409 / excepción Modbus 03). |
| `auto` | Autoconsumo FV y recorte de picos sobre su barraje (ver abajo). |

**Modo auto**, con `pv` = generación de todo lo que no es batería y `carga` = carga del sitio:

1. Excedente = `pv − carga`. Si supera `export_limit_kw` (0 por defecto = no exportar), **carga** con el exceso.
2. Déficit = `carga − pv`. Si supera `import_limit_kw` (0 por defecto), **descarga** el exceso sobre ese umbral.
   - Fuera de la ventana de pico (`peak_start_h`–`peak_end_h`, 18–22 h simuladas) solo descarga mientras el SOC esté sobre
     `reserve_soc_pct` (20 %): guarda energía para el pico.
   - Dentro de la ventana descarga hasta el SOC mínimo del BMS.
3. Varias baterías en modo auto sobre el mismo barraje se reparten la necesidad en proporción a su potencia.

El resultado pasa por la rampa y los límites. Arrancar/Parar (`on`) deja la batería en Apagado; Mantenimiento la deja inactiva sin falla.

### API HTTP

| Método y ruta | Uso |
|---|---|
| `POST /api/batteries` | Crea: `spec_key`, `bus_id`, opcionales `name`, `energy_kwh`, `power_kw`, `soc_pct`, `soh_pct`, `transport` |
| `GET /api/batteries` | Lista el estado de cada batería (igual que `batteries[]` de `/api/state`) |
| `PATCH /api/batteries/{id}` | Cambia cualquier campo de configuración (nombre, límites de SOC, rampa, `export_limit_kw`, ventana de pico, transporte…); conserva SOC y contadores |
| `POST /api/batteries/{id}/command` | `setpoint_kw` (pasa a manual), `mode` (`manual`/`auto`), `on`, `maintenance`, `inject_fault`, `clear_fault`, `clear_all_faults` |
| `DELETE /api/batteries/{id}` | Elimina (204) |

`GET /api/catalog` agrega `batteries` (fichas de diseño: energía, potencia, kVA, tensión AC del PCS, celdas en serie,
eficiencia, perfil, transporte, `illustrative`). `GET /api/state` agrega `batteries[]`, `totals.bess_kw`,
`totals.bess_soc_pct` y por barraje `batteries`, `bess_kw`, `bess_feeder_closed`.
`GET /api/devices/{id}/registers` sirve el visor de mapa. El rol de interruptor `bess_feeder` se crea con
`POST /api/buses/{id}/breakers`.

### Catálogo

> **Mapas ilustrativos: VERIFICAR contra el manual del fabricante.** Las potencias y capacidades son cifras públicas redondeadas;
> los mapas de registros son una reconstrucción razonable, no una copia del documento del fabricante.

| Equipo | kWh | kW | PCS AC | Perfil | Modbus |
|---|---|---|---|---|---|
| Genérico SunSpec BESS 1 MWh / 500 kW | 1000 | 500 | 400 V | sunspec_bess | tcp |
| Genérico SunSpec BESS 4 MWh / 2 MW | 4000 | 2000 | 690 V | sunspec_bess | tcp |
| Huawei LUNA2000-2.0MWH (vía SmartLogger) | 2000 | 1000 | 800 V | huawei_luna2000 | tcp |
| Huawei LUNA2000-5.0MWH (vía SmartLogger) | 5000 | 2500 | 800 V | huawei_luna2000 | tcp |
| Sungrow PowerTitan 2.0 ST2752UX | 2752 | 1376 | 690 V | sungrow_powertitan | tcp |
| Sungrow PowerTitan 3.0 ST5015UX | 5015 | 2507 | 690 V | sungrow_powertitan | tcp |

La tensión AC del PCS es informativa: si difiere más de 15 % del barraje, la tarjeta avisa "acople" (se asume un transformador, no simulado).

### Mapa `sunspec_bess` (base 40000, "SunS")

Modelos en cadena: 1 (común), 701 (medida AC del DER), 713 (capacidad de almacenamiento), 802 (batería base, L=62) y 704
(control AC). Enteros con factor de escala: `valor = raw × 10^SF`; las columnas **Esc.** marcan los puntos con SF
(el registro `*_SF` correspondiente está en el mismo modelo). Signo: W > 0 = descarga. Mapa ilustrativo, VERIFICAR contra las
definiciones de modelo SunSpec. Los `ID`/`L` de cada modelo y el marcador final 0xFFFF siguen la convención de `sunspec.py`.

Control (modelo 704, escribible):

| Punto | Efecto |
|---|---|
| `Conn` | 1 conectar / 0 desconectar (arrancar / parar el PCS) |
| `WSetEna` | 1 = seguir `WSet` (manual); 0 = consigna 0 |
| `WSetMod` | 1 = `WSet` en W; 2 = `WSetPct` en % de la nominal |
| `WSet` | Consigna de P en W (+ descarga / − carga); |valor| > nominal → excepción 03 |
| `WSetPct` | Consigna en % (±100) |
| `AutoEna` | Vendor: 1 = modo auto |
| 802 `SetOp` | 1 conectar / 2 desconectar |

Hay que habilitar (`WSetEna = 1`) para que `WSet` surta efecto, como en un equipo real.

| FC | Dir. | Dir. hex | Nombre | Tipo | Esc. | Unidad | R/W | Descripción |
|---|---|---|---|---|---|---|---|---|
| FC3 | 40000 | 0x9C40 | SunS | U32 |  |  | R | SunSpec marker 0x53756E53 |
| FC3 | 40002 | 0x9C42 | m1.ID | U16 |  |  | R | Model 1 ID |
| FC3 | 40003 | 0x9C43 | m1.L | U16 |  |  | R | Model 1 length (66) |
| FC3 | 40004 | 0x9C44 | m1.Mn | str[16] |  |  | R | Common Mn |
| FC3 | 40020 | 0x9C54 | m1.Md | str[16] |  |  | R | Common Md |
| FC3 | 40036 | 0x9C64 | m1.Opt | str[8] |  |  | R | Common Opt |
| FC3 | 40044 | 0x9C6C | m1.Vr | str[8] |  |  | R | Common Vr |
| FC3 | 40052 | 0x9C74 | m1.SN | str[16] |  |  | R | Common SN |
| FC3 | 40068 | 0x9C84 | m1.DA | U16 |  |  | R/W | Device address |
| FC3 | 40069 | 0x9C85 | m1.Pad | U16 |  |  | R |  |
| FC3 | 40070 | 0x9C86 | m701.ID | U16 |  |  | R | Model 701 ID |
| FC3 | 40071 | 0x9C87 | m701.L | U16 |  |  | R | Model 701 length (21) |
| FC3 | 40072 | 0x9C88 | m701.St | U16 |  |  | R | Operating state 0 off 2 starting 3 running 6 fault 7 standby |
| FC3 | 40073 | 0x9C89 | m701.ConnSt | U16 |  |  | R | 1 connected to the grid |
| FC3 | 40074 | 0x9C8A | m701.Alrm | U32 |  |  | R | Alarm bitfield (ilustrativo) |
| FC3 | 40076 | 0x9C8C | m701.W | I32 | SF | W | R | AC W, + discharge |
| FC3 | 40078 | 0x9C8E | m701.VA | I32 | SF | VA | R | AC VA, + discharge |
| FC3 | 40080 | 0x9C90 | m701.Var | I32 | SF | var | R | AC Var, + discharge |
| FC3 | 40082 | 0x9C92 | m701.PF | I16 | SF |  | R | Power factor |
| FC3 | 40083 | 0x9C93 | m701.A | U16 | SF | A | R | AC current |
| FC3 | 40084 | 0x9C94 | m701.LLV | U16 | SF | V | R | AC line voltage |
| FC3 | 40085 | 0x9C95 | m701.Hz | U16 | SF | Hz | R | Frequency |
| FC3 | 40086 | 0x9C96 | m701.W_SF | I16 |  |  | R | W_SF |
| FC3 | 40087 | 0x9C97 | m701.VA_SF | I16 |  |  | R | VA_SF |
| FC3 | 40088 | 0x9C98 | m701.Var_SF | I16 |  |  | R | Var_SF |
| FC3 | 40089 | 0x9C99 | m701.PF_SF | I16 |  |  | R | PF_SF |
| FC3 | 40090 | 0x9C9A | m701.A_SF | I16 |  |  | R | A_SF |
| FC3 | 40091 | 0x9C9B | m701.V_SF | I16 |  |  | R | V_SF |
| FC3 | 40092 | 0x9C9C | m701.Hz_SF | I16 |  |  | R | Hz_SF |
| FC3 | 40093 | 0x9C9D | m713.ID | U16 |  |  | R | Model 713 ID |
| FC3 | 40094 | 0x9C9E | m713.L | U16 |  |  | R | Model 713 length (9) |
| FC3 | 40095 | 0x9C9F | m713.WHRtg | U16 | SF | Wh | R | Nameplate energy |
| FC3 | 40096 | 0x9CA0 | m713.WHAvail | U16 | SF | Wh | R | Available (dischargeable) energy |
| FC3 | 40097 | 0x9CA1 | m713.SoC | U16 | SF | % | R | State of charge |
| FC3 | 40098 | 0x9CA2 | m713.SoH | U16 | SF | % | R | State of health |
| FC3 | 40099 | 0x9CA3 | m713.Sta | U16 |  |  | R | Storage status 0 ok 1 warning 2 alarm |
| FC3 | 40100 | 0x9CA4 | m713.WHRtg_SF | I16 |  |  | R | WHRtg_SF |
| FC3 | 40101 | 0x9CA5 | m713.WHAvail_SF | I16 |  |  | R | WHAvail_SF |
| FC3 | 40102 | 0x9CA6 | m713.SoC_SF | I16 |  |  | R | SoC_SF |
| FC3 | 40103 | 0x9CA7 | m713.SoH_SF | I16 |  |  | R | SoH_SF |
| FC3 | 40104 | 0x9CA8 | m802.ID | U16 |  |  | R | Model 802 ID |
| FC3 | 40105 | 0x9CA9 | m802.L | U16 |  |  | R | Model 802 length (62) |
| FC3 | 40106 | 0x9CAA | m802.AHRtg | U16 | SF | Ah | R | Nameplate charge capacity |
| FC3 | 40107 | 0x9CAB | m802.WHRtg | U16 | SF | Wh | R | Nameplate energy capacity |
| FC3 | 40108 | 0x9CAC | m802.WChaRteMax | U16 | SF | W | R | Max charge power |
| FC3 | 40109 | 0x9CAD | m802.WDisChaRteMax | U16 | SF | W | R | Max discharge power |
| FC3 | 40110 | 0x9CAE | m802.DisChaRte | U16 | SF | %/day | R | Self-discharge rate |
| FC3 | 40111 | 0x9CAF | m802.SoC | U16 | SF | % | R | State of charge |
| FC3 | 40112 | 0x9CB0 | m802.SoH | U16 | SF | % | R | State of health |
| FC3 | 40113 | 0x9CB1 | m802.NCyc | U32 |  |  | R | Equivalent full cycles |
| FC3 | 40115 | 0x9CB3 | m802.Typ | U16 |  |  | R | 4 = lithium-ion |
| FC3 | 40116 | 0x9CB4 | m802.State | U16 |  |  | R | 1 disconnected 2 initializing 3 connected 4 standby 5 SOC protection 6 fault |
| FC3 | 40117 | 0x9CB5 | m802.StateVnd | U16 |  |  | R | Vendor state = BessState index |
| FC3 | 40118 | 0x9CB6 | m802.WarrDt | U32 |  |  | R | Warranty date |
| FC3 | 40120 | 0x9CB8 | m802.Evt1 | U32 |  |  | R | Event bitfield Evt1 |
| FC3 | 40122 | 0x9CBA | m802.Evt2 | U32 |  |  | R | Event bitfield Evt2 |
| FC3 | 40124 | 0x9CBC | m802.EvtVnd1 | U32 |  |  | R | Event bitfield EvtVnd1 |
| FC3 | 40126 | 0x9CBE | m802.EvtVnd2 | U32 |  |  | R | Event bitfield EvtVnd2 |
| FC3 | 40128 | 0x9CC0 | m802.V | U16 | SF | V | R | DC pack voltage |
| FC3 | 40129 | 0x9CC1 | m802.VMax | U16 | SF | V | R | Max pack voltage (charge limit) |
| FC3 | 40130 | 0x9CC2 | m802.VMin | U16 | SF | V | R | Min pack voltage (discharge limit) |
| FC3 | 40131 | 0x9CC3 | m802.CellVMax | U16 | SF | V | R | CellVMax |
| FC3 | 40132 | 0x9CC4 | m802.CellVMaxStr | U16 |  |  | R | CellVMaxStr |
| FC3 | 40133 | 0x9CC5 | m802.CellVMaxMod | U16 |  |  | R | CellVMaxMod |
| FC3 | 40134 | 0x9CC6 | m802.CellVMin | U16 | SF | V | R | CellVMin |
| FC3 | 40135 | 0x9CC7 | m802.CellVMinStr | U16 |  |  | R | CellVMinStr |
| FC3 | 40136 | 0x9CC8 | m802.CellVMinMod | U16 |  |  | R | CellVMinMod |
| FC3 | 40137 | 0x9CC9 | m802.CellVAvg | U16 | SF | V | R | CellVAvg |
| FC3 | 40138 | 0x9CCA | m802.NCellBal | U16 |  |  | R | NCellBal |
| FC3 | 40139 | 0x9CCB | m802.NStr | U16 |  |  | R | NStr |
| FC3 | 40140 | 0x9CCC | m802.NStrCon | U16 |  |  | R | NStrCon |
| FC3 | 40141 | 0x9CCD | m802.ModTmpMax | I16 | SF | °C | R | ModTmpMax |
| FC3 | 40142 | 0x9CCE | m802.ModTmpMaxStr | I16 |  |  | R | ModTmpMaxStr |
| FC3 | 40143 | 0x9CCF | m802.ModTmpMaxMod | I16 |  |  | R | ModTmpMaxMod |
| FC3 | 40144 | 0x9CD0 | m802.ModTmpMin | I16 | SF | °C | R | ModTmpMin |
| FC3 | 40145 | 0x9CD1 | m802.ModTmpMinStr | I16 |  |  | R | ModTmpMinStr |
| FC3 | 40146 | 0x9CD2 | m802.ModTmpMinMod | I16 |  |  | R | ModTmpMinMod |
| FC3 | 40147 | 0x9CD3 | m802.ModTmpAvg | I16 | SF | °C | R | ModTmpAvg |
| FC3 | 40148 | 0x9CD4 | m802.A | I16 | SF | A | R | DC current, + discharge |
| FC3 | 40149 | 0x9CD5 | m802.AChaMax | U16 | SF | A | R | Max charge current |
| FC3 | 40150 | 0x9CD6 | m802.ADisChaMax | U16 | SF | A | R | Max discharge current |
| FC3 | 40151 | 0x9CD7 | m802.W | I16 | SF | W | R | DC power, + discharge |
| FC3 | 40152 | 0x9CD8 | m802.ReqInvState | U16 |  |  | R | Requested PCS state |
| FC3 | 40153 | 0x9CD9 | m802.ReqW | I16 | SF | W | R | Requested power |
| FC3 | 40154 | 0x9CDA | m802.SetOp | U16 |  |  | R/W | Battery operation 1 connect 2 disconnect |
| FC3 | 40155 | 0x9CDB | m802.SetInvState | U16 |  |  | R | Set PCS state |
| FC3 | 40156 | 0x9CDC | m802.AHRtg_SF | I16 |  |  | R | AHRtg_SF |
| FC3 | 40157 | 0x9CDD | m802.WHRtg_SF | I16 |  |  | R | WHRtg_SF |
| FC3 | 40158 | 0x9CDE | m802.WChaMax_SF | I16 |  |  | R | WChaMax_SF |
| FC3 | 40159 | 0x9CDF | m802.DisChaRte_SF | I16 |  |  | R | DisChaRte_SF |
| FC3 | 40160 | 0x9CE0 | m802.SoC_SF | I16 |  |  | R | SoC_SF |
| FC3 | 40161 | 0x9CE1 | m802.SoH_SF | I16 |  |  | R | SoH_SF |
| FC3 | 40162 | 0x9CE2 | m802.V_SF | I16 |  |  | R | V_SF |
| FC3 | 40163 | 0x9CE3 | m802.CellV_SF | I16 |  |  | R | CellV_SF |
| FC3 | 40164 | 0x9CE4 | m802.Tmp_SF | I16 |  |  | R | Tmp_SF |
| FC3 | 40165 | 0x9CE5 | m802.A_SF | I16 |  |  | R | A_SF |
| FC3 | 40166 | 0x9CE6 | m802.AMax_SF | I16 |  |  | R | AMax_SF |
| FC3 | 40167 | 0x9CE7 | m802.W_SF | I16 |  |  | R | W_SF |
| FC3 | 40168 | 0x9CE8 | m704.ID | U16 |  |  | R | Model 704 ID |
| FC3 | 40169 | 0x9CE9 | m704.L | U16 |  |  | R | Model 704 length (9) |
| FC3 | 40170 | 0x9CEA | m704.Conn | U16 |  |  | R/W | 1 connect / 0 disconnect |
| FC3 | 40171 | 0x9CEB | m704.WSetEna | U16 |  |  | R/W | 1 = follow WSet (manual) |
| FC3 | 40172 | 0x9CEC | m704.WSetMod | U16 |  |  | R/W | 1 = W, 2 = % of rated |
| FC3 | 40173 | 0x9CED | m704.WSet | I32 | SF | W | R/W | Active power setpoint, + discharge |
| FC3 | 40175 | 0x9CEF | m704.WSetPct | I16 | SF | % | R/W | Setpoint % of rated |
| FC3 | 40176 | 0x9CF0 | m704.AutoEna | U16 |  |  | R/W | Vendor: 1 = auto mode |
| FC3 | 40177 | 0x9CF1 | m704.WSet_SF | I16 |  |  | R | WSet scale factor |
| FC3 | 40178 | 0x9CF2 | m704.WSetPct_SF | I16 |  |  | R | WSetPct scale factor |
| FC3 | 40179 | 0x9CF3 | end.ID | U16 |  |  | R | End marker 0xFFFF |
| FC3 | 40180 | 0x9CF4 | end.L | U16 |  |  | R |  |

### Mapa `huawei_luna2000` (estilo SmartLogger, holding FC3, big-endian)

Direcciones del bloque de batería de los SUN2000 (37000…) más un bloque de control propio (47086, 47500, 47502) y arranque/paro
40200/40201 como el inversor. **Signo Huawei: potencia y corriente de bus POSITIVAS al cargar** (el dominio es + descarga; el perfil
lo invierte). Estado 37000: 0 offline, 1 standby, 2 running, 3 fault, 4 sleep (mantenimiento). Alarma 1: bit 0 SOC alto, 1 SOC bajo,
2 sobretemperatura, 3 aislación, 4 falla PCS, 5 falla de red. Todo el mapa marcado VERIFICAR.

| FC | Dir. | Dir. hex | Nombre | Tipo | Esc. | Unidad | R/W | Descripción |
|---|---|---|---|---|---|---|---|---|
| FC3 | 30000 | 0x7530 | model_name | str[15] |  |  | R | Model |
| FC3 | 30015 | 0x753F | sn | str[10] |  |  | R | Serial number |
| FC3 | 37000 | 0x9088 | running_status | U16 |  |  | R | 0 offline 1 standby 2 running 3 fault 4 sleep |
| FC3 | 37001 | 0x9089 | charge_discharge_power | I32 | /1000 | kW | R | Power, + CHARGING |
| FC3 | 37003 | 0x908B | bus_voltage | U16 | /10 | V | R | DC bus voltage |
| FC3 | 37004 | 0x908C | soc | U16 | /10 | % | R | State of charge |
| FC3 | 37005 | 0x908D | soh | U16 | /10 | % | R | State of health |
| FC3 | 37007 | 0x908F | rated_charge_power | U32 | /1000 | kW | R | Rated charge power |
| FC3 | 37009 | 0x9091 | rated_discharge_power | U32 | /1000 | kW | R | Rated discharge power |
| FC3 | 37011 | 0x9093 | rated_capacity | U32 | /1000 | kWh | R | Rated capacity |
| FC3 | 37013 | 0x9095 | max_charge_power | U32 | /1000 | kW | R | Max charge power now (BMS) |
| FC3 | 37015 | 0x9097 | max_discharge_power | U32 | /1000 | kW | R | Max discharge power now (BMS) |
| FC3 | 37021 | 0x909D | bus_current | I16 | /10 | A | R | DC current, + charging |
| FC3 | 37022 | 0x909E | cell_temp_max | I16 | /10 | °C | R | Cell temperature, maximum |
| FC3 | 37023 | 0x909F | cell_temp_min | I16 | /10 | °C | R | Cell temperature, minimum |
| FC3 | 37024 | 0x90A0 | cell_temp_avg | I16 | /10 | °C | R | Cell temperature, average |
| FC3 | 37046 | 0x90B6 | daily_charge | U32 | /100 | kWh | R | Energy charged today |
| FC3 | 37048 | 0x90B8 | daily_discharge | U32 | /100 | kWh | R | Energy discharged today |
| FC3 | 37066 | 0x90CA | total_charge | U32 | /100 | kWh | R | Accumulated charged energy |
| FC3 | 37068 | 0x90CC | total_discharge | U32 | /100 | kWh | R | Accumulated discharged energy |
| FC3 | 37200 | 0x9150 | alarm1 | U16 |  |  | R | Alarm 1 bitfield |
| FC3 | 37201 | 0x9151 | alarm2 | U16 |  |  | R | Alarm 2 bitfield |
| FC3 | 37202 | 0x9152 | fault_code | U16 |  |  | R | Main fault code |
| FC3 | 40200 | 0x9D08 | startup_cmd | U16 |  |  | R/W | Run (write any value) |
| FC3 | 40201 | 0x9D09 | shutdown_cmd | U16 |  |  | R/W | Stop (write any value) |
| FC3 | 47086 | 0xB7EE | working_mode | U16 |  |  | R/W | 0 manual power setpoint, 1 automatic |
| FC3 | 47500 | 0xB98C | power_setpoint | I32 | /1000 | kW | R/W | Power setpoint, + CHARGING |
| FC3 | 47502 | 0xB98E | maintenance_mode | U16 |  |  | R/W | 1 = maintenance |

### Mapa `sungrow_powertitan` (ST2752UX, FC4 telemetría / FC3 control, base 1 en la doc)

Las direcciones de la tabla ya son de protocolo (documentada − 1). Palabras de 32 bits con la palabra baja primero (CDAB). **Signo: P > 0 =
descarga.** `system_state`: 0 stop, 1 standby, 2 cargando, 3 descargando, 4 falla, 5 mantenimiento. `start_stop`: 0xCF arrancar / 0xCE parar
(otro valor → excepción 03). Alarma 1: mismos bits que Huawei. Todo el mapa marcado VERIFICAR.

| FC | Dir. | Dir. hex | Nombre | Tipo | Esc. | Unidad | R/W | Descripción |
|---|---|---|---|---|---|---|---|---|
| FC3 | 42999 | 0xA7F7 | start_stop | U16 |  |  | R/W | 0xCF run, 0xCE stop (doc 43000) |
| FC3 | 43000 | 0xA7F8 | control_mode | U16 |  |  | R/W | 0 manual, 1 automatic (doc 43001) |
| FC3 | 43001 | 0xA7F9 | power_setpoint | I32 CDAB | /10 | kW | R/W | Power setpoint, + discharge (doc 43002) |
| FC3 | 43003 | 0xA7FB | maintenance | U16 |  |  | R/W | 1 = maintenance (doc 43004) |
| FC4 | 32989 | 0x80DD | sn | str[10] |  |  | R | Serial number (doc 32990) |
| FC4 | 32999 | 0x80E7 | system_state | U16 |  |  | R | 0 stop 1 standby 2 charging 3 discharging 4 fault 5 maint. (doc 33000) |
| FC4 | 33000 | 0x80E8 | soc | U16 | /10 | % | R | State of charge (doc 33001) |
| FC4 | 33001 | 0x80E9 | soh | U16 | /10 | % | R | State of health (doc 33002) |
| FC4 | 33002 | 0x80EA | dc_voltage | U16 | /10 | V | R | DC pack voltage (doc 33003) |
| FC4 | 33003 | 0x80EB | dc_current | I16 | /10 | A | R | DC current, + discharge (doc 33004) |
| FC4 | 33004 | 0x80EC | active_power | I32 CDAB | /10 | kW | R | AC active power, + discharge (doc 33005) |
| FC4 | 33006 | 0x80EE | reactive_power | I32 CDAB | /10 | kvar | R | AC reactive power (doc 33007) |
| FC4 | 33008 | 0x80F0 | max_charge_power | U16 | /10 | kW | R | Max charge power now (BMS) (doc 33009) |
| FC4 | 33009 | 0x80F1 | max_discharge_power | U16 | /10 | kW | R | Max discharge power now (BMS) (doc 33010) |
| FC4 | 33010 | 0x80F2 | cell_temp_max | I16 | /10 | °C | R | Cell temperature, maximum (doc 33011) |
| FC4 | 33011 | 0x80F3 | cell_temp_min | I16 | /10 | °C | R | Cell temperature, minimum (doc 33012) |
| FC4 | 33012 | 0x80F4 | cell_temp_avg | I16 | /10 | °C | R | Cell temperature, average (doc 33013) |
| FC4 | 33013 | 0x80F5 | grid_frequency | U16 | /100 | Hz | R | Grid frequency (doc 33014) |
| FC4 | 33014 | 0x80F6 | total_charge | U32 CDAB |  | kWh | R | Accumulated charged energy (doc 33015) |
| FC4 | 33016 | 0x80F8 | total_discharge | U32 CDAB |  | kWh | R | Accumulated discharged energy (doc 33017) |
| FC4 | 33018 | 0x80FA | daily_charge | U32 CDAB | /10 | kWh | R | Energy charged today (doc 33019) |
| FC4 | 33020 | 0x80FC | daily_discharge | U32 CDAB | /10 | kWh | R | Energy discharged today (doc 33021) |
| FC4 | 33022 | 0x80FE | alarm1 | U16 |  |  | R | Alarm word 1 (doc 33023) |
| FC4 | 33023 | 0x80FF | alarm2 | U16 |  |  | R | Alarm word 2 (doc 33024) |
| FC4 | 33024 | 0x8100 | fault_code | U16 |  |  | R | Main fault code (doc 33025) |
| FC4 | 33025 | 0x8101 | rated_energy | U32 CDAB |  | kWh | R | Rated energy (doc 33026) |
| FC4 | 33027 | 0x8103 | rated_power | U16 | /10 | kW | R | Rated charge / discharge power (doc 33028) |

```bash
# leer SOC (0,1 %) de la Sungrow: IR dirección de protocolo 33000 (doc 33001); mbpoll con -0 usa base 0
mbpoll -m tcp -p <puerto> -a 1 -t 3 -0 -r 33000 -c 1 -1 <ip>
# parar el PCS: HR doc 43000 (protocolo 42999) = 0xCE (206); arrancar = 0xCF (207)
mbpoll -m tcp -p <puerto> -a 1 -t 4 -0 -r 42999 -1 <ip> 206
```

### Pruebas automáticas

`cd backend && uv run pytest -q`: `tests/test_battery.py` (dominio y planta), `test_battery_modbus.py` (lectura/escritura por
cada perfil) y `test_battery_api.py` (HTTP).

## Estación meteorológica (irradiancia + temperatura ambiente)

Panel "Estación meteorológica" → **+ Sensor**. Cada sensor es un esclavo Modbus RS-485 propio:
- sin puerto serie se expone como RTU-over-TCP;
- varios sensores pueden compartir el mismo puerto TCP (gateway) con unit id distintos.

El sensor ve el mismo cielo que los inversores (posición solar y nubes) en su propio plano (inclinación/azimut; vacío = el del arreglo FV, 0° = GHI). A eso suma el comportamiento del instrumento:
- ruido de medida;
- inercia del piranómetro (unos 5 s) y de la sonda de ambiente (unos 60 s);
- sesgo de calibración de la sonda;
- calentamiento del cuerpo al sol;
- humedad diaria y viento.

| Marca / modelo | Tipo | Mide | Serie por defecto | Mapa (direcciones PDU, base 0) |
|---|---|---|---|---|
| Kipp & Zonen SMP10 / SMP3 | Piranómetro termopila (clase A / C) | Irradiancia, T cuerpo | 19200 8E1, id 1 | FC04: 4 escala (0), **5 irradiancia W/m² int16**, 6 sin compensar, 7 desv. est., **8 T cuerpo ×0,1 °C** |
| SEVEN Sensor 3S-IS + 3S-AT + 3S-MT | Celda de referencia + PT1000 (EMI de Huawei) | Irradiancia, **T ambiente**, T módulo, HR, viento | 9600 8N1, id 1 | FC04: **12 irradiancia ×0,1 W/m²**, 15 T celda, **21 T ambiente**, 29 T módulo (×0,1 °C int16), 33 HR %, 52 dir. viento, 53 viento ×0,01 m/s. Lectura en bloque 0–53 permitida |
| Huawei EMI vía SmartLogger3000 | Estación EMI (Modbus TCP del SmartLogger) | Irradiancia plano + horizontal, **T ambiente**, T módulo, viento | TCP, unit id = dirección RS-485 de la EMI | FC03: 40031 viento ×10, 40032 dirección, 40033 T módulo ×10, **40034 T ambiente ×10**, **40035 irradiancia ×10 W/m²** (I16), 40036 irradiación diaria U32 ×1000 MJ/m², 40038 irradiancia 2 (horizontal), 40039 irradiación 2, 40041-42 custom, 40043/40045 irradiación U32 ×1000 kWh/m² |
| Renke RS-RA-N01-AL | Piranómetro fotoeléctrico (bajo costo) | Irradiancia | 4800 8N1, id 1 | FC03/FC04: **0 irradiancia W/m²**, 0x52 desviación (R/W), 0x7D0 dirección, 0x7D1 baudios |
| Renke RS-WS-N01 | Sonda T/HR | **T ambiente**, HR | 4800 8N1, id 1 | FC03/FC04: 0 HR ×0,1 %, **1 T ×0,1 °C int16** (VERIFICAR) |

El Kipp & Zonen no mide temperatura ambiente; en campo se instala con una sonda aparte (p. ej. Renke RS-WS en el mismo bus con otro unit id). Se dejaron fuera, hasta tener su mapa en un documento del fabricante, IMT Solar Si-RS485TC y Hukseflux SR30-D1. En la EMI de Huawei falta el bloque remapeado 51000+25·(dirección−1), que en el SmartLogger se lee con la dirección del propio SmartLogger.

mbpoll no habla RTU-over-TCP. Opciones:
- `modpoll -m enc` (referencias base 1);
- poner el sensor en un puerto serie (socat) y usar `mbpoll -m rtu`;
- pymodbus:

```python
from pymodbus import FramerType
from pymodbus.client import ModbusTcpClient
c = ModbusTcpClient("<ip>", port=<puerto>, framer=FramerType.RTU); c.connect()
print(c.read_input_registers(5, count=4, device_id=1).registers)   # Kipp: G, raw, σ, T cuerpo×10
print(c.read_input_registers(12, count=10, device_id=1).registers) # SEVEN: G×10 … T amb×10 en [9]
```

La EMI de Huawei es Modbus TCP normal, así que mbpoll sirve:

```bash
mbpoll -0 -m tcp -p <puerto> -a <id EMI> -t 4 -r 40031 -c 16 -1 <ip>   # 40034 T amb ×10, 40035 G ×10
```

## E/S remota: Decowell EX-1130 (Modbus TCP)

Acoplador de E/S remota (no es un PLC) con módulos de la serie EX. Admite hasta 32 módulos, 1024 bytes de entrada y 1024 de salida, y 8 clientes a la vez. Se agrega en el panel con **+ Acoplador**, en el orden físico de los módulos. El panel permite forzar entradas (clic en un canal DI, o mA en un canal AI) y muestra cada salida con su valor crudo.

| Zona | Direcciones | FC |
|---|---|---|
| Bits DI (canales digitales en orden de slot) | 0–8191 | 02 |
| Bits DO | 32768–40959 | 01 / 05 / 15 |
| Imagen de entrada (DI + AI, palabras) | 0–511 | 04 |
| Imagen de salida (DO + AO, palabras) | 2048–2559 | 03 / 06 / 16 |

- **Orden físico:** las direcciones siguen el orden de los slots. Si mueves un módulo, cambian las de todos los que vienen después.
- **Tamaños:** un módulo digital de 8 o 16 canales ocupa 1 palabra; uno de 32, 2. Un analógico de 4 canales ocupa 4 palabras; uno de 8, 8.
- **Ejemplo del fabricante:** con el riel EX-200H, EX-300H, EX-4014, EX-5014 quedan AI en 1–4 y AO en 2049–2052. Con los analógicos primero, AI en 0–3, AO en 2048–2051, DI en 4 y DO en 2052.

| Registro (FC03) | Dato |
|---|---|
| 4108 | Estado: b0 run, b1 watchdog vencido, b2 timeout (VERIFICAR) |
| 4109 | Contador de ejecución |
| 4110 | Enlace de los dos puertos Ethernet |
| 4112 / 4113 | Largo de la imagen de salida / entrada, en bits |
| 4119 | Versión del mapa |
| 4120–4121 | Diagnóstico colectivo de módulos |
| 4136–4139 | Estado por módulo (VERIFICAR) |
| 4144 | Tiempo restante del watchdog, ×10 ms |
| 4384 (rw) | Tiempo del watchdog, ×10 ms; 0 = apagado |
| 4385 (rw) | Escribir 1 reinicia el watchdog |
| 4401 (rw) | Timeout de conexión Modbus en s (defecto 30) |
| 4405 (rw) | Qué hacen las salidas si se pierde la comunicación: 0x0000 se apagan (defecto), 0x0002 mantienen el último valor |
| 10238 | Cantidad de módulos |

**Salida a prueba de fallos:** cualquier petición Modbus reinicia el watchdog y el timeout. Si pasa el tiempo del watchdog (4384) o el timeout (4401) sin peticiones, las salidas se comportan según 4405. Escribir una salida o 1 en 4385 rearma el acoplador.

**Supuestos (VERIFICAR):** el artículo de Decowell no da estos datos y no se leyó todavía el manual.
- Puerto: el simulador asigna uno libre; un equipo real usa 502.
- Canales: EX-200H con 16 DI y EX-300H con 16 DO.
- Rangos analógicos: EX-4014 y EX-5014 en 4–20 mA, con 0–32767 cubriendo el rango.
- Valor por defecto de 4384, y formato exacto de 4108 y 4136–4139.

Están en el manual de selección EX (PDF) y en el manual de usuario (ZIP), en Fuentes.

```bash
mbpoll -0 -m tcp -p <puerto> -a 1 -t 3 -r 0 -c 5 -1 127.0.0.1      # imagen de entrada
mbpoll -0 -m tcp -p <puerto> -a 1 -t 0 -r 32768 -1 127.0.0.1 1      # DO canal 1 = 1
mbpoll -0 -m tcp -p <puerto> -a 1 -t 4 -r 4401 -1 127.0.0.1 5       # timeout 5 s
```

### Equipos de maniobra por ficha técnica (un solo método de control)

Al agregar un interruptor se elige la **referencia real**. Esa referencia define el único método de control posible: si trae módulo de comunicación, se maneja por Modbus; si no, por cableado. Un mismo equipo no puede tener las dos vías. La investigación completa está en `docs/INVESTIGACION_MANIOBRA_TRAFOS.md`.

| Equipo | Control | Comportamiento simulado |
|---|---|---|
| Schneider ComPacT NSX100–630 + mando MT | Cableado: A2 cierra, A4 abre; contactos OF y SD | Cierre 80 ms, apertura 600 ms; máx. 4 maniobras/min (un cierre cada 15 s) |
| Schneider NSX + MTc + BSCM (IFM RTU o IFE TCP) | Modbus | Ver detalle abajo |
| ABB Tmax XT2–XT5 + MOE | Cableado; contactos Q y SY | Tiempos no publicados en lo revisado |
| Siemens 3VA + SEO520 | Cableado; contactos HS y AS | — |
| Schneider TeSys D LC1D (contactor) | Cableado; bobina mantenida A1–A2, contacto 13–14 | Sin disparo |

Detalle del NSX con BSCM:
- Órdenes: buffer de comandos en el registro 8000 (dirección 7999), con FC16 de 20 palabras. La palabra 0 vale 904 para abrir y 905 para cerrar.
- Estado del comando en el registro 8021: 3 en curso, 0 hecho, 151 disparado, 152 ya cerrado, 153 ya abierto, 158 maniobra previa en curso.
- Posición en el registro 32001: b0 OF, b1 SD, b2 SDE.

```bash
mbpoll -0 -m tcp -p <puerto> -a <id> -t 4 -r 32000 -1 127.0.0.1                 # estado (registro 32001)
mbpoll -0 -m tcp -p <puerto> -a <id> -t 4 -r 7999 127.0.0.1 904 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0   # abrir
```

Interruptores de escenarios anteriores:
- Un interruptor genérico que además estaba cableado al EX-1130 (dos vías de control) se convierte solo en NSX + MT y pierde su Modbus propio.
- Un genérico sin cableado queda como "legado" hasta que se le elija una referencia real.

### Totalizador cableado al EX-1130 (referencia Schneider ComPacT NSX + mando MT)

El interruptor tiene una sección **Cableado a E/S remota**. Las órdenes y contactos siguen los bornes del mando motorizado MT de Schneider ComPacT NSX (MT100/160, MT250, MT400/630).

| Borne MT / contacto | Función | Canal EX-1130 |
|---|---|---|
| A2 | Orden de cierre | DO |
| A4 | Orden de apertura | DO (modo pulsos) o NC del mismo relé (modo mantenido) |
| OF | Posición cerrado/abierto | DI |
| SD | Disparo | DI |
| B4–A1 | Alimentación del motor | — |
| L1 | Selector en manual | — |

- **1 DO mantenido:** DO en 1 cierra y en 0 abre. Si el EX-1130 apaga sus salidas por watchdog o timeout (4405 = 0), el totalizador abre.
- **2 DO por pulsos:** el flanco de subida en A2 cierra y el de A4 abre.
- **Ordenes rechazadas:** si el resorte está cargando o el interruptor está disparado, una orden mantenida queda pendiente y se ejecuta cuando se habilita.
- **Entradas cableadas:** las DI conectadas a OF y SD reflejan el interruptor y no se pueden forzar desde el panel.
- **Datos del fabricante:** cierre en menos de 80 ms, apertura en menos de 600–700 ms (las fuentes difieren) y máximo 4 maniobras por minuto.
- **Simplificaciones:** el simulador no modela esos tiempos, ni el selector auto/manu (L1), ni el SDE. Tras un disparo por falla eléctrica, Schneider exige rearme manual.

## Puertos serie en caliente

`docker-compose.yml` monta `/dev` del host en `/hostdev` (solo lectura) y habilita con `device_cgroup_rules` únicamente ttyUSB (188), ttyACM (166), ttyAMA (204) y ttyS0–3 (4:64–67). Un adaptador conectado con el contenedor ya en marcha aparece en «Comunicaciones → Actualizar» como `/hostdev/serial/by-id/...` (nombre estable). Consolas tty0–63, `/dev/tty` y ptmx siguen bloqueados.

## Topología por nivel de tensión

- **Barraje de MT** (> 1 kV): solo admite medidores, interruptor de entrada, interruptor "alimentador del transformador" y transformadores. No admite inversores, baterías, totalizador FV ni alimentador BESS.
- **Barraje de BT:** admite inversores, BESS, totalizador FV y alimentador BESS.
- **Alimentador del transformador abierto:** el transformador y todo su barraje de BT quedan sin tensión.

## Monitor térmico Tecsystem NT935 AD

Se agrega como opción en "Configurar" del transformador. Mapa del manual oficial 1MN0102 ("MODBUS MAPPING TABLE").

- **Comunicación:** solo Modbus RTU (RS-485), funciones 03 y 16; cualquier otra responde excepción 01. Por defecto: dirección 1, 19 200 baudios, paridad par.
- **Registros:** temperaturas en 25–40 (CHn: actual, máxima, alarma, disparo; con signo, 1 °C), relés en 15, estado e histórico por canal en 65–68, mandos en 9, error del último dato en 7.
- **Valores de fábrica:** alarma 90 °C, disparo 119 °C; CH4 120/140 °C y deshabilitado; FAN1 70/60 °C.
- **Escrituras:** se validan como paquete completo. Si la alarma es ≥ disparo, responde excepción 03 y el registro 7 queda en 01. Una escritura válida borra las máximas e indica RESET.
- **Modelo térmico:** transformador seco, aumento de 100 K a carga nominal, exponente 1,6, constante de tiempo de 30 min; los ventiladores dan +40 % de capacidad (VERIFICAR).
- **Modos:** "Automático seguro" (por defecto) mantiene el modelo 10 °C por debajo de la alarma; "Modelo físico libre" deja que una sobrecarga alarme o dispare.
- **Pruebas por canal:** se puede forzar la temperatura o simular sonda abierta (FOC) o en corto (FCC).
- Las direcciones se envían tal cual las da la tabla (sin −1, VERIFICAR en un equipo real).

## Tráfico Modbus

El botón "⇄ Tráfico Modbus" de la barra superior abre el registro de todas las peticiones (lecturas incluidas) de todos los equipos.

- **Filtros:** uno o varios equipos, o solo errores. Cada equipo muestra su ritmo (peticiones/s en los últimos 10 s).
- **Controles:** pausa y limpiar.
- **Cada fila:** hora con ms, equipo, unidad, función, dirección, cantidad, valores, resultado o excepción y PDU reconstruida (sin MBAP ni CRC).
- El servidor guarda las últimas 5000 peticiones.

## Interruptor MT: ABB VD4 + relé REF615

Va solo en barrajes de MT (> 1 kV); los equipos de BT no se ofrecen en MT ni al revés. El SCADA habla con el **REF615** (Modbus TCP o RTU), que es el que maneja el VD4. Mapa del manual oficial *REF615 Modbus Point List* 1MRS756581 C. Las direcciones PLC tienen base 1: dirección del protocolo = PLC − 1.

| PLC | Tabla | Dato |
|---|---|---|
| 138–140 | 3X/4X u16 ×1000 | Corriente A/B/C en × In (In = corriente nominal del equipo) |
| 152–157 | 3X/4X u16 ×1000 | Tensiones F-T y F-F en × Un |
| 161–166 | 3X/4X i32, palabra alta primero | P, Q, S totales (unidades kW/kvar/kVA VERIFICAR) |
| 167 | 3X/4X i16 ×1000 | Factor de potencia |
| 170–183 | 3X/4X | Indicaciones empaquetadas (columna reg.bit del manual) |
| 2027 | 3X/4X | Contador de maniobras |
| 2720 | 1X | Local/Remoto (1 = Remoto) |
| 2742 | 1X | TRPPTRC1 salida de disparo |
| 2834 | 1X | Interruptor cerrado |
| 2888 | 1X | PHLPTOC1 (51P-1) operación |
| 2052 / 2053 | 0X | Apertura / cierre directos |
| 2048 / 2049 + 2051 | 0X | Selección de apertura o cierre + ejecutar (SBO) |
| 2060 | 0X | Reset de indicaciones y LEDs (rearma el disparo) |

- 51P-1 simulado: 1,2 × In durante 2 s, luego dispara; el cierre queda bloqueado hasta el reset (ajuste real del relé VERIFICAR).
- Bits MCD simplificados: se ponen en 1 el ciclo en que cambia el valor momentáneo.
- No modeladas: estructuras de control con contraseña 8001–8025.
- Tiempos del VD4: cierre ≈ 60 ms, apertura ≈ 45 ms (VERIFICAR por variante).

Pendientes por falta de mapa: reconectador NOJA OSM15 + RC10 y monitor térmico Tecsystem NT935 AD.

## Inversores centrales (escala de MW)

Para planta utility: 1500 V CC, salida 600–690 V hacia transformador elevador (Eaton Envirotran Solar) y barraje de 13,2 kV.

| Ficha | kVA (nom / máx) | CA | MPPT | Ventana MPPT | Comunicación (ficha) | Mapa simulado |
|---|---|---|---|---|---|---|
| SMA Sunny Central 4000 UP | 4000 (35 °C) | 600 V | 1 × 4750 A | 880–1325 V | Ethernet, Modbus Server | SunSpec, unit 126 (VERIFICAR) |
| SMA Sunny Central 4200 UP | 4200 | 630 V | 1 × 4750 A | 921–1325 V | ídem | ídem |
| SMA Sunny Central 4600 UP | 4600 | 690 V | 1 × 4750 A | 1003–1325 V | ídem | ídem |
| Sungrow SG3125HV-31 / -32 | 3125 / 3437 | 630 / 660 V | 2 | 915 / 960–1300 V | RS485, Ethernet | Sungrow Modbus (VERIFICAR para centrales) |
| Sungrow SG3300UD | 3300 / 3399 | 630 V | 3 × 1435 A | 895–1500 V | RS485, Ethernet | ídem |
| Sungrow SG4400UD | 4400 / 4532 | 630 V | 4 × 1435 A | 895–1500 V | RS485, Ethernet | ídem |

- Hasta 400 strings por MPPT (los centrales llevan cientos en paralelo vía combiner boxes).
- Ejemplo: barraje 13 200 V (red) → Eaton 5000 kVA → barraje 690 V → SC 4600 UP.
- Fuentes: SMA SC4xxxUP-DS-en-33; Sungrow DS SG3125HV-31/32 V19, SG3300UD/SG4400UD V21.

## Transformadores MT/BT

Un transformador une un barraje de media tensión (por ejemplo 13 200 V trifásico, con la red de la empresa de energía) con uno de baja tensión.

- **Barraje de BT sin red propia:** su tensión sale de la de MT, ajustada por la relación de transformación, el tap y la caída por impedancia.
- **Flujo hacia MT:** lo que el barraje de BT consume o exporta aparece como carga o exportación en el de MT, con el mismo signo de potencia y en las tres fases. Los medidores en MT lo ven.
- **Pérdida de MT:** si MT queda sin tensión, BT también.

| Ficha | kVA | AT | BT (línea-línea) | Grupo | Taps |
|---|---|---|---|---|---|
| Siemens Colombia, poste, NTC 819 | 15–225 | 13 200 / 11 400 V | 214, 226, 228, 456 V | Dyn5 | +1/−3 × 2,5 % |
| Siemens Colombia, pedestal, NTC 819 | 630–2500 | 13 200 / 11 400 V | 214, 228, 460 V | Dyn5 | ±2 × 2,5 % |
| Eaton Envirotran Solar (elevador FV) | 500–3750 | 13 200 / 13 800 / 34 500 V | 480–800 V | VERIFICAR | ±2 × 2,5 % |

- **Validación:** la planta rechaza potencias, tensiones o taps que no estén en la ficha.
- **Tap:** es de vacío, en el devanado de AT. Cada paso positivo baja 2,5 % la tensión de BT.
- **Impedancia:** si no se da la de placa, se usa el mínimo de IEC 60076-5 (4 % hasta 630 kVA, 5 % hasta 1250 kVA, 6 % hasta 2500 kVA), marcado VERIFICAR. Las fichas remiten a NTC 819, que no es pública.
- **Sin modelar:** las pérdidas (las fichas no las traen) y la comunicación. El transformador no tiene Modbus; el monitoreo térmico, por ejemplo con Tecsystem NT935, es otro equipo.

## Equipos y mapas Modbus

- Todas las direcciones son **de protocolo (base 0)**. En las tablas, `/n` es el divisor de escala y `*` marca registros escribibles.
- El visor "Mapa Modbus" de cada equipo muestra la FC, el tipo, la ganancia, el orden de palabras, el valor crudo y el valor en vivo.
- Lo marcado **VERIFICAR** sale de documentación comunitaria. Confírmalo con el manual del fabricante y el firmware antes de usarlo en campo.
- Como en un equipo real:
  - Leer una dirección no definida devuelve la excepción 02.
  - Escribir un valor fuera de rango devuelve la excepción 03.
  - Un unit id desconocido no tiene respuesta.

### Inversores

| Equipo | kW | AC | Perfil | Modbus | Unit |
|---|---|---|---|---|---|
| Huawei SUN2000-5KTL-L1 | 5 | 1F 220 V | huawei | tcp/rtu | 1 |
| Huawei SUN2000-7.6KTL-USL0 | 7,6 | 1F 240 V | huawei | tcp/rtu | 1 |
| Huawei SUN2000-10KTL-M1 | 10 | 3F 400 V | huawei | tcp/rtu | 1 |
| Huawei SUN2000-100KTL-M1 | 100 | 3F 400 V | huawei | tcp/rtu | 1 |
| Huawei SUN2000-100KTL-USH0 | 100 | 3F 480 V | huawei | tcp/rtu | 1 |
| Huawei SUN2000-330KTL-H1 | 300 | 3F 800 V | huawei | tcp/rtu | 1 |
| Sungrow SG5.0RS | 5 | 1F 230 V | sungrow | tcp/rtu | 1 |
| Sungrow SG10RT | 10 | 3F 400 V | sungrow | tcp/rtu | 1 |
| Sungrow SG110CX | 110 | 3F 400 V | sungrow | tcp/rtu | 1 |
| Sungrow SG125HV | 125 | 3F 600 V | sungrow | tcp/rtu | 1 |
| Sungrow SG350HX | 320 | 3F 800 V | sungrow | tcp/rtu | 1 |
| Solis S6-GR1P5K | 5 | 1F 220 V | solis | rtu | 1 |
| Solis S5-GC50K | 50 | 3F 400 V | solis | rtu | 1 |
| Solis 255K-EHV-5G | 255 | 3F 800 V | solis | rtu | 1 |
| Growatt MIN 6000TL-X | 6 | 1F 230 V | growatt | rtu | 1 |
| Growatt MID 30KTL3-X | 30 | 3F 400 V | growatt | rtu | 1 |
| Growatt MAX 100KTL3-X LV | 100 | 3F 400 V | growatt | rtu | 1 |
| Fronius Primo 7.6-1 208-240 | 7,6 | 1F 240 V | SunSpec | tcp/rtu | 1 |
| Fronius Symo 15.0-3 480 | 15 | 3F 480 V | SunSpec | tcp/rtu | 1 |
| Fronius Tauro 100-3-D | 100 | 3F 400 V | SunSpec | tcp | 1 |
| SMA Sunny Boy 6.0-US | 6 | 1F 240 V | SunSpec | tcp | 126 |
| SMA STP 110-60 | 110 | 3F 400 V | SunSpec | tcp | 126 |
| SMA SHP 150-20 | 150 | 3F 600 V | SunSpec | tcp | 126 |

La tensión AC importa. Por ejemplo, un 100KTL-M1 (400 V) en un barraje de 480 V queda en "sobretensión de red", igual que en campo. El formulario lo advierte antes de crearlo.

**Huawei** (holding FC03):

| Grupo | Registros |
|---|---|
| DC | 32016+ PV V/10 e I/100 por string; 32064 P entrada I32/1000 kW |
| AC | 32066-32071 V/10; 32072-32076 I/1000; 32080 P activa I32/1000; 32082 Q; 32084 FP/1000; 32085 Hz/100 |
| Estado | 32086 η/100; 32087 °C/10; 32088 MΩ/1000; 32089 estado (0x0000 standby, 0x0200 en red, 0x0300 falla…); 32090 código de falla |
| Energía | 32106 total/100 kWh; 32114 diaria/100 |
| Control | 40122* FP; 40125* límite %/10; 40126* límite W; 40200*/40201* encender/apagar |

**Sungrow**: la documentación es base 1 y aquí se usa protocolo = doc − 1. Los U32 van con la palabra baja primero.

| Grupo | Registros |
|---|---|
| Energía | IR 5002 diaria/10; 5003 total |
| Temperatura | IR 5007 °C/10 |
| DC | IR 5010-5015 MPPT V/I; 5016 P DC |
| AC | IR 5018-5023 V/I; 5030 P activa; 5032 Q; 5034 FP/1000; 5035 Hz/10 |
| Estado | IR 5037 estado (0x0000 run, 0x5500 falla, 0x1200 standby…); 5044 código de falla; 5070 aislamiento |
| Control | HR 5005* start/stop (0xCF/0xCE); 5006* habilitar límite (0xAA/0x55); 5007* límite %/10; 5018* FP |

**Solis** (direcciones literales 33xxx):

| Grupo | Registros |
|---|---|
| Energía | IR 33029 total; 33035 hoy/10 |
| DC | IR 33049-33056 V/I DC; 33057 P DC |
| AC | IR 33073-33078 V/I AC; 33079 P activa; 33081 Q |
| Estado | IR 33093 °C/10; 33094 Hz/100; 33095 estado |
| Control | HR 43007* on/off; 43052* límite %/100; 43070* habilitar |

**Growatt** (V1.39):

| Grupo | Registros |
|---|---|
| Estado | IR 0 estado; 93 °C/10; 105 código de falla |
| DC | IR 1 Ppv/10; 3+ PV V/I/P |
| AC | IR 35 Pac/10; 37 Hz/100; 38-48 por fase |
| Energía | IR 53 hoy/10; 55 total/10 |
| Control | HR 0* on/off; 3* potencia activa % |

**SunSpec** (Fronius, SMA): holding desde 40000 "SunS". La cadena de modelos es 1, 101/102/103 (inversor), 120, 123 (controles), 160 (MPPT) y fin 0xFFFF.
- Escala: factores dinámicos `*_SF`.
- Controles del modelo 123: `Conn`, `WMaxLimPct`, `WMaxLimPct_RvrtTms`, `WMaxLim_Ena`, `OutPFSet`. En la Symo 480 están en 40154-40164.

### Medidores

| Equipo | Sistemas | Modbus | Serie por defecto |
|---|---|---|---|
| Chint DTSU666 (-H Huawei) | 3P4W, 3P3W, 1P3W | RTU | 9600 8N1, id 1 |
| Chint DDSU666 (-H Huawei) | 1P2W | RTU | 9600 8N1, id 1 |
| Eastron SDM630-Modbus V2 / MCT | 3P4W, 3P3W, 1P3W, 1P2W | RTU | 9600 8N1, id 1 |
| Eastron SDM120-Modbus | 1P2W | RTU | 9600 8N1, id 1 |
| Schneider PowerLogic PM5560 | todos | TCP + RTU | 19200 8E1, id 1 |
| EmsiTech P2000-D 160A (B2000) | 3P4W, 1P3W, 1P2W | RTU | no documentado: 9600 8N1, id 1 (VERIFICAR) |
| EmsiTech P2000-T (B2000, TC/TP) | 3P4W, 1P3W, 1P2W | RTU | no documentado (VERIFICAR) |

**DTSU666** (holding FC03, float32 ABCD):

| Grupo | Registros |
|---|---|
| Configuración | 0x0006* IrAt (TC); 0x0007* UrAt (TP) |
| Medidas en el secundario | 0x2000-0x2005 tensiones; 0x200C… corrientes; 0x2012 Pt; 0x201A Qt; 0x202A FP; 0x2044 Hz |
| Energías (kWh primario) | 0x401E importada total; 0x4028 exportada total; 0x4020-0x4026 y 0x402A-0x4030 tarifas 1-4 |

Las medidas instantáneas están en el secundario: el SCADA multiplica por IrAt y UrAt.

**Ojo**: el gatewayEMS del proyecto lee 0x4026/0x4030 (tarifa 4). Confirmar cuál usa el equipo real antes de fijar la plantilla.

**DDSU666**:

| Grupo | Registros |
|---|---|
| Medidas | 0x2000 V; 0x2002 I; 0x2004 P; 0x200A FP; 0x200E Hz |
| Energía | 0x4000 importada; 0x400A exportada |

**SDM630 / SDM120** (input FC04, float32):

| Grupo | Registros |
|---|---|
| Por fase | 0-4 V F-N; 6-10 I; 12-16 P; 24-28 Q; 30-34 FP |
| Totales | 52 P total; 70 Hz |
| Energía | 72 kWh importada; 74 kWh exportada |
| Otros | 200-204 V F-F; 224 I neutro |
| Configuración | HR 10*, 20*, 28* |

**PM5560**: la documentación es base 1 y aquí se usa protocolo = doc − 1. Las medidas son float32.

| Grupo | Registros |
|---|---|
| Corrientes | 2999 Ia; 3005 In |
| Tensiones | 3019 Vab; 3027 Van |
| Potencias | 3053-3059 P; 3061-3067 Q; 3069-3075 S |
| Otros | 3083 FP total (formato 4 cuadrantes); 3109 Hz |
| Energía | 2699/2701 kWh entregada/recibida (float); 3203/3207 Wh INT64 |

**EmsiTech P2000 / B2000**: medidor de Emsi Technologies Colombia (Bogotá); el OEM es Microstar / Bluestar (China).
- Variantes:
  - P2000-D 160A: directo 10(160) A, 65/112–277/480 V, clase 1. Su ficha declara "DLMS, IEC 62056-21 o MODBUS".
  - P2000-T: con TC/TP, 1(10) A, clase 0,2S/0,5S. Su ficha solo declara DLMS, así que el Modbus es una suposición.
- El mapa sale de `MODBUS B2000 OBIS.doc`. Las direcciones son hex y cada registro trae su código OBIS. Todos los registros son float32 salvo los tiempos y el reloj.

| Grupo | Registros |
|---|---|
| Energía actual (A1) | 0x8010 importada total; 0x8012-0x8018 tarifas 1-4; 0x8020 exportada (+0x8022…); 0x8110 / 0x8120 kvarh importados / exportados |
| Cierres de mes (A1) | mes anterior 0x8410 / 0x8420 / 0x8510 / 0x8520; hace dos meses 0x8810 / 0x8820 / 0x8910 / 0x8920 |
| Demanda máxima (A2) | 0x9010 / 0x9020 / 0x9110 / 0x9120 (+ tarifas), en bloque de 15 min; fecha de la demanda en 0xA000-0xA009 |
| Tiempo real (A3) | 0xA612-0xA616 V; 0xA622-0xA626 I; 0xA630 P total (− = exporta); 0xA632-0xA636 P por fase; 0xA640 Q; 0xA650 FP; 0xA660 S |
| Reloj (A6) | 0x1040-0x1045 AAAA MM DD hh mm ss |
| Máximos/mínimos (A7) | máximos desde 0x1115 y mínimos desde 0x11C4; cada uno es 1 registro de valor + 6 de fecha y hora (V, I, P, Q, S, FP, Hz) |

**Lectura por bloques de memoria** (comportamiento del equipo, simulado):
- Cada lectura debe quedar completa dentro de un solo bloque. Puede ser parcial, pero nunca más larga que el bloque.
- Una lectura que cruza de un bloque a otro responde con la excepción 02.
- Bloques:
  - Energía y demanda: 10 registros por magnitud (total + 4 tarifas), por ejemplo 0x8010-0x8019.
  - Tiempo real: 0xA612-0xA617 (V), 0xA622-0xA627 (I), 0xA630-0xA637 (P), 0xA640-0xA647 (Q), 0xA650-0xA657 (FP) y 0xA660-0xA661 (S).
  - Fechas de demanda: 5 registros por bloque.
  - Reloj: 0x1040-0x1045.
  - Máximos y mínimos: 7 registros por magnitud.
- El visor "Mapa Modbus" muestra en qué bloque está cada registro.
- En el SCADA, cada bloque debe ser una petición aparte (no agrupar lecturas entre bloques).

**Lo que el documento no dice** (supuesto en el simulador; confirmar con EmsiTech o leyendo un equipo real):
- Código de función: se asume FC03.
- Orden de palabras: se asume ABCD.
- Unidades: kWh, kW, V y A.
- Escalas de la tabla A7: ×0,1 V, ×0,01 A, ×0,001 kW.
- Parámetros serie y unit id por defecto.

**Otras notas del documento:**
- No hay frecuencia en tiempo real; solo aparece en los máximos y mínimos de A7.
- La fila "A614-1615" es una errata del documento por A614-A615.
- La tabla A5 no existe en el documento.
- C2000 (1F2H 120 V) y D2000 (2F3H 120/208 V) son solo DLMS + LoRa: no se pueden leer por Modbus.

### Puertos

- Hay un servidor por equipo. TCP empieza en 5021 y sigue consecutivo, o usa el puerto que se escriba.
- RTU sin puerto serie funciona como **RTU-over-TCP**: tramas RTU con CRC sobre TCP.
- RTU con puerto serie real: todos los equipos del mismo puerto comparten el bus RS-485, cada uno con su unit id.

Bus RS-485 compartido:
- Todos los equipos (medidores e inversores) pueden ir en el mismo puerto serie, cada uno con su unit id. Se pueden agregar más después, y el servidor de ese puerto se reinicia con la lista nueva (corte de unos 50 ms).
- Al agregar varios a la vez, los ids se asignan consecutivos y se saltan los ya ocupados.
- Un id repetido se rechaza indicando el primero libre.
- Todos los equipos de un puerto deben usar los mismos baudios y la misma paridad.
- En Docker, mapear el puerto en `devices:` (`/dev/ttyUSB0:/dev/ttyUSB0`).

Probar RTU sin hardware:

```bash
socat -d -d pty,raw,echo=0,link=/tmp/ttySIM0 pty,raw,echo=0,link=/tmp/ttySIM1
# en el simulador escribir /tmp/ttySIM0 como puerto; el SCADA o mbpoll leen /tmp/ttySIM1
mbpoll -m rtu -a 1 -b 9600 -P none -t 3:float -r 1 -c 3 /tmp/ttySIM1   # SDM630, tensiones (mbpoll es base 1)
```

Probar TCP: `mbpoll -m tcp -a 1 -p 5022 -t 4:int -B -r 32081 -c 1 127.0.0.1` (P activa de Huawei).

## Fuentes

- Schneider Electric, ComPacT NSX100–630, esquemas de cableado del mando motorizado MT/MTc (A2, A4, B4, A1, L1, SDE): https://storage.electrika.com/flips/1176-schn-pwr-compact-nsx-08/files/assets/basic-html/page-168.html
- Schneider Electric, mando MT400/630 LV432641 (tiempos de respuesta, 4 maniobras/min): https://eshop.se.com/id/compact-nsx-less630-motor-mechanism-mt400-630-208-277-v-60hz-220-240-v-50-60hz-lv432641.html
- Decowell, "EX-1130 Modbus TCP process data mapping and fail-safe output planning" (2026-09-04): https://decowellauto.com/ex-1130-modbus-tcp-process-data-mapping-and-fail-safe-output-planning/
- Decowell, manual de selección serie EX: https://decowellauto.com/wp-content/uploads/2026/07/EX-Series-Selection-Manual-V260702-010.pdf — manual de usuario EX: https://decowellauto.com/wp-content/uploads/2026/07/EX-series-user-manual.zip
- Investigación del proyecto: `docs/plan/01_INVESTIGACION_EQUIPOS.md` y `05_ADQUISICION_MODBUS.md`.
- Fichas técnicas de cada fabricante.
- Huawei "SUN2000 Modbus Interface Definitions".
- Sungrow "Communication Protocol of PV Grid-Connected String Inverters", con el binding de openHAB y el PDF de ioBroker.
- solis-modbus.readthedocs.io.
- Growatt Modbus RTU Protocol V1.39.
- SunSpec Information Model.
- Chint: mapas de aggsoft y foro de ioBroker (protocolo DTSU666).
- Eastron SDM630/SDM120 protocol.
- Schneider PM5500 register list.
- Kipp & Zonen SMP Modbus manual y SMP12 Modbus appendix V230731.
- Huawei SmartLogger ModBus Interface Definitions, Issue 35 (2020), §2.3 tabla 2-4.
- BESS (mapas ilustrativos, VERIFICAR): SunSpec modelos 701/704/713/802, registros de batería de Huawei SUN2000/LUNA2000 (zona 37000) y fichas públicas de Huawei LUNA2000 Smart String ESS y Sungrow PowerTitan.
- SEVEN Sensor, "Setting Instructions for Huawei Weather Station" (tabla 2).
- Renke PR-300 / RS-RA-N01 manual (§4.3).

## Mandos escribibles de inversores (mapas oficiales)

Cada escritura se aplica al inversor simulado y se propaga: barraje BT (por fase) → interruptores → transformador (caída por X·Q) → barraje MT → medidores y relés. Ajustes sin física simulada (protecciones, curvas, zona horaria) se aceptan, validan rango y se leen de vuelta.

- **Huawei SUN2000** (Interface Definitions Issue 05, 2023): 40000 hora, 40037/40038 Q-U, 40120 P fija kW, 40122 FP, 40123 Q/S, 40125 P %, 40126 P fija W, 40129 Q nocturna, 40196, 40198, 40200/40201 arranque/parada, 42000 código de red, 42015/42017 gradientes Q/P %/s, 42019 validez del mando (revierte), 42405 failsafe, 43006 zona horaria, 45086. Curvas 40133/40154/40175 no simuladas.
- **Sungrow SG** (protocolo V1.1.85, 2026): 5006 marcha/paro, 5007/5008 límite %, 5039 límite kW, 5010/5011/5015 límite de inyección (guardado), 5019 FP (requiere 5036 = 0xA1), 5020 sobrecarga, 5033/5035 SVG nocturno, 5034 local/remoto (local rechaza escrituras), 5036 modo reactiva, 5037/5040 Q % / kvar (requiere 0xA2), 5041/5042 PID.
- **SunSpec modelo 123** (SMA, Fronius…): Conn, WMaxLimPct/Ena/RvrtTms, OutPFSet/Ena/RvrtTms, VArWMaxPct/VArMaxPct/VArAvalPct + VArPct_Mod/Ena/RvrtTms (Mod 3 aproximado con VArMax, VERIFICAR).
- **Growatt** (Protocol II V1.39): HR0 on/off, HR3 P %, HR4 Q %, HR5 FP, HR89 PFModel (0 FP=1, 1 FP, 4/5 Q sub/sobreexcitado — codificación VERIFICAR), HR1/2/15–22/30/45–51/52–81 guardados.
- **Solis**: 43007, 43052, 43070 + 43050 modo, 43051 Q (modo 4), 43054 FP (modo 3) — escalas VERIFICAR (solo hay protocolo público "sin control").

## Medidores de mercado (Siemens, Gavazzi, Janitza)

Mapas tomados de los documentos oficiales; los tres se prueban leyendo por Modbus TCP en `backend/tests/test_market_meters.py`.

| Medidor | Documento | Lectura | Formato | Puntos clave |
|---|---|---|---|---|
| Siemens SENTRON PAC3200 | Manual A5E01168664B-04, tabla 3-6 | FC03 y FC04 (mismo mapa) | float32; energías Double 64 bit | 1 Va-n · 13 Ia · 65 P total W · 69 FP · 55 Hz · 801/805 Ea importada T1/T2 Wh · 809/813 exportada |
| Carlo Gavazzi EM24-DIN E1 | Protocolo EM24_E1 rev 1.2 | FC03 y FC04 | INT32 con palabras LSW→MSW | 0x0000 V L1-N ×10 · 0x0028 W sys ×10 · 0x0033 Hz ×10 · 0x0034 kWh(+) ×10 · 0x004E kWh(−) ×10 |
| Janitza UMG 96RM | Manual 33.03.156, lista de direcciones | FC03 | float32 big-endian | 19000 U L1-N · 19026 P suma W · 19050 Hz · 19068 Wh consumida · 19076 Wh entregada |

- PAC3200: todo se acumula en tarifa 1 (la tarifa 2 solo cuenta si se conmuta por entrada digital o mando).
- EM24: FP negativo = capacitivo (lead). El código de identificación 0x000B solo responde a lecturas de 1 palabra: no está modelado.
- Janitza: RS-485 8N2, 115,2 kbps de fábrica; Modbus TCP en las variantes -E / -PN.

## Totalizadores ACB (bastidor abierto)

Interruptores de 800–6300 A con mando cableado (bobinas y contactos por E/S remota):

| Interruptor | Cierre | Apertura | Recarga resorte | Contactos |
|---|---|---|---|---|
| Schneider MasterPacT MTZ2/MTZ3 + MCH + XF + MX | XF 70–80 ms | MX 55 ms | MCH 3–4 s (esperar ≥ 4 s antes de XF) | OF aux, SDE disparo |
| ABB SACE Emax 2 E2.2–E6.2 + M + YC + YO | YC 50 ms | YO 55 ms (35 ms en E1.2) | M 5–10 s | Q/1 aux, S51 disparo |

Las versiones comunicantes (MicroLogic X + IFE, Ekip Com) y el Siemens 3WA no están modeladas: no se obtuvo mapa o tiempos oficiales.
