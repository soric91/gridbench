import { useState } from 'react';
import { api } from '../../api/client';
import type { ThermalChannel, ThermalMonitor } from '../../api/types';
import { Badge, Button, NumberInput, Select } from '../../ui/kit';
import { ModbusBadge } from '../registers/ModbusBadge';
import { RegisterViewer } from '../registers/RegisterViewer';

const CH_NAMES = ['CH1 devanado U', 'CH2 devanado V', 'CH3 devanado W', 'CH4 núcleo'];

/** Tecsystem NT935 AD on the transformer: Pt100 temperatures, relays, manual forcing. */
export function ThermalMonitorView({ tid, name, m }: { tid: string; name: string; m: ThermalMonitor }) {
  const [regs, setRegs] = useState(false);
  const s = m.settings;
  return (
    <div className="mt-3 rounded-lg border border-slate-800 bg-slate-950/40 p-2">
      <div className="mb-2 flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] font-semibold text-slate-200">{m.model}</span>
        {m.fan1 && <Badge tone="active">FAN1</Badge>}
        {m.fan2 && <Badge tone="active">FAN2</Badge>}
        {m.alarm && <Badge tone="warning">ALARMA</Badge>}
        {m.trip && <Badge tone="alarm">DISPARO</Badge>}
        {m.fault && <Badge tone="alarm">FALLA</Badge>}
        <span className="text-[10px] text-slate-500">4–20 mA: {m.out_ma} mA</span>
        <div className="ml-auto flex items-center gap-1">
          <Select
            value={m.mode}
            onChange={(v) => void api.setMonitorMode(tid, v)}
            options={[
              { value: 'safe', label: 'Automático seguro' },
              { value: 'model', label: 'Modelo físico libre' },
            ]}
          />
          <Button variant="subtle" onClick={() => void api.setMonitorMode(tid, m.mode, true)} title="Quitar temperaturas forzadas y fallas de sonda">
            Todo automático
          </Button>
          <Button variant="subtle" onClick={() => setRegs(true)}>Mapa</Button>
        </div>
      </div>
      <p className="mb-2 text-[10px] text-slate-500">
        {m.mode === 'safe'
          ? `Seguro: el modelo térmico queda ≥ 10 °C por debajo de la alarma (${s.alarm_c} °C). Fuerza un canal para probar alarmas.`
          : 'Modelo libre: con sobrecarga puede llegar a alarma y disparo.'}{' '}
        Umbrales CH1–3: alarma {s.alarm_c} °C, disparo {s.trip_c} °C · FAN1 {s.fan1_on_c}/{s.fan1_off_c} °C
      </p>
      <div className="space-y-1.5">
        {m.channels.filter((c) => c.enabled).map((c) => (
          <ChannelRow key={c.ch} tid={tid} c={c} alarm={c.ch === 4 ? s.ch4_alarm_c : s.alarm_c} trip={c.ch === 4 ? s.ch4_trip_c : s.trip_c} />
        ))}
      </div>
      <div className="mt-2"><ModbusBadge info={m.modbus} /></div>
      {regs && <RegisterViewer deviceId={tid} title={`${name} — NT935`} onClose={() => setRegs(false)} />}
    </div>
  );
}

function ChannelRow({ tid, c, alarm, trip }: { tid: string; c: ThermalChannel; alarm: number; trip: number }) {
  const [draft, setDraft] = useState<number | null>(c.override_c ?? Math.round(c.temp_c));
  const forced = c.override_c !== null;
  const tone = c.fault ? 'bg-slate-600' : c.trip ? 'bg-red-500' : c.alarm ? 'bg-amber-400' : 'bg-emerald-500';
  const send = (override: number | null, fault = c.fault) =>
    void api.setMonitorChannel(tid, { channel: c.ch, fault, override_c: override });
  return (
    <div className="grid grid-cols-[7rem_minmax(0,1fr)] items-center gap-x-2 gap-y-1 text-[11px]">
      <span className="truncate text-slate-400">{CH_NAMES[c.ch - 1]}</span>
      <div className="min-w-0">
        <div className="flex items-baseline gap-2">
          <span className="font-mono text-sm text-slate-100">{c.fault ? c.fault.toUpperCase() : `${c.temp_c.toFixed(1)} °C`}</span>
          <span className="text-slate-500">máx {c.max_c.toFixed(0)} °C</span>
          {forced && <Badge tone="warning">forzado</Badge>}
        </div>
        <div className="relative mt-0.5 h-1.5 rounded bg-slate-800">
          <div className={`h-1.5 rounded ${tone}`} style={{ width: `${Math.max(0, Math.min(100, (c.temp_c / 240) * 100))}%` }} />
          <div className="absolute top-0 h-1.5 w-px bg-amber-300" style={{ left: `${(alarm / 240) * 100}%` }} title={`Alarma ${alarm} °C`} />
          <div className="absolute top-0 h-1.5 w-px bg-red-400" style={{ left: `${(trip / 240) * 100}%` }} title={`Disparo ${trip} °C`} />
        </div>
      </div>
      <div className="col-span-2 flex flex-wrap items-center justify-end gap-1">
        <div className="w-20">
          <NumberInput value={draft} min={-48} max={240} step={1} onChange={(v) => setDraft(Number.isNaN(v) ? null : v)} />
        </div>
        <Button variant="subtle" onClick={() => send(draft)} title="Forzar esta temperatura en el canal">Forzar</Button>
        <Button variant="subtle" disabled={!forced} onClick={() => send(null)} title="Volver al modelo automático">Auto</Button>
        <div className="w-44">
          <Select
            value={c.fault}
            onChange={(v) => send(c.override_c, v)}
            options={[
              { value: '', label: 'Sonda OK' },
              { value: 'foc', label: 'Sonda abierta (FOC)' },
              { value: 'fcc', label: 'Sonda en corto (FCC)' },
            ]}
          />
        </div>
      </div>
    </div>
  );
}
