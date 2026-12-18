import { api } from '../../api/client';
import type { Consumer } from '../../api/types';
import { Badge, Button, Toggle } from '../../ui/kit';
import { fmt, fmtPower } from '../../ui/format';
import { QuadrantDial } from './QuadrantDial';

const ROMAN = ['—', 'I', 'II', 'III', 'IV'];

/** Live view of a consumer: P/Q/S/PF, quadrant, what is producing the reactive and how much of
 *  the demand is met by the plant's own generation versus the utility. */
export function ConsumerCard({ c, onEdit }: { c: Consumer; onEdit: () => void }) {
  const pvPct = c.p_kw > 0 ? (c.pv_kw / c.p_kw) * 100 : 0;
  const tone = c.character === 'capacitivo' ? 'warning' : c.character === 'inductivo' ? 'active' : 'muted';
  const remove = () => {
    if (window.confirm(`¿Eliminar el consumo “${c.name}”?`)) void api.deleteConsumer(c.id);
  };
  const part = (k: keyof Consumer['parts']) => c.parts?.[k];
  return (
    <div className="min-w-0 space-y-3 rounded-xl border border-slate-700/60 bg-slate-950/40 p-3">
      <div className="flex items-start gap-3">
        <QuadrantDial p={c.p_kw} q={c.q_kvar} size={84} />
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex items-center justify-between gap-2">
            <span className="truncate text-sm font-semibold text-slate-100">{c.name}</span>
            <Toggle checked={c.enabled} label="Habilitado" onChange={(v) => void api.updateConsumer(c.id, { enabled: v })} />
          </div>
          <div className="flex flex-wrap gap-1">
            <Badge tone={tone}>{c.character} · Q{ROMAN[c.quadrant]}</Badge>
            {c.phase !== '3P' && <Badge tone="neutral">Fase {c.phase}</Badge>}
            {c.limited && <Badge tone="warning" title="La demanda superó el tope: se recorta la carga general">Tope</Badge>}
          </div>
          <div className="grid grid-cols-4 gap-1 text-[11px] tabular-nums text-slate-400">
            <span>P <b className="text-slate-100">{fmtPower(c.p_kw)}</b></span>
            <span>Q <b className="text-slate-100">{fmt(c.q_kvar, 1)}</b> kvar</span>
            <span>S <b className="text-slate-100">{fmt(c.s_kva, 1)}</b> kVA</span>
            <span>FP <b className="text-slate-100">{fmt(c.pf, 2)}</b></span>
          </div>
        </div>
      </div>

      <div>
        <div className="mb-1 flex justify-between text-[11px] text-slate-400">
          <span>FV local {fmtPower(c.pv_kw)}</span>
          <span>Red {fmtPower(c.grid_kw)}</span>
        </div>
        <div className="flex h-2 overflow-hidden rounded-full bg-slate-700" title="Prioridad: generación más cercana primero">
          <div className="bg-amber-400 transition-all" style={{ width: `${pvPct}%` }} />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-x-3 gap-y-0.5 text-[11px] text-slate-500 sm:grid-cols-4">
        <span>General {fmt(part('general')?.p_kw ?? 0, 1)} kW</span>
        <span>Motores {c.motors_running} · {fmt(part('motors')?.q_kvar ?? 0, 1)} kvar</span>
        <span>Ventanas {fmt(part('windows')?.q_kvar ?? 0, 1)} kvar</span>
        <span>Cond. {c.caps_on}/{c.capacitors.mode === 'off' ? 0 : c.capacitors.steps} · {fmt(part('capacitors')?.q_kvar ?? 0, 1)} kvar</span>
      </div>

      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="subtle" onClick={onEdit}>Configurar</Button>
        <Button variant="danger" onClick={remove}>Eliminar</Button>
      </div>
    </div>
  );
}
