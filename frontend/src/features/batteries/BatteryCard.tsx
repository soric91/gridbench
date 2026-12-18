import { useEffect, useState } from 'react';
import { OutOfServiceBadge, outCls, ServiceButton } from '../../ui/ServiceButton';
import { api } from '../../api/client';
import { trend } from '../../api/trends';
import type { BessFaultKey, Battery } from '../../api/types';
import { Badge, Button, ErrorNote, NumberInput, Select } from '../../ui/kit';
import { fmt, fmtPower } from '../../ui/format';
import { BatteryIcon } from '../../ui/icons';
import { Dot, Sparkline } from '../../ui/viz';
import { ModbusBadge } from '../registers/ModbusBadge';

const STATE_TONE = {
  off: 'muted', standby: 'neutral', charging: 'active', discharging: 'active', fault: 'alarm', maintenance: 'warning',
} as const;

const INJECTABLE: { value: BessFaultKey; label: string }[] = [
  { value: 'pcs_fault', label: 'Falla del PCS' },
  { value: 'over_temp', label: 'Sobretemperatura' },
  { value: 'low_insulation', label: 'Baja aislación DC' },
  { value: 'soc_high', label: 'BMS: SOC máximo' },
  { value: 'soc_low', label: 'BMS: SOC mínimo' },
];

interface Props {
  battery: Battery;
  onRegisters: () => void;
}

