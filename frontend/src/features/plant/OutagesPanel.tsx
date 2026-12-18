import type { Outage } from '../../api/types';
import { Card } from '../../ui/kit';
import { ServiceButton } from '../../ui/ServiceButton';

const LEVEL = {
  alarm: { box: 'border-red-500/50 bg-red-500/5', tag: 'border-red-500/60 bg-red-500/15 text-red-200', label: 'Afecta a otros equipos' },
  warning: { box: 'border-yellow-400/40 bg-yellow-400/5', tag: 'border-yellow-400/60 bg-yellow-400/10 text-yellow-200', label: 'La planta sigue, con pérdidas' },
  ok: { box: 'border-slate-700 bg-slate-900/40', tag: 'border-slate-600 bg-slate-800 text-slate-300', label: 'Sin efecto en el resto' },
} as const;
const ORDER = { alarm: 0, warning: 1, ok: 2 } as const;

/** Every item out of service with the cascade it causes, most severe first. */
export function OutagesPanel({ items }: { items: Outage[] }) {
  if (items.length === 0) return null;
  const sorted = [...items].sort((a, b) => ORDER[a.level] - ORDER[b.level]);
  return (
    <Card className="space-y-3 p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-100">Equipos fuera de servicio ({items.length})</h2>
        <span className="text-[11px] text-slate-500">Se conservan en la planta; la simulación sigue sin ellos.</span>
      </div>
      <div className="grid gap-2 grid-cols-[repeat(auto-fit,minmax(min(100%,26rem),1fr))]">
        {sorted.map((o) => (
          <div key={o.id} className={`min-w-0 space-y-1.5 rounded-xl border p-3 ${LEVEL[o.level].box}`}>
            <div className="flex flex-wrap items-center gap-2">
              <span className="min-w-0 truncate text-sm font-medium text-slate-100">{o.kind_label} · {o.name}</span>
              <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] ${LEVEL[o.level].tag}`}>{LEVEL[o.level].label}</span>
              <span className="ml-auto"><ServiceButton id={o.id} inService={false} /></span>
            </div>
            <ul className="list-disc space-y-0.5 pl-4 text-[11px] leading-snug text-slate-400">
              {o.effects.map((e) => <li key={e}>{e}</li>)}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}
