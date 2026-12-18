import type { ReactNode } from 'react';
import { fmt } from './format';

const clamp01 = (x: number) => Math.max(0, Math.min(1, Number.isFinite(x) ? x : 0));

/** 240° radial gauge. `ratio` 0..1 of full scale; colour shifts to amber/red near the limit. */
export function Gauge({
  ratio, value, unit, label, size = 112, tone = 'amber',
}: { ratio: number; value: string; unit?: string; label?: string; size?: number; tone?: 'amber' | 'sky' | 'slate' | 'red' }) {
  const r = 40;
  const c = 2 * Math.PI * r;
  const arc = c * (240 / 360);
  const filled = arc * clamp01(ratio);
  const stroke = { amber: '#f59e0b', sky: '#38bdf8', slate: '#cbd5e1', red: '#f87171' }[tone];
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg viewBox="0 0 100 100" className="h-full w-full -rotate-[210deg]" aria-hidden>
        <circle cx="50" cy="50" r={r} fill="none" stroke="#1e293b" strokeWidth="8" strokeLinecap="round" strokeDasharray={`${arc} ${c}`} />
        <circle
          cx="50" cy="50" r={r} fill="none" stroke={stroke} strokeWidth="8" strokeLinecap="round"
          strokeDasharray={`${filled} ${c}`} className="transition-[stroke-dasharray] duration-700 ease-out"
          style={{ filter: `drop-shadow(0 0 4px ${stroke}55)` }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center pt-1 tabular-nums">
        <span className="text-lg font-semibold leading-none text-slate-50">{value}</span>
        {unit && <span className="mt-0.5 text-[10px] text-slate-400">{unit}</span>}
        {label && <span className="mt-1 text-[10px] uppercase tracking-wider text-slate-500">{label}</span>}
      </div>
    </div>
  );
}

/** Tiny area sparkline for card tiles. */
export function Sparkline({ values, color = '#f59e0b', height = 36, zero = true }: { values: number[]; color?: string; height?: number; zero?: boolean }) {
  if (values.length < 2) return <div style={{ height }} className="flex items-center text-[10px] text-slate-600">acumulando…</div>;
  const w = 200;
  let min = Math.min(...values, zero ? 0 : Infinity);
  let max = Math.max(...values, zero ? 0 : -Infinity);
  if (max - min < 1e-9) { max += 1; min -= zero ? 0 : 1; }
  const x = (i: number) => (i / (values.length - 1)) * w;
  const y = (v: number) => 2 + (1 - (v - min) / (max - min)) * (height - 4);
  const line = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const id = `sg${color.replace('#', '')}`;
  return (
    <svg viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" className="w-full" style={{ height }} aria-hidden>
      <defs>
        <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.35" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <polygon points={`0,${height} ${line} ${w},${height}`} fill={`url(#${id})`} />
      <polyline points={line} fill="none" stroke={color} strokeWidth="1.6" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
    </svg>
  );
}

/** Horizontal bar with label + value, scaled to `max`. Negative values draw sky (export). */
export function Bar({ label, value, max, unit, digits = 1 }: { label: ReactNode; value: number; max: number; unit: string; digits?: number }) {
  const ratio = clamp01(Math.abs(value) / (max || 1));
  return (
    <div className="grid grid-cols-[2.5rem_1fr_5.5rem] items-center gap-2 text-[11px] tabular-nums">
      <span className="text-slate-500">{label}</span>
      <div className="h-2 overflow-hidden rounded-full bg-slate-800">
        <div
          className={`h-full rounded-full transition-[width] duration-700 ${value < 0 ? 'bg-sky-400' : 'bg-amber-500'}`}
          style={{ width: `${ratio * 100}%` }}
        />
      </div>
      <span className="text-right text-slate-200">
        {fmt(value, digits)} <span className="text-slate-500">{unit}</span>
      </span>
    </div>
  );
}

/** Status dot; `pulse` for live/active states. */
export function Dot({ tone, pulse }: { tone: 'ok' | 'warn' | 'alarm' | 'off'; pulse?: boolean }) {
  const c = { ok: 'bg-amber-400', warn: 'bg-yellow-300', alarm: 'bg-red-500', off: 'bg-slate-600' }[tone];
  return (
    <span className="relative inline-flex h-2.5 w-2.5">
      {pulse && <span className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-60 ${c}`} />}
      <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${c}`} />
    </span>
  );
}

/** 24 VDC digital signal as an LED + measured voltage. */
export function Signal24({ label, volts }: { label: string; volts: number }) {
  const on = volts > 12;
  return (
    <div className={`flex min-w-0 items-center gap-1.5 whitespace-nowrap rounded-lg border px-1.5 py-1 ${on ? 'border-amber-500/40 bg-amber-500/10' : 'border-slate-700 bg-slate-900'}`}>
      <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${on ? 'bg-amber-400 shadow-[0_0_8px_#f59e0b]' : 'bg-slate-700'}`} />
      <span className="truncate text-[11px] text-slate-400">{label}</span>
      <span className={`ml-auto font-mono text-[11px] tabular-nums ${on ? 'text-amber-200' : 'text-slate-500'}`}>{fmt(volts, 1)} V</span>
    </div>
  );
}
