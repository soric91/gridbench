import { useState } from 'react';
import { api } from '../../api/client';
import type { Catalog, PlantState } from '../../api/types';
import { Badge, Button, Select } from '../../ui/kit';
import { fmt, fmtPower } from '../../ui/format';
import { SiteEditor } from './SiteEditor';
import { TrafficPanel } from '../traffic/TrafficPanel';
import { CommPanel } from '../comm/CommPanel';
import { SaveLoadPanel } from './SaveLoadPanel';

const SPEEDS = [1, 10, 60, 120, 240, 300];
const QUICK_TIMES: [string, string][] = [
  ['05:45', 'Amanecer'],
  ['09:00', 'Mañana'],
  ['12:00', 'Mediodía'],
  ['16:30', 'Tarde'],
  ['18:15', 'Ocaso'],
];

export function TopBar({ state, catalog, connected }: { state: PlantState | null; catalog: Catalog | null; connected: boolean }) {
  const [siteOpen, setSiteOpen] = useState(false);
  const [trafficOpen, setTrafficOpen] = useState(false);
  const [commOpen, setCommOpen] = useState(false);
  const [fileOpen, setFileOpen] = useState(false);
  const clock = state?.clock;
  const time = clock ? new Date(clock.time) : null;

  const setTime = (hhmm: string) => {
    if (!clock) return;
    void api.setClock({ time: `${clock.time.slice(0, 10)}T${hhmm}:00` });
  };

  const siteKnown = !!catalog && !!state && catalog.sites.some((s) => s.key === state.site.key);

  return (
    <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-950/90 backdrop-blur">
      <div className="mx-auto flex max-w-[4000px] flex-wrap items-center gap-x-6 gap-y-3 px-4 py-3 sm:px-5 min-[2400px]:px-8">
        <div className="flex items-center gap-2.5">
          <svg viewBox="0 0 64 64" className="h-8 w-8 shrink-0" aria-hidden>
            <rect width="64" height="64" rx="14" fill="#f59e0b" />
            <g fill="none" stroke="#0f172a" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 15h40M17 15v9M47 15v9M17 32v18M47 32v18" />
              <rect x="13" y="24" width="8" height="8" rx="1.5" />
              <rect x="43" y="24" width="8" height="8" rx="1.5" />
            </g>
            <path d="M35 20 24 38h8l-3 14 12-19h-8l3-13z" fill="#0f172a" />
          </svg>
          <div>
            <div className="text-sm font-semibold tracking-tight text-slate-50">GridBench</div>
            <div className="text-[11px] text-slate-500">Simulador de planta eléctrica · Modbus TCP/RTU</div>
          </div>
          <Badge tone={connected ? 'neutral' : 'alarm'}>{connected ? 'En línea' : 'Sin conexión al backend'}</Badge>
        </div>

        <div className="flex items-center gap-3">
          <div className="tabular-nums">
            <div className="text-2xl font-semibold leading-none text-slate-50">
              {time ? time.toLocaleTimeString('es-CO', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '--:--:--'}
            </div>
            <div className="text-[11px] text-slate-500">
              {time ? time.toLocaleDateString('es-CO', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric' }) : ''}
            </div>
          </div>
          <Button
            variant={clock?.paused ? 'primary' : 'ghost'}
            onClick={() => clock && void api.setClock({ paused: !clock.paused })}
            title="Pausar / reanudar el tiempo simulado"
          >
            {clock?.paused ? '▶ Reanudar' : '❚❚ Pausa'}
          </Button>
          <div className="flex overflow-hidden rounded-lg border border-slate-700" role="group" aria-label="Velocidad del tiempo">
            {SPEEDS.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => void api.setClock({ speed: s })}
                className={`px-2 py-1 text-xs tabular-nums ${clock?.speed === s ? 'bg-amber-500 font-semibold text-slate-950' : 'text-slate-300 hover:bg-slate-800'}`}
              >
                {s}×
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {QUICK_TIMES.map(([t, label]) => (
            <Button key={t} variant="subtle" onClick={() => setTime(t)} title={`Ir a ${t}`}>
              {label}
            </Button>
          ))}
          <input
            type="datetime-local"
            aria-label="Fecha y hora simulada"
            className="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200"
            onChange={(e) => e.target.value && void api.setClock({ time: `${e.target.value}:00` })}
          />
        </div>

        <div className="ml-auto flex items-center gap-4">
          {state && (
            <div className="flex gap-5 text-right tabular-nums">
              <div>
                <div className="text-[11px] uppercase tracking-wide text-slate-500">Generación</div>
                <div className="text-lg font-semibold text-amber-300">{fmtPower(state.totals.gen_kw)}</div>
              </div>
              <div>
                <div className="text-[11px] uppercase tracking-wide text-slate-500">Carga</div>
                <div className="text-lg font-semibold text-slate-100">{fmtPower(state.totals.load_kw)}</div>
              </div>
              <div>
                <div className="text-[11px] uppercase tracking-wide text-slate-500">Energía hoy</div>
                <div className="text-lg font-semibold text-slate-100">{fmt(state.totals.daily_kwh, 1)} kWh</div>
              </div>
            </div>
          )}
          {catalog && state && (
            <div className="flex items-center gap-1">
              <div className="w-44">
              <Select
                value={siteKnown ? state.site.key : '__custom'}
                onChange={(key) => {
                  const site = catalog.sites.find((s) => s.key === key);
                  if (site) void api.setSite(site);
                }}
                options={[
                  ...catalog.sites.map((s) => ({ value: s.key, label: s.name })),
                  ...(siteKnown ? [] : [{ value: '__custom', label: state.site.name }]),
                ]}
              />
              </div>
              <Button variant="subtle" onClick={() => setFileOpen(true)} title="Guardar, cargar o compartir la planta en un archivo cifrado (.gbsim)">
                💾 Guardar / Cargar
              </Button>
              <Button variant="subtle" onClick={() => setCommOpen(true)} title="Buses serie RS-485 e interfaces de red">
                🔌 Comunicaciones
              </Button>
              <Button variant="subtle" onClick={() => setTrafficOpen(true)} title="Peticiones Modbus por equipo">
                ⇄ Tráfico Modbus
              </Button>
              <Button variant="subtle" onClick={() => setSiteOpen(true)} title="Editar ubicación y rangos del sitio">
                ⚙ Sitio
              </Button>
            </div>
          )}
        </div>
      </div>
      {siteOpen && state && <SiteEditor site={state.site} onClose={() => setSiteOpen(false)} />}
      {trafficOpen && <TrafficPanel onClose={() => setTrafficOpen(false)} />}
      {commOpen && <CommPanel onClose={() => setCommOpen(false)} />}
      {fileOpen && <SaveLoadPanel state={state} onClose={() => setFileOpen(false)} />}
    </header>
  );
}
