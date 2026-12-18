import { useEffect, useRef, useState } from 'react';
import { fmt } from './format';

export interface Series {
  key: string;
  label: string;
  color: string;
  values: number[];
  dashed?: boolean;
}

const PAD = { l: 44, r: 8, t: 10, b: 22 };

/** Minimal dependency-free SVG line chart (offline IPC: no chart CDN). */
/** Container width in px (fluid charts draw 1:1, so text never stretches). */
function useWidth(enabled: boolean, fallback: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!enabled || !el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [enabled]);
  return [ref, w] as const;
}

export function LineChart({
  series, labels, unit, width = 600, height = 180, className = 'h-44', fluid = false,
}: {
  series: Series[]; labels: string[]; unit: string; width?: number; height?: number; className?: string;
  /** Fill the container width at a fixed pixel height (no aspect-ratio letterboxing). */
  fluid?: boolean;
}) {
  const [ref, measured] = useWidth(fluid, width);
  const W = fluid ? measured : width;
  const H = height;
  const all = series.flatMap((s) => s.values);
  if (all.length < 2) {
    return <div ref={ref} className={`flex items-center justify-center text-xs text-slate-500 ${className}`} style={fluid ? { height: H } : undefined}>Acumulando datos…</div>;
  }
  let min = Math.min(0, ...all);
  let max = Math.max(...all);
  if (max - min < 1e-6) max = min + 1;
  const span = max - min;
  min -= span * 0.05;
  max += span * 0.05;
  const n = Math.max(...series.map((s) => s.values.length));
  const x = (i: number) => PAD.l + (i / Math.max(1, n - 1)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - min) / (max - min)) * (H - PAD.t - PAD.b);
  const ticks = [max, (max + min) / 2, min];
  const zeroY = y(0);

  return (
    <div ref={ref}>
      <svg viewBox={`0 0 ${W} ${H}`} className={fluid ? 'block w-full' : `w-full ${className}`} style={fluid ? { height: H } : undefined} role="img" aria-label="Potencia en el tiempo">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(t)} y2={y(t)} stroke="#1e293b" />
            <text x={PAD.l - 6} y={y(t) + 3} textAnchor="end" fontSize="10" fill="#64748b">
              {fmt(t, Math.abs(max) < 10 ? 1 : 0)}
            </text>
          </g>
        ))}
        {min < 0 && <line x1={PAD.l} x2={W - PAD.r} y1={zeroY} y2={zeroY} stroke="#475569" strokeDasharray="2 3" />}
        {series.map((s) => (
          <polyline
            key={s.key}
            fill="none"
            stroke={s.color}
            strokeWidth={1.8}
            strokeDasharray={s.dashed ? '4 3' : undefined}
            strokeLinejoin="round"
            points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(' ')}
          />
        ))}
        <text x={PAD.l} y={H - 6} fontSize="10" fill="#64748b">
          {labels[0]}
        </text>
        <text x={W - PAD.r} y={H - 6} fontSize="10" fill="#64748b" textAnchor="end">
          {labels[labels.length - 1]}
        </text>
      </svg>
      <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-slate-400">
        {series.map((s) => (
          <span key={s.key} className="inline-flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-4" style={{ background: s.color }} />
            {s.label}
          </span>
        ))}
        <span className="ml-auto">{unit}</span>
      </div>
    </div>
  );
}