/** BESS tile. Sign: P > 0 discharges (feeds the busbar), P < 0 charges (load for the meter). */
export function BatteryCard({ battery: b, onRegisters }: Props) {
  const [error, setError] = useState<string | null>(null);
  const [sp, setSp] = useState<number>(Math.abs(b.setpoint_kw));
  const [dir, setDir] = useState<'charge' | 'discharge'>(b.setpoint_kw < 0 ? 'charge' : 'discharge');
  const [fault, setFault] = useState<BessFaultKey>('pcs_fault');
  useEffect(() => {
    setSp(Math.abs(b.setpoint_kw));
    setDir(b.setpoint_kw < 0 ? 'charge' : 'discharge');
  }, [b.setpoint_kw]);

  const send = (body: Parameters<typeof api.commandBattery>[1]) =>
    void api.commandBattery(b.id, body).then(() => setError(null)).catch((e: Error) => setError(e.message));
  const apply = () => send({ setpoint_kw: dir === 'charge' ? -sp : sp });
  const fail = b.state === 'fault';
  const charging = b.direction === 'charging';
  const socColor = b.soc_pct < 15 ? 'bg-red-400' : b.soc_pct < 30 ? 'bg-yellow-300' : 'bg-amber-500';
  const arrow = charging ? '↓ Cargando' : b.direction === 'discharging' ? '↑ Descargando' : '— Sin flujo';
  const remove = () => {
    if (window.confirm(`¿Eliminar la batería ${b.name}?`)) void api.deleteBattery(b.id).catch((e: Error) => setError(e.message));
  };

  return (
    <div className={`flex h-full flex-col gap-3 rounded-2xl border bg-gradient-to-b from-slate-900 to-slate-950 p-3.5 ${outCls(b.in_service)} ${fail ? 'border-red-500/60' : 'border-slate-700/60'}`}>
      <div className="flex items-start gap-2.5">
        <span className={`rounded-xl border p-1.5 ${fail ? 'border-red-500/40 text-red-300' : charging ? 'border-sky-500/40 text-sky-300' : 'border-slate-700 text-amber-300/90'}`}>
          <BatteryIcon className="h-7 w-7" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <Dot tone={fail ? 'alarm' : b.state === 'standby' || b.state === 'off' ? 'off' : 'ok'} pulse={b.direction !== 'idle'} />
            <span className="truncate text-sm font-semibold text-slate-100">{b.name}</span>
          </div>
          <div className="truncate text-[11px] text-slate-500">
            {b.spec.brand} {b.spec.model} · {fmt(b.energy_kwh, 0)} kWh / {fmt(b.power_kw, 0)} kW
          </div>
        </div>
        <OutOfServiceBadge inService={b.in_service} />
        <ServiceButton id={b.id} inService={b.in_service !== false} />
        <Button variant="subtle" onClick={remove} title="Eliminar batería">✕</Button>
      </div>

      <div>
        <div className="mb-1 flex items-end justify-between tabular-nums">
          <span className="text-2xl font-semibold text-slate-50">{fmt(b.soc_pct, 1)}<span className="ml-0.5 text-sm text-slate-400">% SOC</span></span>
          <span className="text-[11px] text-slate-500">SOH {fmt(b.soh_pct, 1)} % · {fmt(b.usable_kwh, 0)} kWh útiles</span>
        </div>
        <div
          className="relative h-3 overflow-hidden rounded-full bg-slate-800"
          role="progressbar"
          aria-valuenow={b.soc_pct}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label="Estado de carga"
        >
          <div className={`h-full rounded-full transition-[width] duration-700 ${socColor}`} style={{ width: `${b.soc_pct}%` }} />
          {[b.config.soc_min_pct, b.config.soc_max_pct].map((m) => (
            <span key={m} className="absolute top-0 h-full w-px bg-slate-300/60" style={{ left: `${m}%` }} title={`Límite BMS ${m} %`} />
          ))}
        </div>
      </div>

      <div className="flex items-center gap-3">
        <div className={`min-w-0 flex-1 rounded-xl border px-3 py-2 ${charging ? 'border-sky-500/40 bg-sky-500/5' : 'border-slate-700 bg-slate-950/50'}`}>
          <div className={`text-[11px] font-medium ${charging ? 'text-sky-300' : 'text-amber-300'}`}>{arrow}</div>
          <div className="text-lg font-semibold tabular-nums text-slate-50">{fmtPower(Math.abs(b.p_kw))}</div>
          <div className="text-[10px] text-slate-500">P {b.p_kw >= 0 ? '+' : '−'} (+ descarga / − carga)</div>
        </div>
        <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] tabular-nums">
          <Mini label="Vdc" value={`${fmt(b.v_dc, 0)} V`} />
          <Mini label="Idc" value={`${fmt(b.i_dc, 0)} A`} />
          <Mini label="T máx" value={`${fmt(b.t_max_c, 1)} °C`} />
          <Mini label="T mín" value={`${fmt(b.t_min_c, 1)} °C`} />
        </div>
      </div>

      <Sparkline values={trend(`${b.id}:p`)} color="#38bdf8" />

      <div className="flex flex-wrap items-center gap-1">
        <Badge tone={STATE_TONE[b.state]}>{b.state_label}</Badge>
        <Badge tone={b.mode === 'auto' ? 'active' : 'neutral'}>{b.mode === 'auto' ? 'Auto (autoconsumo)' : 'Manual'}</Badge>
        {b.reconnect_remaining_s > 0 && <Badge tone="neutral">reconexión {fmt(b.reconnect_remaining_s, 0)} s</Badge>}
        {b.alarms.map((a) => (
          <Badge key={a.code} tone={b.faults.includes(a.code) ? 'alarm' : 'warning'}>{a.label}</Badge>
        ))}
        {b.note && <Badge tone="warning" title={b.note}>acople</Badge>}
      </div>

      <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/40 p-2.5">
        <div className="flex flex-wrap gap-1.5">
          <Button variant={b.on ? 'ghost' : 'primary'} onClick={() => send({ on: !b.on })}>{b.on ? 'Parar' : 'Arrancar'}</Button>
          <Button variant={b.mode === 'auto' ? 'primary' : 'ghost'} onClick={() => send({ mode: b.mode === 'auto' ? 'manual' : 'auto' })}>
            {b.mode === 'auto' ? 'Auto: activo' : 'Modo auto'}
          </Button>
          <Button variant={b.maintenance ? 'primary' : 'subtle'} onClick={() => send({ maintenance: !b.maintenance })}>Mantenimiento</Button>
        </div>
        <div className="grid grid-cols-[1fr_5.5rem_auto] items-end gap-2">
          <Select value={dir} onChange={setDir} options={[{ value: 'charge', label: 'Cargar (−)' }, { value: 'discharge', label: 'Descargar (+)' }]} />
          <NumberInput value={sp} min={0} max={b.power_kw} step={10} onChange={setSp} />
          <Button variant="primary" onClick={apply} disabled={Number.isNaN(sp)} title="Consigna manual en kW (límite ±potencia nominal)">Aplicar kW</Button>
        </div>
        <div className="flex flex-wrap gap-1.5 text-[11px] text-slate-500">
          <span>Consigna {fmt(b.setpoint_kw, 0)} kW · objetivo {fmt(b.target_kw, 0)} kW</span>
          <span>· máx carga {fmt(b.max_charge_kw, 0)} / descarga {fmt(b.max_discharge_kw, 0)} kW</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <div className="w-44"><Select value={fault} onChange={setFault} options={INJECTABLE} /></div>
          <Button variant="danger" onClick={() => send({ inject_fault: fault })}>Inyectar falla</Button>
          <Button onClick={() => send({ clear_all_faults: true })} disabled={b.injected.length === 0}>Despejar</Button>
        </div>
      </div>
      <ErrorNote message={error} />

      <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] tabular-nums">
        <Mini label="Cargado total" value={`${fmt(b.charged_kwh, 0)} kWh`} />
        <Mini label="Descargado total" value={`${fmt(b.discharged_kwh, 0)} kWh`} />
        <Mini label="Cargado hoy" value={`${fmt(b.daily_charged_kwh, 1)} kWh`} />
        <Mini label="Descargado hoy" value={`${fmt(b.daily_discharged_kwh, 1)} kWh`} />
      </div>

      <div className="mt-auto flex flex-wrap items-center gap-1.5 border-t border-slate-800 pt-2">
        <ModbusBadge info={b.modbus} />
        <span className="text-[11px] text-slate-500">id {b.modbus.transport.unit_id} · {b.cycles} ciclos</span>
        <Button variant="subtle" className="ml-auto" onClick={onRegisters}>Mapa</Button>
      </div>
    </div>
  );
}

const Mini = ({ label, value }: { label: string; value: string }) => (
  <div>
    <div className="text-[10px] uppercase tracking-wider text-slate-500">{label}</div>
    <div className="text-slate-200">{value}</div>
  </div>
);
