<p align="center">
  <img src="docs/img/banner.svg" alt="GridBench — simulador de planta eléctrica y solar con Modbus TCP/RTU" width="100%">
</p>

<p align="center">
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white">
  <img alt="pymodbus" src="https://img.shields.io/badge/pymodbus-TCP%20%7C%20RTU-f59e0b">
  <img alt="React + TypeScript" src="https://img.shields.io/badge/React-TypeScript-3178C6?logo=typescript&logoColor=white">
  <img alt="Docker" src="https://img.shields.io/badge/Docker-Linux-2496ED?logo=docker&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/pytest-104%20passing-22c55e">
  <img alt="Licencia MIT" src="https://img.shields.io/badge/licencia-MIT-blue">
</p>

**GridBench** simula una planta eléctrica con generación solar: barrajes, inversores, medidores, baterías, transformadores, interruptores, consumos y estación meteorológica. **Cada equipo abre su propio servidor Modbus** con el mapa de registros de su fabricante. Así un SCADA, un PLC o un datalogger se prueba contra la planta como si estuviera en campo, sin tener los equipos.

> Toda la física está enlazada: el sol mueve los inversores, la potencia baja por el barraje, cruza el transformador y llega al medidor de frontera. Si un SCADA escribe un límite de potencia en el inversor, el medidor lo ve segundos después.

<p align="center">
  <img src="docs/img/dashboard.png" alt="Dashboard de GridBench: balance energético, sol y nubes, barraje de 800 V" width="100%">
</p>

---

## Contenido

