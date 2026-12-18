const formatters = new Map<number, Intl.NumberFormat>();

const nf = (digits: number): Intl.NumberFormat => {
  let f = formatters.get(digits);
  if (!f) {
    f = new Intl.NumberFormat('es-CO', { minimumFractionDigits: digits, maximumFractionDigits: digits });
    formatters.set(digits, f);
  }
  return f;
};

export const fmt = (value: number | null | undefined, digits = 1): string =>
  value === null || value === undefined || Number.isNaN(value) ? '—' : nf(digits).format(value);

export const fmtPower = (kw: number): string =>
  Math.abs(kw) >= 1000 ? `${fmt(kw / 1000, 2)} MW` : `${fmt(kw, Math.abs(kw) < 10 ? 2 : 1)} kW`;

export const fmtVoltage = (v: number): string =>
  v >= 1000 ? `${fmt(v / 1000, 2)} kV` : `${fmt(v, 1)} V`;

export const SYSTEM_SHORT: Record<string, string> = {
  '1P2W': 'Monofásico bifilar',
  '1P3W': 'Monofásico trifilar',
  '3P3W': 'Trifásico trifilar',
  '3P4W': 'Trifásico tetrafilar',
  SWER: 'Monofilar MRT',
};

export const PHASES = ['L1', 'L2', 'L3'];
