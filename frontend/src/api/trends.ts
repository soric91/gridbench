import type { PlantState } from './types';

/** Client-side rolling history per device (1 sample per live snapshot ≈ 1 s). */
const MAX_POINTS = 300;
const store = new Map<string, number[]>();
let lastStamp = '';

const push = (key: string, value: number) => {
  const prev = store.get(key) ?? [];
  const next = prev.length >= MAX_POINTS ? [...prev.slice(1), value] : [...prev, value];
  store.set(key, next);
};

export function recordTrends(state: PlantState): void {
  if (state.clock.time === lastStamp) return;
  lastStamp = state.clock.time;
  for (const inv of state.inverters) {
    push(`${inv.id}:p`, inv.ac_power_kw);
    push(`${inv.id}:dc`, inv.dc_power_kw);
    push(`${inv.id}:q`, inv.reactive_kvar);
    push(`${inv.id}:t`, inv.temperature_c);
  }
  for (const m of state.meters) {
    push(`${m.id}:p`, m.p_total_kw);
    push(`${m.id}:q`, m.q_total_kvar);
    push(`${m.id}:f`, m.frequency_hz);
    m.v_ln.forEach((v, i) => push(`${m.id}:v${i}`, v));
  }
  for (const b of state.batteries ?? []) {
    push(`${b.id}:p`, b.p_kw);
    push(`${b.id}:soc`, b.soc_pct);
  }
  for (const b of state.breakers) push(`${b.id}:i`, b.current_a);
  for (const s of state.stations ?? []) {
    if (s.irradiance_wm2 !== null) push(`${s.id}:g`, s.irradiance_wm2);
    if (s.ambient_c !== null) push(`${s.id}:ta`, s.ambient_c);
  }
}

export const trend = (key: string): number[] => store.get(key) ?? [];
