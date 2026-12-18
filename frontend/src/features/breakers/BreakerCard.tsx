import { useState } from 'react';
import { OutOfServiceBadge, outCls, ServiceButton } from '../../ui/ServiceButton';
import { api, type BreakerAction } from '../../api/client';
import type { Breaker } from '../../api/types';
import { Badge, Button, ErrorNote } from '../../ui/kit';
import { fmt } from '../../ui/format';
import { BreakerSymbol } from '../../ui/icons';
import { Bar, Signal24 } from '../../ui/viz';
import { ModbusBadge } from '../registers/ModbusBadge';

interface Props {
  breaker: Breaker;
  onEdit: () => void;
  onRegisters: () => void;
}

/** Motorized breaker: IEC symbol, position, 24 VDC auxiliary contacts and remote commands. */
export function BreakerCard({ breaker: b, onEdit, onRegisters }: Props) {
  const [error, setError] = useState<string | null>(null);
  const run = (action: BreakerAction) =>
    void api
      .commandBreaker(b.id, action)
      .then(() => setError(null))
      .catch((e: Error) => setError(e.message));
  const state = b.tripped ? (b.trip_cause === 'overcurrent' ? 'Disparo 51P (sobrecorriente)' : 'Disparado') : b.closed ? 'Cerrado' : 'Abierto';
  const tone = b.tripped ? 'alarm' : b.closed ? 'active' : 'muted';
  return (
    <div
      className={`flex h-full flex-col gap-3 rounded-2xl border bg-gradient-to-b from-slate-900 to-slate-950 p-3.5 ${outCls(b.in_service)} ${
        b.tripped ? 'border-red-500/60' : 'border-slate-700/60'
      }`}
    >
      <div className="flex items-start gap-3">
        <div className="rounded-xl border border-slate-700 bg-slate-950 px-2 py-1">
          <BreakerSymbol closed={b.closed} tripped={b.tripped} live={b.downstream_live} />
        </div>
        <div className="min-w-0 flex-1 space-y-1">
          <div className="truncate text-sm font-semibold text-slate-100">{b.name}</div>
          <div className="text-[11px] text-slate-500">
            {b.role_label} · In {fmt(b.rated_a, 0)} A{b.moving ? ' · maniobrando…' : ''}
          </div>
          <div className="truncate text-[10px] text-slate-500" title={b.spec.notes}>
            {b.spec.brand} {b.spec.model}
          </div>
          <div className="flex flex-wrap items-center gap-1">
            <Badge tone={tone}>{state}</Badge>
            <Badge tone={b.spring_charged ? 'muted' : 'warning'}>{b.spring_charged ? 'resorte cargado' : 'cargando resorte…'}</Badge>
            <Badge tone="muted">{b.operations} maniobras</Badge>
          </div>
        </div>
      </div>

      <Bar label="I" value={b.current_a} max={b.rated_a} unit="A" />

      <div className="grid grid-cols-3 gap-1.5">
        <Signal24 label="52a" volts={b.contacts['52a']} />
        <Signal24 label="52b" volts={b.contacts['52b']} />
        <Signal24 label="Disp." volts={b.contacts.trip} />
      </div>

      <div className="flex flex-wrap gap-1.5">
        <Button variant="primary" disabled={b.closed || b.tripped} onClick={() => run('close')}>
          Cerrar
        </Button>
        <Button disabled={!b.closed} onClick={() => run('open')}>
          Abrir
        </Button>
        {b.tripped ? (
          <Button onClick={() => run('reset')}>Reset</Button>
        ) : (
          <Button variant="danger" disabled={!b.closed || !b.spec.can_trip} onClick={() => run('trip')} title="Simula disparo por protección">
            Disparo
          </Button>
        )}
      </div>
      <ErrorNote message={error} />

      <div className="mt-auto flex flex-wrap items-center gap-1.5 border-t border-slate-800 pt-2">
        {b.modbus ? (
          <>
            <ModbusBadge info={b.modbus} />
            <span className="text-[11px] text-slate-500">id {b.modbus.transport.unit_id}</span>
          </>
        ) : (
          <span className="text-[11px] text-slate-500" title={b.spec.model}>
            Cableado{b.io ? ' a E/S remota' : ' (solo mando local)'}
          </span>
        )}
        <span className="ml-auto flex flex-wrap items-center gap-1">
          <OutOfServiceBadge inService={b.in_service} />
          <ServiceButton id={b.id} inService={b.in_service !== false} />
          {b.modbus && (
            <Button variant="subtle" onClick={onRegisters}>
              Mapa
            </Button>
          )}
          <Button variant="subtle" onClick={onEdit}>
            Configurar
          </Button>
        </span>
      </div>
    </div>
  );
}
