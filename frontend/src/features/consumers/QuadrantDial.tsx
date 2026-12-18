/** IEC 62053-23 metering quadrants, voltage as reference, seen from the load:
 *  I  +P +Q  import, inductive (lagging)   II  −P +Q  export, Q imported
 *  III −P −Q  export, capacitive           IV  +P −Q  import, capacitive (leading)
 *  The dot is the present operating point (P on x, Q on y). */
export function QuadrantDial({ p, q, size = 120 }: { p?: number; q?: number; size?: number }) {
  const c = size / 2;
  const r = c - 10;
  const s = Math.hypot(p ?? 0, q ?? 0);
  const dot = p !== undefined && q !== undefined && s > 1e-6
    ? { x: c + (p / s) * r * 0.85, y: c - (q / s) * r * 0.85 }
    : null;
  const quad = !dot ? 0 : p! >= 0 ? (q! >= 0 ? 1 : 4) : q! >= 0 ? 2 : 3;
  const big = size >= 100;
  const label = (x: number, y: number, t: string, sub: string, on: boolean) => (
    <g>
      <text x={x} y={y} textAnchor="middle" className={on ? 'fill-amber-300' : 'fill-slate-500'} fontSize={big ? 12 : 10} fontWeight={600}>{t}</text>
      {big && <text x={x} y={y + 11} textAnchor="middle" className="fill-slate-500" fontSize={8}>{sub}</text>}
    </g>
  );
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`Cuadrante ${quad || '—'}`} className="shrink-0">
      <circle cx={c} cy={c} r={r} className="fill-slate-950/60 stroke-slate-700" />
      <line x1={c - r} y1={c} x2={c + r} y2={c} className="stroke-slate-600" />
      <line x1={c} y1={c - r} x2={c} y2={c + r} className="stroke-slate-600" />
      <text x={c + r - 2} y={c - 3} textAnchor="end" className="fill-slate-400" fontSize={8}>+P</text>
      <text x={c + 3} y={c - r + 9} className="fill-slate-400" fontSize={8}>+Q</text>
      {label(c + r / 2, c - r / 2 - 2, 'I', 'inductivo', quad === 1)}
      {label(c - r / 2, c - r / 2 - 2, 'II', 'exporta', quad === 2)}
      {label(c - r / 2, c + r / 2 + 2, 'III', 'exporta', quad === 3)}
      {label(c + r / 2, c + r / 2 + 2, 'IV', 'capacitivo', quad === 4)}
      {dot && (
        <>
          <line x1={c} y1={c} x2={dot.x} y2={dot.y} className="stroke-amber-400" strokeWidth={2} />
          <circle cx={dot.x} cy={dot.y} r={4} className="fill-amber-400" />
        </>
      )}
    </svg>
  );
}
