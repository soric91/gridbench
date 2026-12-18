import { trend } from '../../api/trends';
import type { Meter } from '../../api/types';
import { Badge, Button, Modal, SectionTitle, Stat } from '../../ui/kit';
import { fmt, PHASES } from '../../ui/format';
import { LineChart } from '../../ui/LineChart';
import { Gauge } from '../../ui/viz';
import { ModbusBadge } from '../registers/ModbusBadge';

const PHASE_COLORS = ['#f59e0b', '#38bdf8', '#cbd5e1'];

/** Full meter view: per-phase gauges, power and voltage trends, energy registers. */
export function MeterDetail({ meter, onClose, onRegisters }: { meter: Meter; onClose: () => void; onRegisters: () => void }) {
  const n = Math.max(1, meter.phases);
  const vNom = meter.v_ln[0] || 1;
  const iScale = Math.max(1, ...meter.i.slice(0, n)) * 1.3;
  const p = trend(`${meter.id}:p`);
  const labels = p.map((_, i) => `${i - p.length + 1} s`);
  return (
    <Modal title={`${meter.name} — ${meter.spec.brand} ${meter.spec.model}`} onClose={onClose} wide>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center gap-2">
          <ModbusBadge info={meter.modbus} />
          <span className="text-[11px] text-slate-500">
            TC {meter.ct} · TP {meter.pt} · lecturas {meter.modbus.reads} · errores {meter.modbus.errors}
          </span>
          {meter.warnings.map((w) => (
            <Badge key={w} tone="warning">
              ⚠ {w}
            </Badge>
          ))}
          <Button variant="subtle" className="ml-auto" onClick={onRegisters}>
            Mapa Modbus en vivo
          </Button>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-2xl border border-slate-800 bg-slate-950/50 p-4">
            <SectionTitle>Tensión fase-neutro</SectionTitle>
            <div className="flex flex-wrap justify-around gap-2">
              {PHASES.slice(0, n).map((ph, i) => (
                <Gauge key={ph} ratio={(meter.v_ln[i] ?? 0) / (vNom * 1.2)} value={fmt(meter.v_ln[i], 1)} unit="V" label={ph} tone="slate" />
              ))}
            </div>
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-950/50 p-4">
            <SectionTitle>Corriente</SectionTitle>
            <div className="flex flex-wrap justify-around gap-2">
              {PHASES.slice(0, n).map((ph, i) => (
                <Gauge key={ph} ratio={(meter.i[i] ?? 0) / iScale} value={fmt(meter.i[i], 1)} unit="A" label={ph} tone="sky" />
              ))}
            </div>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-4 md:grid-cols-6">
          <Stat label="P total" value={fmt(meter.p_total_kw, 2)} unit="kW" emphasis />
          <Stat label="Q total" value={fmt(meter.q_total_kvar, 2)} unit="kvar" />
          <Stat label="S total" value={fmt(meter.s_total_kva, 2)} unit="kVA" />
          <Stat label="FP" value={fmt(meter.pf_total, 3)} />
          <Stat label="Frecuencia" value={fmt(meter.frequency_hz, 3)} unit="Hz" />
          <Stat label="I neutro" value={fmt(meter.i_n, 2)} unit="A" />
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-950/50 p-4">
          <SectionTitle>Potencia en frontera (+ importa / − exporta)</SectionTitle>
          <LineChart
            unit="kW · kvar"
            labels={labels}
            series={[
              { key: 'p', label: 'P', color: '#38bdf8', values: p },
              { key: 'q', label: 'Q', color: '#94a3b8', values: trend(`${meter.id}:q`), dashed: true },
            ]}
          />
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-2xl border border-slate-800 bg-slate-950/50 p-4">
            <SectionTitle>Tensión por fase</SectionTitle>
            <LineChart
              unit="V"
              labels={labels}
              series={PHASES.slice(0, n).map((ph, i) => ({ key: ph, label: ph, color: PHASE_COLORS[i], values: trend(`${meter.id}:v${i}`) }))}
            />
          </div>
          <div className="rounded-2xl border border-slate-800 bg-slate-950/50 p-4">
            <SectionTitle>Registros de energía</SectionTitle>
            <div className="grid grid-cols-2 gap-4">
              <Stat label="Activa importada" value={fmt(meter.import_kwh, 2)} unit="kWh" emphasis />
              <Stat label="Activa exportada" value={fmt(meter.export_kwh, 2)} unit="kWh" emphasis />
              <Stat label="Reactiva importada" value={fmt(meter.import_kvarh, 2)} unit="kvarh" />
              <Stat label="Reactiva exportada" value={fmt(meter.export_kvarh, 2)} unit="kvarh" />
            </div>
            <table className="mt-4 w-full text-xs tabular-nums">
              <thead className="text-[11px] text-slate-500">
                <tr>
                  <th className="text-left font-normal" />
                  {PHASES.slice(0, n).map((ph) => (
                    <th key={ph} className="text-right font-normal">
                      {ph}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="text-slate-200">
                {[
                  ['P (kW)', meter.p_kw, 2],
                  ['Q (kvar)', meter.q_kvar, 2],
                  ['FP', meter.pf, 3],
                  ...(n > 1 ? [['V F-F (V)', meter.v_ll, 1] as const] : []),
                ].map(([label, values, d]) => (
                  <tr key={label as string} className="border-t border-slate-800">
                    <td className="py-1 text-slate-400">{label as string}</td>
                    {(values as number[]).slice(0, n).map((v, i) => (
                      <td key={i} className="py-1 text-right">
                        {fmt(v, d as number)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {meter.modbus.recent.length > 0 && (
          <div>
            <SectionTitle>Últimos accesos Modbus</SectionTitle>
            <pre className="max-h-32 overflow-auto rounded-lg bg-slate-950 p-2 font-mono text-[11px] text-slate-400">{meter.modbus.recent.join('\n')}</pre>
          </div>
        )}
      </div>
    </Modal>
  );
}
