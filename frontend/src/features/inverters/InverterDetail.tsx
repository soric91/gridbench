import { useEffect, useRef, useState } from 'react';
import { api } from '../../api/client';
import type { Catalog, Inverter, Mppt, Site } from '../../api/types';
import { Badge, Button, ErrorNote, Modal, SectionTitle, Stat, Toggle } from '../../ui/kit';
import { fmt, PHASES } from '../../ui/format';
import { trend } from '../../api/trends';
import { LineChart } from '../../ui/LineChart';
import { Bar, Gauge } from '../../ui/viz';
import { ModbusBadge } from '../registers/ModbusBadge';
import { RegisterViewer } from '../registers/RegisterViewer';
import { toTransport, TransportEditor, type TransportDraft } from '../../ui/TransportEditor';
import { stateTone } from './InverterCard';
import { MpptEditor } from './MpptEditor';

interface Props {
  inv: Inverter;
  catalog: Catalog;
  site: Site;
  /** open with the Modbus connection editor active (from the card's "Editar Modbus") */
  startOnModbus?: boolean;
  onClose: () => void;
}

export function InverterDetail({ inv, catalog, site, startOnModbus, onClose }: Props) {
  const [limit, setLimit] = useState(inv.limit_pct);
  const [pf, setPf] = useState(inv.pf_setpoint);
  const [editing, setEditing] = useState<Mppt[] | null>(null);
  const [registers, setRegisters] = useState(false);
  const t = inv.modbus.transport;
  const draftOf = (): TransportDraft => ({
    mode: t.mode,
    unit_id: t.unit_id,
    host: t.host,
    tcp_port: t.tcp_port,
    serial_port: t.serial_port ?? '',
    baudrate: t.baudrate,
    parity: t.parity,
  });
  const [modbusEdit, setModbusEdit] = useState<TransportDraft | null>(() => (startOnModbus ? draftOf() : null));
  const [saved, setSaved] = useState<string | null>(null);
  const modbusRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (startOnModbus) modbusRef.current?.scrollIntoView({ block: 'center' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const startModbusEdit = () => setModbusEdit(draftOf());
  const saveModbus = (draft: TransportDraft) =>
    void api
      .updateInverter(inv.id, { transport: toTransport(draft) })
      .then(() => {
        setModbusEdit(null);
        setError(null);
        setSaved(`Modbus actualizado: unit id ${draft.unit_id}${draft.mode === 'tcp' || !draft.serial_port ? ` · puerto ${draft.tcp_port ?? 'auto'}` : ''}`);
      })
      .catch((e: Error) => setError(e.message));
  const [error, setError] = useState<string | null>(null);

  const run = (p: Promise<unknown>) => p.then(() => setError(null)).catch((e: Error) => setError(e.message));
  const remove = () => {
    if (window.confirm(`¿Eliminar ${inv.name}? Se cierra su servidor Modbus.`)) void api.deleteInverter(inv.id).then(onClose);
  };
  const conn = inv.connection;
  const phases = Math.max(1, inv.v_ac.length);

  return (
    <Modal title={`${inv.name} — ${inv.spec.brand} ${inv.spec.model}`} onClose={onClose} wide>
      <div className="space-y-5">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={stateTone(inv.state)}>{inv.state_label}</Badge>
          {inv.faults.map((f) => (
            <Badge key={f.code} tone="alarm">
              {f.label}
            </Badge>
          ))}
          <ModbusBadge info={inv.modbus} />
          <span className="text-[11px] text-slate-500">
            lecturas {inv.modbus.reads} · escrituras {inv.modbus.writes} · errores {inv.modbus.errors}
          </span>
          <div className="ml-auto flex gap-2">
            <Button variant="subtle" onClick={() => setRegisters(true)}>
              Mapa Modbus en vivo
            </Button>
            <Button variant="danger" onClick={remove}>
              Eliminar
            </Button>
          </div>
        </div>

        <div className="grid gap-4 lg:grid-cols-[auto_1fr]">
          <div className="flex items-center justify-center gap-3 rounded-2xl border border-slate-800 bg-slate-950/50 p-4">
            <Gauge ratio={inv.ac_power_kw / inv.spec.rated_kw} value={fmt(inv.ac_power_kw, 1)} unit={`kW de ${inv.spec.rated_kw}`} label="P AC" size={140} tone={inv.state === 'fault' ? 'red' : 'amber'} />
            <div className="flex flex-col gap-2">
              <Gauge ratio={inv.efficiency_pct / 100} value={fmt(inv.efficiency_pct, 1)} unit="%" label="η" size={84} tone="slate" />
              <Gauge ratio={inv.temperature_c / 80} value={fmt(inv.temperature_c, 0)} unit="°C" label="Temp" size={84} tone={inv.temperature_c > 65 ? 'red' : 'sky'} />
            </div>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-950/50 p-4">
            <SectionTitle>Potencia (últimos ~5 min reales)</SectionTitle>
            <LineChart
              unit="kW · kvar"
              labels={trend(`${inv.id}:p`).map((_, i, a) => `${i - a.length + 1} s`)}
              series={[
                { key: 'ac', label: 'P AC', color: '#f59e0b', values: trend(`${inv.id}:p`) },
                { key: 'dc', label: 'P DC', color: '#cbd5e1', values: trend(`${inv.id}:dc`), dashed: true },
                { key: 'q', label: 'Q', color: '#38bdf8', values: trend(`${inv.id}:q`) },
              ]}
            />
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-950/50 p-4">
          <SectionTitle>Potencia por MPPT</SectionTitle>
          <div className="space-y-1.5">
            {inv.mppt.map((m, i) => (
              <Bar
                key={i}
                label={`#${i + 1}`}
                value={m.p_kw}
                max={Math.max(...inv.mppt.map((x) => x.p_kw), inv.spec.rated_kw / Math.max(1, inv.mppt.length))}
                unit="kW"
                digits={2}
              />
            ))}
          </div>
        </div>

        <div className="grid grid-cols-3 gap-4 md:grid-cols-6">
          <Stat label="P AC" value={fmt(inv.ac_power_kw, 2)} unit="kW" emphasis />
          <Stat label="P DC" value={fmt(inv.dc_power_kw, 2)} unit="kW" />
          <Stat label="Q" value={fmt(inv.reactive_kvar, 2)} unit="kvar" />
          <Stat label="FP" value={fmt(inv.power_factor, 3)} />
          <Stat label="Eficiencia" value={fmt(inv.efficiency_pct, 1)} unit="%" />
          <Stat label="Frecuencia" value={fmt(inv.frequency_hz, 2)} unit="Hz" />
          <Stat label="Temp. interna" value={fmt(inv.temperature_c, 1)} unit="°C" />
          <Stat label="Aislamiento" value={fmt(inv.insulation_mohm, 2)} unit="MΩ" />
          <Stat label="Energía hoy" value={fmt(inv.daily_kwh, 2)} unit="kWh" />
          <Stat label="Energía total" value={fmt(inv.total_kwh, 0)} unit="kWh" />
          <Stat label="DC/AC" value={fmt(inv.dc_ac_ratio, 2)} />
          <Stat label="Desfase nubes" value={fmt(inv.spatial_offset_s, 0)} unit="s" />
        </div>

        <div className="grid gap-5 md:grid-cols-2">
          <div>
            <SectionTitle>Salida AC</SectionTitle>
            <table className="w-full text-xs tabular-nums">
              <thead className="text-left text-[11px] text-slate-500">
                <tr>
                  <th className="font-normal" />
                  {PHASES.slice(0, phases).map((p) => (
                    <th key={p} className="text-right font-normal">
                      {p}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="text-slate-200">
                <tr className="border-t border-slate-800">
                  <td className="py-1 text-slate-400">Tensión (V)</td>
                  {inv.v_ac.map((v, i) => (
                    <td key={i} className="py-1 text-right">
                      {fmt(v, 1)}
                    </td>
                  ))}
                </tr>
                <tr className="border-t border-slate-800">
                  <td className="py-1 text-slate-400">Corriente (A)</td>
                  {inv.i_ac.map((v, i) => (
                    <td key={i} className="py-1 text-right">
                      {fmt(v, 2)}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
            {conn && (
              <p className="mt-2 text-[11px] text-slate-400">
                {conn.mode === 'transformer'
                  ? `Vía transformador ${fmt(conn.trafo_kva, 0)} kVA, relación ${fmt(conn.ratio, 2)} · terminal ${conn.terminal} ${fmt(conn.terminal_nominal_v, 0)} V`
                  : `Conexión directa · terminal ${conn.terminal} ${fmt(conn.terminal_nominal_v, 0)} V${conn.phase_index !== null ? ` en ${PHASES[conn.phase_index]}` : ''}`}
                {conn.problem && <span className="ml-1 text-yellow-300">· {conn.problem}</span>}
              </p>
            )}
          </div>

          <div>
            <SectionTitle>Mandos (igual que por Modbus)</SectionTitle>
            <div className="space-y-3 rounded-lg border border-slate-700/60 p-3 text-xs text-slate-300">
              <div className="flex items-center justify-between">
                <span>Encendido remoto</span>
                <Toggle checked={inv.on} label="Encendido" onChange={(on) => void run(api.command(inv.id, { on }))} />
              </div>
              <label className="block">
                Límite de potencia activa: <span className="font-semibold tabular-nums">{fmt(limit, 0)} %</span>{' '}
                <span className="text-slate-500">(actual {fmt(inv.limit_pct, 0)} %)</span>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={1}
                  value={limit}
                  onChange={(e) => setLimit(Number(e.target.value))}
                  onMouseUp={() => void run(api.command(inv.id, { limit_pct: limit }))}
                  onKeyUp={() => void run(api.command(inv.id, { limit_pct: limit }))}
                  className="mt-1 w-full accent-amber-500"
                />
              </label>
              <label className="block">
                Factor de potencia: <span className="font-semibold tabular-nums">{fmt(pf, 2)}</span>{' '}
                <span className="text-slate-500">(negativo = subexcitado)</span>
                <input
                  type="range"
                  min={-1}
                  max={1}
                  step={0.01}
                  value={pf}
                  onChange={(e) => setPf(Number(e.target.value))}
                  onMouseUp={() => void run(api.command(inv.id, { pf_setpoint: Math.abs(pf) < 0.8 ? Math.sign(pf || 1) * 0.8 : pf }))}
                  className="mt-1 w-full accent-amber-500"
                />
              </label>
            </div>
          </div>
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between">
            <SectionTitle>MPPT en vivo</SectionTitle>
            {!editing && (
              <Button variant="subtle" onClick={() => setEditing(inv.mppts)}>
                Editar strings / paneles
              </Button>
            )}
          </div>
          {editing ? (
            <div className="space-y-2">
              <MpptEditor
                spec={inv.spec}
                site={site}
                modules={catalog.modules}
                value={editing}
                onChange={setEditing}
                onSuggest={(mk) => void api.design(inv.spec.key, mk).then(setEditing)}
              />
              <div className="flex justify-end gap-2">
                <Button variant="subtle" onClick={() => setEditing(null)}>
                  Cancelar
                </Button>
                <Button variant="primary" onClick={() => void run(api.updateInverter(inv.id, { mppts: editing }).then(() => setEditing(null)))}>
                  Guardar y reiniciar inversor
                </Button>
              </div>
            </div>
          ) : (
            <div className="overflow-auto rounded-lg border border-slate-700/60">
              <table className="w-full text-xs tabular-nums">
                <thead className="text-left text-[11px] text-slate-500">
                  <tr>
                    {['MPPT', 'Config', 'POA W/m²', 'V', 'I', 'P kW', 'Voc'].map((h) => (
                      <th key={h} className="px-2 py-1.5 font-medium">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="text-slate-200">
                  {inv.mppt.map((m, i) => (
                    <tr key={i} className="border-t border-slate-800">
                      <td className="px-2 py-1 text-slate-400">{i + 1}</td>
                      <td className="px-2 py-1 text-slate-400">
                        {inv.mppts[i]?.strings ?? 0}×{inv.mppts[i]?.modules_per_string ?? 0}
                      </td>
                      <td className="px-2 py-1">{fmt(inv.poa[i] ?? 0, 0)}</td>
                      <td className="px-2 py-1">{fmt(m.v, 1)}</td>
                      <td className="px-2 py-1">{fmt(m.i, 2)}</td>
                      <td className="px-2 py-1">{fmt(m.p_kw, 2)}</td>
                      <td className="px-2 py-1 text-slate-400">{fmt(m.voc, 1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div ref={modbusRef}>
          <div className="mb-2 flex items-center justify-between">
            <SectionTitle>Conexión Modbus</SectionTitle>
            {!modbusEdit && (
              <Button variant="subtle" onClick={startModbusEdit}>
                Editar unit id / puerto
              </Button>
            )}
          </div>
          {modbusEdit ? (
            <div className="space-y-3 rounded-lg border border-slate-700/60 p-3">
              <TransportEditor offered={inv.spec.transports} value={modbusEdit} onChange={setModbusEdit} />
              <p className="text-[11px] text-slate-500">
                Al guardar se reinicia el servidor Modbus de este equipo (en un bus serie compartido, el de todo el bus;
                corte de ~50 ms). Energía acumulada y configuración FV se conservan.
              </p>
              <div className="flex justify-end gap-2">
                <Button variant="subtle" onClick={() => setModbusEdit(null)}>
                  Cancelar
                </Button>
                <Button variant="primary" onClick={() => saveModbus(modbusEdit)} disabled={!(modbusEdit.unit_id >= 1 && modbusEdit.unit_id <= 247)}>
                  Guardar conexión
                </Button>
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-300">
              <ModbusBadge info={inv.modbus} />
              <span>
                unit id <span className="font-semibold tabular-nums">{t.unit_id}</span>
                {t.mode === 'rtu' && ` · ${t.baudrate} 8${t.parity}${t.stopbits}`}
              </span>
              {saved && <span className="text-slate-400">✓ {saved}</span>}
            </div>
          )}
        </div>

        {inv.modbus.recent.length > 0 && (
          <div>
            <SectionTitle>Últimos accesos Modbus</SectionTitle>
            <pre className="max-h-32 overflow-auto rounded-lg bg-slate-950 p-2 font-mono text-[11px] text-slate-400">{inv.modbus.recent.join('\n')}</pre>
          </div>
        )}
        <ErrorNote message={error} />
      </div>
      {registers && <RegisterViewer deviceId={inv.id} title={inv.name} onClose={() => setRegisters(false)} />}
    </Modal>
  );
}
