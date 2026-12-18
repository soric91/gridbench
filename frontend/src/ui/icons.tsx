/** Line-art device glyphs (currentColor), in the spirit of IEC 60617 symbols. */
type P = { className?: string };

export const InverterIcon = ({ className = 'h-9 w-9' }: P) => (
  <svg viewBox="0 0 40 40" className={className} fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
    <rect x="4" y="4" width="32" height="32" rx="5" />
    <path d="M4 36 36 4" opacity=".5" />
    <path d="M9 13h9M9 16h9" />
    <path d="M22 27c1.5-3 3-3 4.5 0s3 3 4.5 0" />
  </svg>
);

export const MeterIcon = ({ className = 'h-9 w-9' }: P) => (
  <svg viewBox="0 0 40 40" className={className} fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
    <rect x="5" y="4" width="30" height="32" rx="5" />
    <rect x="10" y="9" width="20" height="8" rx="1.5" />
    <path d="M13 13h2M17 13h2M21 13h2M25 13h2" />
    <circle cx="20" cy="27" r="5" />
    <path d="m20 27 3-3" />
  </svg>
);

/** Breaker symbol (IEC): fixed contacts + moving blade; open blade tilts, trip shows an X. */
export const BreakerSymbol = ({ closed, tripped, live, className = 'h-16 w-10' }: P & { closed: boolean; tripped: boolean; live: boolean }) => {
  const color = tripped ? '#f87171' : closed ? (live ? '#f59e0b' : '#e2e8f0') : '#94a3b8';
  return (
    <svg viewBox="0 0 40 64" className={className} fill="none" strokeWidth="2.2" strokeLinecap="round" aria-hidden>
      <path d="M20 2v16" stroke={color} />
      <path d="M20 46v16" stroke={live && closed ? color : '#475569'} />
      <path d="M16 18h8" stroke={color} />
      <g style={{ transformOrigin: '20px 46px', transform: `rotate(${closed ? 0 : -32}deg)`, transition: 'transform 300ms ease' }}>
        <path d="M20 46V19" stroke={color} />
      </g>
      <circle cx="20" cy="46" r="2.4" fill={color} stroke="none" />
      {tripped && <path d="M14 26l12 12M26 26 14 38" stroke="#f87171" strokeWidth="1.8" />}
    </svg>
  );
};

/** Battery container glyph: body, terminal and charge cells. */
export const BatteryIcon = ({ className = 'h-9 w-9' }: P) => (
  <svg viewBox="0 0 40 40" className={className} fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
    <rect x="4" y="11" width="29" height="18" rx="3.5" />
    <path d="M33 17h3v6h-3" />
    <path d="M9 16v8M14 16v8M19 16v8M24 16v8" opacity=".6" />
  </svg>
);
