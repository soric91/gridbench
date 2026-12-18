import { useState } from 'react';
import { OutOfServiceBadge, ServiceButton } from '../../ui/ServiceButton';
import { trend } from '../../api/trends';
import type { Catalog, Station } from '../../api/types';
import { Badge, Button, Card, Modal } from '../../ui/kit';
import { fmt } from '../../ui/format';
import { Dot, Gauge, Sparkline } from '../../ui/viz';
import { ModbusBadge } from '../registers/ModbusBadge';
import { RegisterViewer } from '../registers/RegisterViewer';
import { StationForm } from './StationForm';

const G_MAX = 1400;

/** Site weather station: irradiance + ambient temperature sensors, each its own Modbus slave. */
export function StationsPanel({ stations, catalog }: { stations: Station[]; catalog: Catalog }) {
  const [form, setForm] = useState<Station | 'new' | null>(null);
  const [regs, setRegs] = useState<Station | null>(null);

  return (
    <Card className="p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">Estación meteorológica</h2>
          <p className="text-[11px] text-slate-500">Irradiancia en el plano del arreglo y temperatura ambiente, leídas por Modbus como en campo.</p>
        </div>
        <Button onClick={() => setForm('new')}>+ Sensor</Button>
      </div>

      {stations.length === 0 ? (
        <button
          type="button"
          onClick={() => setForm('new')}
          className="w-full rounded-xl border border-dashed border-slate-700 p-5 text-xs text-slate-500 hover:border-amber-500/50 hover:text-amber-300"
        >
          ＋ Agregar piranómetro / celda de referencia / sonda de temperatura (Kipp &amp; Zonen, SEVEN Sensor, Huawei EMI, Renke)
        </button>
      ) : (
        <div className="grid gap-3 grid-cols-[repeat(auto-fit,minmax(min(100%,20rem),1fr))]">
          {stations.map((s) => (
            <StationTile key={s.id} s={s} onEdit={() => setForm(s)} onRegisters={() => setRegs(s)} />
          ))}
        </div>
      )}

      {form && (
        <Modal title={form === 'new' ? 'Agregar sensor meteorológico' : `Configurar ${form.name}`} onClose={() => setForm(null)} wide>
          <StationForm catalog={catalog} existing={form === 'new' ? undefined : form} onDone={() => setForm(null)} />
        </Modal>
      )}
      {regs && <RegisterViewer deviceId={regs.id} title={regs.name} onClose={() => setRegs(null)} />}
    </Card>
  );
}

function StationTile({ s, onEdit, onRegisters }: { s: Station; onEdit: () => void; onRegisters: () => void }) {
  const g = s.irradiance_wm2;
  const extras: [string, string][] = [];
  if (s.ghi_wm2 !== null) extras.push(['Irradiancia horiz.', `${fmt(s.ghi_wm2, 0)} W/m²`]);
  if (s.module_c !== null) extras.push(['T módulo', `${fmt(s.module_c, 1)} °C`]);
  if (s.body_c !== null) extras.push(['T sensor', `${fmt(s.body_c, 1)} °C`]);
  if (s.rh_pct !== null) extras.push(['Humedad', `${fmt(s.rh_pct, 0)} %`]);
  if (s.wind_ms !== null) extras.push(['Viento', `${fmt(s.wind_ms, 1)} m/s · ${fmt(s.wind_dir_deg, 0)}°`]);
  if (s.daily_kwh_m2 !== null) extras.push(['Irradiación hoy', `${fmt(s.daily_kwh_m2, 2)} kWh/m²`]);
  const ok = s.modbus.status === 'listening';
  return (
    <div className="flex flex-col gap-3 rounded-2xl border border-slate-700/60 bg-gradient-to-b from-slate-900 to-slate-950 p-3.5">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
            <Dot tone={ok ? 'ok' : 'alarm'} pulse={ok && (g ?? 0) > 5} />
            <span className="truncate">{s.name}</span>
          </div>
          <div className="truncate text-[11px] text-slate-500">
            {s.spec.brand} {s.spec.model} · {s.spec.kind}
          </div>
        </div>
        {g !== null && <Badge tone="muted">{s.tilt_deg === 0 ? 'GHI' : `POA ${fmt(s.tilt_deg, 0)}°/${fmt(s.azimuth_deg, 0)}°`}</Badge>}
      </div>

      <div className="flex items-center gap-3">
        {g !== null && <Gauge ratio={g / G_MAX} value={fmt(g, 0)} unit="W/m²" size={92} tone="amber" />}
        {s.ambient_c !== null && (
          <div className="rounded-xl border border-slate-800 px-3 py-2 text-center">
            <div className="text-[10px] uppercase tracking-wider text-slate-500">T ambiente</div>
            <div className="text-2xl font-semibold tabular-nums text-sky-200">{fmt(s.ambient_c, 1)}</div>
            <div className="text-[11px] text-slate-500">°C</div>
          </div>
        )}
        <div className="grid flex-1 gap-1 text-[11px] tabular-nums">
          {extras.map(([k, v]) => (
            <div key={k} className="flex justify-between gap-2">
              <span className="text-slate-500">{k}</span>
              <span className="text-slate-200">{v}</span>
            </div>
          ))}
        </div>
      </div>

      {g !== null && <Sparkline values={trend(`${s.id}:g`)} />}
      {g === null && s.ambient_c !== null && <Sparkline values={trend(`${s.id}:ta`)} color="#38bdf8" zero={false} />}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-2">
        <ModbusBadge info={s.modbus} />
        <div className="flex flex-wrap items-center gap-1.5">
          <OutOfServiceBadge inService={s.in_service} />
          <ServiceButton id={s.id} inService={s.in_service !== false} />
          <Button variant="subtle" onClick={onRegisters}>
            Mapa Modbus
          </Button>
          <Button variant="subtle" onClick={onEdit}>
            Configurar
          </Button>
        </div>
      </div>
    </div>
  );
}
