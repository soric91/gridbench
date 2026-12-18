import { trend } from '../../api/trends';
import { OutOfServiceBadge, outCls, ServiceButton } from '../../ui/ServiceButton';
import type { Inverter } from '../../api/types';
import { Badge } from '../../ui/kit';
import { fmt } from '../../ui/format';
import { InverterIcon } from '../../ui/icons';
import { Dot, Gauge, Sparkline } from '../../ui/viz';
import { ModbusBadge } from '../registers/ModbusBadge';

export const stateTone = (state: string): 'alarm' | 'warning' | 'active' | 'muted' | 'neutral' => {
  if (state === 'fault') return 'alarm';
  if (state === 'derating_temp' || state === 'limited') return 'warning';
  if (state === 'running') return 'active';
  if (state === 'standby_no_irradiance' || state === 'shutdown_cmd') return 'muted';
  return 'neutral';
};

const dotTone = (state: string) =>
  state === 'fault' ? 'alarm' : state === 'running' ? 'ok' : state === 'limited' || state === 'derating_temp' ? 'warn' : 'off';

/** Inverter tile: power gauge, live sparkline, key figures, faults, Modbus endpoint. */
export function InverterCard({ inv, onOpen, onModbus }: { inv: Inverter; onOpen: () => void; onModbus: () => void }) {
  const ratio = inv.ac_power_kw / inv.spec.rated_kw;
  const fault = inv.state === 'fault';
  return (
    <button
      type="button"
      onClick={onOpen}
      className={`group relative flex w-full flex-col gap-3 overflow-hidden rounded-2xl border bg-gradient-to-b from-slate-900 to-slate-950 p-3.5 text-left shadow-sm transition-all hover:-translate-y-0.5 hover:shadow-lg hover:shadow-black/30 ${
        fault ? 'border-red-500/60' : 'border-slate-700/60 hover:border-amber-500/50'
      } ${outCls(inv.in_service)}`}
    >
      <div className="flex items-start gap-2.5">
        <span className={`rounded-xl border p-1.5 ${fault ? 'border-red-500/40 text-red-300' : 'border-slate-700 text-amber-300/90'}`}>
          <InverterIcon className="h-7 w-7" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <Dot tone={dotTone(inv.state)} pulse={inv.state === 'running'} />
            <span className="truncate text-sm font-semibold text-slate-100">{inv.name}</span>
          </div>
          <div className="truncate text-[11px] text-slate-500">
            {inv.spec.brand} {inv.spec.model} · {inv.spec.rated_kw} kW
          </div>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <Gauge
          ratio={ratio}
          value={fmt(inv.ac_power_kw, inv.ac_power_kw < 10 ? 2 : 1)}
          unit="kW"
          size={92}
          tone={fault ? 'red' : 'amber'}
        />
        <div className="grid flex-1 grid-cols-2 gap-x-3 gap-y-1.5 text-[11px] tabular-nums">
          <Mini label="Hoy" value={`${fmt(inv.daily_kwh, 1)} kWh`} />
          <Mini label="Eficiencia" value={`${fmt(inv.efficiency_pct, 1)} %`} />
          <Mini label="Temp." value={`${fmt(inv.temperature_c, 0)} °C`} />
          <Mini label="Límite" value={`${fmt(inv.limit_pct, 0)} %`} />
        </div>
      </div>

      <Sparkline values={trend(`${inv.id}:p`)} />

      <div className="flex flex-wrap items-center gap-1">
        <Badge tone={stateTone(inv.state)}>{inv.state_label}</Badge>
        {inv.faults.map((f) => (
          <Badge key={f.code} tone="alarm">
            {f.label}
          </Badge>
        ))}
        {inv.state === 'grid_check' && <Badge tone="neutral">reconexión {fmt(inv.grid_check_remaining_s, 0)} s</Badge>}
        {inv.connection?.problem && <Badge tone="warning">{inv.connection.problem}</Badge>}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-2 [&>*]:min-w-0">
        <ModbusBadge info={inv.modbus} />
        <OutOfServiceBadge inService={inv.in_service} />
        <ServiceButton id={inv.id} inService={inv.in_service !== false} />
        <span
          role="button"
          tabIndex={0}
          title="Editar unit id, puerto y protocolo"
          onClick={(e) => {
            e.stopPropagation();
            onModbus();
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              e.stopPropagation();
              onModbus();
            }
          }}
          className="shrink-0 whitespace-nowrap rounded-md border border-slate-700 px-1.5 py-0.5 text-[11px] text-slate-400 hover:border-amber-500/60 hover:text-amber-300"
        >
          Editar Modbus
        </span>
      </div>
    </button>
  );
}

const Mini = ({ label, value }: { label: string; value: string }) => (
  <div>
    <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
    <div className="text-slate-200">{value}</div>
  </div>
);
