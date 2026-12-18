import { useState, type ReactNode } from 'react';
import { api } from '../../api/client';
import { usePolling } from '../../api/hooks';
import type { Balance, PlantState } from '../../api/types';
import { fmt, fmtPower } from '../../ui/format';
import { LineChart } from '../../ui/LineChart';

type Scope = 'recent' | 'day';
const KEY_COLLAPSED = 'gridbench.balance.collapsed';
const KEY_SCOPE = 'gridbench.balance.scope';
const COLORS = { gen: '#f59e0b', load: '#94a3b8', grid: '#38bdf8', self: '#34d399', bess: '#a78bfa' };

const readPref = (k: string, fallback: string) => {
  try {
    return localStorage.getItem(k) ?? fallback;
  } catch {
    return fallback;
  }
};
const writePref = (k: string, v: string) => {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* private mode: preference not kept */
  }
};
const kwh = (v: number) => (Math.abs(v) >= 1000 ? `${fmt(v / 1000, 2)} MWh` : `${fmt(v, 1)} kWh`);

function Tile({ icon, label, color, value, sub, children }: {
  icon: string; label: string; color: string; value: ReactNode; sub?: ReactNode; children?: ReactNode;
}) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-700/60 bg-slate-950/40 px-3.5 py-2.5" style={{ borderTopColor: color, borderTopWidth: 2 }}>
      <div className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-slate-400">
        <span aria-hidden style={{ color }}>{icon}</span>
        <span className="truncate">{label}</span>
      </div>
      <div className="mt-0.5 truncate text-2xl font-semibold tabular-nums text-slate-50">{value}</div>
      {sub && <div className="text-[11px] leading-snug tabular-nums text-slate-400">{sub}</div>}
      {children}
    </div>
  );
}

function Tiles({ b, soc }: { b: Balance; soc: number | null }) {
  const flat = Math.abs(b.grid_kw) < 0.05;
  const exporting = b.grid_kw < -0.05;
  const d = b.day;
  const selfPct = b.self_pct_load ?? 0;
  return (
    <div className="grid grid-cols-2 gap-2.5 @xl:grid-cols-3 @4xl:grid-cols-5">
      <Tile icon="☀" label="Generación FV" color={COLORS.gen} value={fmtPower(b.gen_kw)} sub={`hoy ${kwh(d.gen_kwh)}`} />
      <Tile icon="⌂" label="Carga" color={COLORS.load} value={fmtPower(b.load_kw)} sub={`hoy ${kwh(d.load_kwh)}`} />
      <Tile
        icon="⇅"
        label="Red"
        color={COLORS.grid}
        value={<span className={exporting ? 'text-sky-300' : ''}>{flat ? '0 kW' : `${exporting ? '↑' : '↓'} ${fmtPower(Math.abs(b.grid_kw))}`}</span>}
        sub={<>{flat ? 'sin flujo' : exporting ? 'exporta' : 'importa'}<br />hoy ↓ {kwh(d.import_kwh)} · ↑ {kwh(d.export_kwh)}</>}
      />
      <Tile
        icon="◐"
        label="Autoconsumo"
        color={COLORS.self}
        value={b.self_pct_load === null ? '—' : `${fmt(selfPct, 0)} %`}
        sub={b.load_kw > 0
          ? `FV→carga ${fmtPower(b.self_kw)}${b.self_pct_gen !== null ? ` · usa ${fmt(b.self_pct_gen, 0)} % de la FV` : ''}`
          : 'sin carga en la planta'}
      >
        <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-slate-800" title="Parte de la carga cubierta por generación propia">
          <div className="h-full rounded-full transition-[width] duration-700" style={{ width: `${selfPct}%`, background: COLORS.self }} />
        </div>
      </Tile>
      <Tile
        icon="▮"
        label="BESS"
        color={COLORS.bess}
        value={Math.abs(b.bess_kw) < 0.05 ? (soc === null ? '—' : '0 kW') : `${b.bess_kw > 0 ? '↑' : '↓'} ${fmtPower(Math.abs(b.bess_kw))}`}
        sub={soc === null ? 'sin baterías' : `SOC ${fmt(soc, 0)} % · ${b.bess_kw > 0.05 ? 'descarga' : b.bess_kw < -0.05 ? 'carga' : 'en reposo'}`}
      />
    </div>
  );
}

/** Energy balance strip at the top of the plant: big figures, self-consumption and the trend. */
export function EnergyStrip({ state }: { state: PlantState }) {
  const [collapsed, setCollapsed] = useState(() => readPref(KEY_COLLAPSED, '0') === '1');
  const [scope, setScope] = useState<Scope>(() => (readPref(KEY_SCOPE, 'recent') === 'day' ? 'day' : 'recent'));
  const history = usePolling(() => api.history(scope), scope === 'day' ? 10000 : 2000, [scope]) ?? [];
  const b = state.balance;
  if (!b) return null;
  const soc = state.totals.bess_soc_pct;
  const toggle = () => {
    writePref(KEY_COLLAPSED, collapsed ? '0' : '1');
    setCollapsed(!collapsed);
  };
  const pick = (s: Scope) => {
    writePref(KEY_SCOPE, s);
    setScope(s);
  };

  return (
    <section aria-label="Balance energético" className="@container rounded-2xl border border-slate-700/60 bg-gradient-to-b from-slate-900 to-slate-950 shadow-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 pt-3">
        <h2 className="text-sm font-semibold text-slate-100">Balance energético</h2>
        <span className="text-[11px] text-slate-500">Frontera con la red · la generación propia cubre primero la carga más cercana</span>
        <button
          type="button"
          onClick={toggle}
          aria-expanded={!collapsed}
          className="ml-auto rounded-lg px-2 py-1 text-xs text-slate-400 hover:bg-slate-800 hover:text-slate-100"
        >
          {collapsed ? '▸ Expandir' : '▾ Contraer'}
        </button>
      </div>

      <div className="px-4 pb-3 pt-2.5">
        <Tiles b={b} soc={soc} />
      </div>

      {!collapsed && (
        <div className="border-t border-slate-800 px-4 pb-3 pt-2">
          <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] text-slate-500">
              {scope === 'recent' ? 'Últimos ~12 min reales, 1 muestra por segundo' : 'Día simulado, 1 muestra por minuto simulado'}
            </span>
            <div role="tablist" className="inline-flex rounded-lg border border-slate-700 p-0.5">
              {([['recent', 'Reciente'], ['day', 'Día simulado']] as const).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  role="tab"
                  aria-selected={scope === k}
                  onClick={() => pick(k)}
                  className={`rounded-md px-2.5 py-1 text-[11px] transition-colors ${scope === k ? 'bg-slate-700 text-slate-50' : 'text-slate-400 hover:text-slate-200'}`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <LineChart
            unit="kW"
            fluid
            height={150}
            labels={history.map((h) => h.t.slice(11, 16))}
            series={[
              { key: 'gen', label: 'Generación FV', color: COLORS.gen, values: history.map((h) => h.gen_kw) },
              { key: 'load', label: 'Carga', color: COLORS.load, values: history.map((h) => h.load_kw) },
              { key: 'net', label: 'Red (+ importa / − exporta)', color: COLORS.grid, values: history.map((h) => h.net_kw), dashed: true },
              ...(soc !== null ? [{ key: 'bess', label: 'BESS (+ descarga)', color: COLORS.bess, values: history.map((h) => h.bess_kw ?? 0) }] : []),
            ]}
          />
        </div>
      )}
    </section>
  );
}
