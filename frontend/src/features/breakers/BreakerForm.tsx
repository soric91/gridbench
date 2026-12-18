import { useState } from 'react';
import { api } from '../../api/client';
import type { Breaker, BreakerIoLink, BreakerRole, Catalog } from '../../api/types';
import { Badge, Button, ErrorNote, Field, NumberInput, Select, TextInput } from '../../ui/kit';
import { defaultTransport, toTransport, TransportEditor, type TransportDraft } from '../../ui/TransportEditor';
import { BreakerIoEditor } from './BreakerIoEditor';

const ROLE_TEXT: Record<BreakerRole, string> = {
  incoming:
    'Entre la red y el barraje. Abierto: el barraje queda sin tensión (carga y generación fuera); los inversores ven ausencia de red.',
  pv_totalizer:
    'Totalizador motorizado que agrupa todos los inversores del barraje. Abierto: los inversores se desconectan (anti-isla) y la carga sigue alimentada desde la red.',
  bess_feeder:
    'Alimentador motorizado que agrupa las baterías (BESS) del barraje. Abierto: el PCS pierde la red y las baterías quedan aisladas (P = 0, falla de red); inversores y carga no se afectan. Al cerrar, el PCS espera ~30 s antes de reconectar.',
  trafo_feeder:
    'En media tensión, entre el barraje y el transformador. Abierto: el transformador y todo su barraje de BT (inversores, BESS, carga) quedan sin tensión.',
};
const ROLE_NAMES: Record<BreakerRole, string> = {
  incoming: 'Interruptor de entrada',
  pv_totalizer: 'Totalizador FV',
  bess_feeder: 'Alimentador BESS',
  trafo_feeder: 'Alimentador transformador',
};

interface Props {
  busId: string;
  mv?: boolean;   // MV busbar: only MV switchgear (e.g. VD4 + REF615)
  role: BreakerRole;
  catalog: Catalog;
  existing?: Breaker;
  onDone: () => void;
}

/** Switching device chosen by datasheet: the reference fixes the ONE control method
 *  (Modbus through its communication module, or hard-wired orders/contacts). */
export function BreakerForm({ busId, mv = false, role, catalog, existing, onDone }: Props) {
  const specs = (catalog.switchgear ?? []).filter((s) => (s.voltage_class === 'mv') === mv);
  const options = existing?.spec.legacy ? [...specs, existing.spec] : specs;
  const [specKey, setSpecKey] = useState(existing?.spec.key ?? specs[0]?.key ?? 'schneider_nsx_mt');
  const spec = options.find((s) => s.key === specKey);
  const [name, setName] = useState(existing?.name ?? ROLE_NAMES[role]);
  const [rated, setRated] = useState(existing?.rated_a ?? spec?.rated_a[0] ?? 250);
  const [transport, setTransport] = useState<TransportDraft>(() => {
    const t = existing?.modbus?.transport;
    return t
      ? { mode: t.mode, unit_id: t.unit_id, host: t.host, tcp_port: t.tcp_port, serial_port: t.serial_port ?? '', baudrate: t.baudrate, parity: t.parity }
      : defaultTransport(spec?.transports ?? ['tcp'], spec?.default_unit_id ?? 1, spec?.default_baud, spec?.default_parity);
  });
  const [io, setIo] = useState<BreakerIoLink | null>(existing?.io ?? null);
  const [error, setError] = useState<string | null>(null);

  const pickSpec = (key: string) => {
    const s = options.find((o) => o.key === key);
    setSpecKey(key);
    if (!s) return;
    if (!s.rated_a.includes(rated)) setRated(s.rated_a[0]);
    if (s.control === 'modbus') {
      setIo(null);
      setTransport(defaultTransport(s.transports, s.default_unit_id, s.default_baud, s.default_parity));
    } else if (io && s.maintained_only) {
      setIo({ ...io, open_do: null, tripped_di: s.can_trip ? io.tripped_di : null });
    }
  };

  const save = () => {
    const modbus = spec?.control === 'modbus';
    const body = {
      name,
      role,
      spec_key: specKey,
      rated_a: rated,
      transport: modbus ? toTransport(transport) : null,
      io: modbus ? null : io,
    };
    const req = existing ? api.updateBreaker(existing.id, body) : api.addBreaker(busId, body);
    void req.then(onDone).catch((e: Error) => setError(e.message));
  };
  const remove = () => {
    if (existing && window.confirm(`¿Eliminar ${existing.name}? El circuito queda puenteado (siempre cerrado).`)) {
      void api.deleteBreaker(existing.id).then(onDone);
    }
  };

  return (
    <div className="space-y-4">
      <p className="rounded-lg border border-slate-700/60 bg-slate-950/50 p-3 text-xs text-slate-400">{ROLE_TEXT[role]}</p>
      <Field label="Equipo (según ficha técnica)">
        <Select
          value={specKey}
          onChange={pickSpec}
          options={options.map((s) => ({ value: s.key, label: `${s.brand} — ${s.model}${s.legacy ? ' (legado)' : ''}` }))}
        />
      </Field>
      {spec && (
        <div className="space-y-1 rounded-lg border border-slate-800 p-3 text-[11px] text-slate-400">
          <div className="flex flex-wrap gap-1.5">
            <Badge tone="neutral">{spec.kind}</Badge>
            <Badge tone="active">
              {spec.control === 'modbus' ? `Modbus ${spec.transports.map((t) => t.toUpperCase()).join(' / ')}` : 'Cableado (DO/DI)'}
            </Badge>
            {spec.close_s > 0 && (
              <Badge tone="muted">
                cierre {Math.round(spec.close_s * 1000)} ms · apertura {Math.round(spec.open_s * 1000)} ms
              </Badge>
            )}
            {spec.min_cycle_s > 0 && <Badge tone="muted">máx. {Math.round(60 / spec.min_cycle_s)} maniobras/min</Badge>}
          </div>
          <p>{spec.notes}</p>
          <p className="text-slate-600">Fuente: {spec.source}</p>
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Nombre">
          <TextInput value={name} onChange={setName} />
        </Field>
        <Field label="Corriente nominal In (A)">
          {spec && spec.rated_a.length > 1 ? (
            <Select
              value={String(rated)}
              onChange={(v) => setRated(Number(v))}
              options={spec.rated_a.map((a) => ({ value: String(a), label: `${a} A` }))}
            />
          ) : (
            <NumberInput value={rated} min={1} max={6300} onChange={setRated} />
          )}
        </Field>
      </div>
      {spec?.control === 'modbus' ? (
        <div>
          <div className="mb-2 text-xs font-medium text-slate-300">Comunicación Modbus (módulo incluido en la referencia)</div>
          <TransportEditor offered={spec.transports} value={transport} onChange={setTransport} />
        </div>
      ) : (
        spec && (
          <div>
            <div className="mb-2 text-xs font-medium text-slate-300">Cableado a E/S remota (órdenes y contactos 24 VDC)</div>
            <BreakerIoEditor spec={spec} value={io} onChange={setIo} />
          </div>
        )
      )}
      <ErrorNote message={error} />
      <div className="flex items-center justify-between gap-2">
        {existing ? (
          <Button variant="danger" onClick={remove}>
            Eliminar interruptor
          </Button>
        ) : (
          <span />
        )}
        <div className="flex gap-2">
          <Button variant="subtle" onClick={onDone}>
            Cancelar
          </Button>
          <Button variant="primary" onClick={save} disabled={!name || !(rated > 0) || !spec}>
            {existing ? 'Guardar' : 'Agregar'}
          </Button>
        </div>
      </div>
    </div>
  );
}
