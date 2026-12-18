import { trend } from '../../api/trends';
import { OutOfServiceBadge, ServiceButton } from '../../ui/ServiceButton';
import type { Meter } from '../../api/types';
import { Badge, Button } from '../../ui/kit';
import { fmt, PHASES } from '../../ui/format';
import { MeterIcon } from '../../ui/icons';
import { Bar, Dot, Sparkline } from '../../ui/viz';
import { ModbusBadge } from '../registers/ModbusBadge';

interface Props {
  meter: Meter;
  onOpen: () => void;
  onEdit: () => void;
  onRegisters: () => void;
}

/** Meter tile: net power with direction, per-phase bars, trend; click opens the full view. */
export function MeterCard({ meter, onOpen, onEdit, onRegisters }: Props) {
  const n = Math.max(1, meter.phases);
  const exporting = meter.p_total_kw < 0;
  const iMax = Math.max(1, ...meter.i.slice(0, n)) * 1.25;
  const live = meter.frequency_hz > 0;
  return (
    <div className="overflow-hidden rounded-2xl border border-slate-700/60 bg-gradient-to-b from-slate-900 to-slate-950">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-3.5 py-2.5">
        <button type="button" onClick={onOpen} className="flex min-w-0 items-center gap-2.5 text-left">
          <span className="rounded-xl border border-slate-700 p-1.5 text-sky-300/90">
            <MeterIcon className="h-7 w-7" />
          </span>
          <span className="min-w-0">
            <span className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
              <Dot tone={live ? 'ok' : 'off'} pulse={live} /> {meter.name}
            </span>
            <span className="block truncate text-[11px] text-slate-500">
              {meter.spec.brand} {meter.spec.model} · TC {meter.ct} · TP {meter.pt}
            </span>
          </span>
        </button>
        <div className="flex items-center gap-1.5">
          <ModbusBadge info={meter.modbus} />
          <OutOfServiceBadge inService={meter.in_service} />
          <ServiceButton id={meter.id} inService={meter.in_service !== false} />
          <Button variant="subtle" onClick={onOpen}>
            Detalle
          </Button>
          <Button variant="subtle" onClick={onRegisters}>
            Mapa Modbus
          </Button>
          <Button variant="subtle" onClick={onEdit}>
            Configurar
          </Button>
        </div>
      </div>

      <div className="grid gap-4 p-3.5 md:grid-cols-[13rem_1fr]">
        <div className="space-y-2">
          <div className="text-[10px] uppercase tracking-wider text-slate-500">Potencia en frontera</div>
          <div className="flex items-baseline gap-2 tabular-nums">
            <span className={`text-2xl font-semibold ${exporting ? 'text-sky-300' : 'text-slate-50'}`}>{fmt(Math.abs(meter.p_total_kw), 2)}</span>
            <span className="text-xs text-slate-400">kW</span>
            <Badge tone={exporting ? 'neutral' : 'muted'}>{exporting ? '↑ exporta' : '↓ importa'}</Badge>
          </div>
          <Sparkline values={trend(`${meter.id}:p`)} color="#38bdf8" height={40} />
          <div className="grid grid-cols-2 gap-2 text-[11px] tabular-nums">
            <div>
              <div className="text-slate-500">Importada</div>
              <div className="text-slate-200">{fmt(meter.import_kwh, 1)} kWh</div>
            </div>
            <div>
              <div className="text-slate-500">Exportada</div>
              <div className="text-slate-200">{fmt(meter.export_kwh, 1)} kWh</div>
            </div>
          </div>
        </div>

        <div className="space-y-3">
          <div className="space-y-1.5">
            {PHASES.slice(0, n).map((p, i) => (
              <Bar key={`v${p}`} label={p} value={meter.v_ln[i] ?? 0} max={(meter.v_ln[0] || 1) * 1.15} unit="V" />
            ))}
          </div>
          <div className="space-y-1.5">
            {PHASES.slice(0, n).map((p, i) => (
              <Bar key={`i${p}`} label={`I${i + 1}`} value={meter.i[i] ?? 0} max={iMax} unit="A" digits={2} />
            ))}
          </div>
          <div className="flex flex-wrap gap-x-5 gap-y-1 text-[11px] tabular-nums text-slate-400">
            <span>
              Q <span className="text-slate-200">{fmt(meter.q_total_kvar, 2)} kvar</span>
            </span>
            <span>
              S <span className="text-slate-200">{fmt(meter.s_total_kva, 2)} kVA</span>
            </span>
            <span>
              FP <span className="text-slate-200">{fmt(meter.pf_total, 3)}</span>
            </span>
            <span>
              f <span className="text-slate-200">{fmt(meter.frequency_hz, 3)} Hz</span>
            </span>
          </div>
        </div>
      </div>
      {meter.warnings.length > 0 && (
        <div className="flex flex-wrap gap-1.5 px-3.5 pb-3">
          {meter.warnings.map((w) => (
            <Badge key={w} tone="warning">
              ⚠ {w}
            </Badge>
          ))}
        </div>
      )}
    </div>
  );
}