- [Qué hace](#qué-hace)
- [Cómo funciona](#cómo-funciona)
- [Catálogo de equipos](#catálogo-de-equipos)
- [Arranque rápido](#arranque-rápido)
- [Probar con un maestro Modbus](#probar-con-un-maestro-modbus)
- [Desarrollo](#desarrollo)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Manual técnico](docs/MANUAL.md)
- [Licencia](#licencia)

## Qué hace

| | |
|---|---|
| **Modbus por equipo** | TCP (un puerto por equipo, o un puerto compartido con distinto unit id como un datalogger) y RTU por puertos serie reales o RTU sobre TCP. Mapas, escalas, orden de palabras y códigos de excepción del manual del fabricante. |
| **Mandos que actúan** | Límite de potencia, factor de potencia, reactiva, rampas, arranque y parada escritos por Modbus cambian la generación y se propagan al barraje, al transformador y a los medidores. |
| **Sol y clima** | Posición solar real por sitio y hora, nubes que recorren los inversores con desfase, temperatura de módulo y pérdidas. Reloj acelerable hasta 300×. |
| **Consumos sin Modbus** | Casas, comercios e industrias con motores (arranque directo, suave o variador), bancos de condensadores y ventanas de reactiva; cuadrantes IEC 62053-23. La generación propia cubre primero la carga más cercana. |
| **Balance energético** | Generación, carga, importación y exportación, autoconsumo y BESS en vivo, con el acumulado del día simulado. |
| **Fuera de servicio** | Apaga cualquier equipo sin borrarlo: la simulación sigue y muestra el efecto en cascada (barraje sin tensión, medidor sin lectura, etc.). |
| **Guardar y compartir** | Exporta la planta a un archivo `.gbsim` cifrado (AES-256-GCM + scrypt) y comprimido (LZMA2); una planta típica ocupa ~1 KB. |
| **Tráfico en vivo** | Monitor de peticiones Modbus por equipo: función, dirección, valores, excepción y PDU. |

<table>
  <tr>
    <td width="50%"><img src="docs/img/meter-consumers.png" alt="Medidor Siemens PAC3200 y consumo industrial con cuadrante de reactiva"></td>
    <td width="50%"><img src="docs/img/modbus-traffic.png" alt="Monitor de tráfico Modbus por equipo"></td>
  </tr>
  <tr>
    <td align="center"><sub>Medidor de frontera y consumo industrial en cuadrante I</sub></td>
    <td align="center"><sub>Tráfico Modbus en vivo (FC03/FC04 por equipo)</sub></td>
  </tr>
</table>

## Cómo funciona

### Arquitectura

```mermaid
flowchart LR
    subgraph Cliente["Tu sistema bajo prueba"]
        SCADA["SCADA / PLC / datalogger"]
    end

    subgraph GB["Contenedor GridBench"]
        direction TB
        UI["Dashboard web<br/>React + Tailwind"]
        API["API REST + WebSocket<br/>FastAPI :8095"]
        ENG["Motor de simulación<br/>paso de 1 s · reloj acelerable"]
        MB["Servidores Modbus<br/>uno por equipo"]
        UI <-->|"/api · /ws/state"| API
        API <--> ENG
        ENG <-->|"registros ⇄ estado físico"| MB
    end

    SCADA <-->|"Modbus TCP :502 / :5021+"| MB
    SCADA <-->|"Modbus RTU · RS-485"| MB
```

### Flujo de potencia en cascada

Cada segundo simulado el motor resuelve la planta en este orden. Un cambio en cualquier punto (nube, mando Modbus, interruptor abierto, equipo apagado) aparece aguas abajo en el mismo paso.

```mermaid
flowchart LR
    SUN["☀ Sol y nubes<br/>irradiancia en el plano"] --> PV["Campo FV<br/>kWp, temperatura"]
    PV --> INV["Inversores<br/>MPPT, límites, rampas, Q/FP"]
    INV --> BUS["Barraje BT<br/>P, Q por fase, V, f"]
    BESS["BESS<br/>carga / descarga"] <--> BUS
    LOAD["Consumos<br/>motores, condensadores"] --> BUS
    BUS --> BRK["Interruptor<br/>totalizador"]
    BRK --> TR["Transformador<br/>relación, tap, pérdidas"]
    TR --> MV["Barraje MT"]
    MV --> MTR["Medidor de frontera<br/>importa / exporta"]
    MTR --> GRID["Red"]
```

### Qué pasa cuando el SCADA escribe

```mermaid
sequenceDiagram
    autonumber
    participant S as SCADA
    participant I as Inversor Huawei (Modbus)
    participant E as Motor de simulación
    participant M as Medidor de frontera (Modbus)

    S->>I: FC06 · 40125 = 300 (límite 30 %)
    I->>E: mando validado (rango y tipo del manual)
    E->>E: rampa de potencia, barraje, transformador
    E-->>I: 32080 potencia activa ≤ 30 %
    E-->>M: P importada / exportada recalculada
    S->>M: FC03 / FC04 lectura de potencia y energía
    M-->>S: valores coherentes con el nuevo límite
```

### Un equipo fuera de servicio

```mermaid
flowchart TB
    OFF["⏻ Apagar transformador"] --> DEAD["Barraje BT aguas abajo<br/>sin tensión"]
    DEAD --> INVT["Inversores: sin red<br/>potencia 0, contadores conservados"]
    DEAD --> MT["Medidor del barraje<br/>tensiones y corrientes en 0"]
    OFF --> MB["Su servidor Modbus se desconecta<br/>(el SCADA ve el timeout)"]
    OTHER["Resto de la planta"] --> RUN["Sigue simulando"]
```

## Catálogo de equipos

Cada referencia viene de su ficha técnica y del manual Modbus del fabricante, con **un único método de control** por referencia. Lo que no está confirmado en un documento oficial queda marcado **VERIFICAR** en el catálogo.

| Familia | Marcas y modelos |
|---|---|
| **Inversores FV** (30) | Huawei SUN2000 (5 kW – 330 kW) · Sungrow SG (5 kW – 4,4 MW) · SMA Sunny Boy, Tripower, Highpower, Sunny Central UP · Fronius Primo, Symo, Tauro · Solis · Growatt |
| **Medidores** (10) | Siemens SENTRON PAC3200 · Schneider PowerLogic PM5560 · Janitza UMG 96RM · Carlo Gavazzi EM24 · Eastron SDM630 / SDM120 · Chint DTSU666 / DDSU666 · EmsiTech P2000 |
| **Baterías BESS** (6) | Huawei LUNA2000 · Sungrow PowerTitan 2.0 / 3.0 · BESS genérico SunSpec (modelos 701, 713, 802, 704; disposición ilustrativa) |
| **Interruptores** (8) | ACB Schneider MasterPacT MTZ2/3 · ABB SACE Emax 2 · MCCB Schneider ComPacT NSX (cableado o Modbus BSCM) · ABB Tmax XT · Siemens 3VA · contactor TeSys D · MT: ABB VD4 + relé REF615 |
| **Transformadores** (3) | Siemens poste y pedestal (≤ 15 kV) · Eaton Envirotran Solar |
| **Meteorología** (6) | Kipp & Zonen SMP10 / SMP3 · SEVEN Sensor 3S · Huawei EMI (SmartLogger) · Renke |
| **E/S remota** | Decowell EX-1130 con módulos EX-200H, EX-300H, EX-4014, EX-5014 (mando cableado de interruptores) |

<p align="center">
  <img src="docs/img/inverters.png" alt="Dos inversores Huawei SUN2000-330KTL-H1 en paralelo en el puerto 503, unit id 1 y 2" width="85%">
</p>

## Arranque rápido

Requisitos: Linux con Docker y Docker Compose.

```bash
git clone git@github.com:soric91/gridbench.git
cd gridbench
docker compose up -d --build
```

Abre **http://localhost:8095**. El contenedor usa red `host`, así cada equipo abre su puerto Modbus en caliente y queda visible desde la LAN.

1. **Crear barraje** → tensión y sistema (por ejemplo 800 V trifásico).
2. **+ Inversores** → marca, modelo, cantidad, unit id y puerto (puede ser el mismo puerto con distinto unit id, como un datalogger).
3. Activa **Red presente**: los inversores verifican la red y arrancan.
4. Agrega medidor, consumos, BESS o transformador según la prueba.

```bash
docker compose logs -f     # logs
docker compose down        # detener (la planta queda en el volumen gridbench-data)
docker compose down -v     # detener y borrar la planta
```

## Probar con un maestro Modbus

Ejemplo con dos Huawei de 300 kW en el puerto 503 (unit id 1 y 2) y un Siemens PAC3200 en el 5030 (unit id 10):

```python
import asyncio, struct
from pymodbus.client import AsyncModbusTcpClient

async def main():
    inv = AsyncModbusTcpClient("127.0.0.1", port=503)
    await inv.connect()
    for uid in (1, 2):
        r = await inv.read_holding_registers(32080, count=2, device_id=uid)   # P activa, I32 W
        print(f"inversor {uid}: {((r.registers[0] << 16) | r.registers[1]) / 1000:.1f} kW")

    pac = AsyncModbusTcpClient("127.0.0.1", port=5030)
    await pac.connect()
    r = await pac.read_holding_registers(65, count=2, device_id=10)           # P total, float W
    print("frontera:", struct.unpack(">f", struct.pack(">HH", *r.registers))[0] / 1000, "kW")

asyncio.run(main())
```

Con `mbpoll` (direcciones base 1):

```bash
mbpoll -m tcp -p 503 -a 1 -r 32081 -c 2 -t 4 -1 127.0.0.1
```

## Desarrollo

```bash
# backend: FastAPI + pymodbus (http://localhost:8095)
cd backend
uv sync
uv run gridbench

# frontend: rsbuild + React + TypeScript + Tailwind (http://localhost:3000)
cd frontend
npm install
npm run dev

# pruebas: arrancan servidores Modbus reales y los leen como un cliente externo
cd backend
uv run pytest -q
```

## Estructura del proyecto

```
gridbench/
├── backend/
│   ├── src/gridbench/
│   │   ├── api/          # FastAPI: REST, WebSocket de estado y enlace interno
│   │   ├── devices/      # catálogo y mapas de registros por fabricante
│   │   │   └── profiles/ # Huawei, Sungrow, SMA/SunSpec, medidores, BESS, sensores…
│   │   ├── domain/       # física de cada equipo: inversor, batería, consumo, trafo…
│   │   └── engine/       # simulación, flujo de potencia, balance, escenario
│   └── tests/            # pytest con servidores Modbus reales
├── frontend/src/         # dashboard: barrajes, unifilar, balance, tráfico Modbus
├── docs/
│   ├── MANUAL.md         # referencia completa: mapas, API, decisiones de modelado
│   └── img/
├── scripts/              # utilidades de red para pruebas en LAN
├── Dockerfile
└── docker-compose.yml
```

## Licencia

[MIT](LICENSE) © 2026 soric91

---

<sub>Los nombres de fabricantes y modelos se usan solo para identificar el mapa de registros que se simula. GridBench no está afiliado a ninguno de ellos.</sub>
