import { useState } from 'react';
import { api } from '../api/client';

/** ⏻ Take a plant item out of service (kept, not simulated, Modbus silent) or back in.
 *  A span with role=button so it can live inside clickable cards; clicks don't bubble. */
export function ServiceButton({ id, inService }: { id: string; inService: boolean }) {
  const [busy, setBusy] = useState(false);
  const toggle = () => {
    if (busy) return;
    setBusy(true);
    api.setService(id, !inService).finally(() => setBusy(false));
  };
  return (
    <span
      role="button"
      tabIndex={0}
      aria-pressed={!inService}
      aria-disabled={busy}
      title={inService ? 'Sacar de servicio: deja de simularse sin eliminarlo' : 'Volver a poner en servicio'}
      onClick={(e) => {
        e.stopPropagation();
        toggle();
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          e.stopPropagation();
          toggle();
        }
      }}
      className={`inline-flex shrink-0 cursor-pointer items-center gap-1 whitespace-nowrap rounded-lg border px-2 py-1 text-[11px] transition-colors ${
        inService
          ? 'border-slate-700 text-slate-300 hover:border-red-500/50 hover:text-red-300'
          : 'border-amber-400/70 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25'
      } ${busy ? 'opacity-50' : ''}`}
    >
      ⏻ {inService ? 'Apagar' : 'Encender'}
    </span>
  );
}

/** Dimming for cards of items out of service. */
export const outCls = (inService: boolean | undefined) => (inService === false ? 'opacity-60 grayscale-[40%]' : '');

export function OutOfServiceBadge({ inService }: { inService: boolean | undefined }) {
  if (inService !== false) return null;
  return (
    <span className="shrink-0 whitespace-nowrap rounded-full border border-amber-400/60 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-200">
      Fuera de servicio
    </span>
  );
}
