import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import type { BreakerIoLink, RemoteIo, SwitchgearSpec } from '../../api/types';
import { Field, Select } from '../../ui/kit';

type Mode = 'none' | 'single' | 'pulse';

/** Hard-wired motor-mechanism orders and contacts through an EX-1130, wired like a
 *  Schneider ComPacT NSX + MT: A2 close, A4 open, OF (ON/OFF) and SD (trip) contacts. */
export function BreakerIoEditor({ spec, value, onChange }: { spec: SwitchgearSpec; value: BreakerIoLink | null; onChange: (v: BreakerIoLink | null) => void }) {
  const [units, setUnits] = useState<RemoteIo[]>([]);
  useEffect(() => {
    api.state().then((s) => setUnits(s.remote_io ?? [])).catch(() => setUnits([]));
  }, []);
  const mode: Mode = !value ? 'none' : value.open_do ? 'pulse' : 'single';
  const unit = units.find((u) => u.id === value?.rio_id) ?? units[0];

  const channels = (kind: 'do' | 'di') =>
    (unit?.slots ?? [])
      .filter((s) => s.kind === kind)
      .flatMap((s) => s.values.map((_, c) => ({ value: `${s.slot}:${c}`, label: `Slot ${s.slot} ${s.key} · canal ${c + 1}` })));
  const dos = channels('do');
  const dis = channels('di');
  const none = { value: '', label: '— sin cablear —' };

  const setMode = (m: Mode) => {
    if (m === 'none' || !unit) return onChange(null);
    onChange({
      rio_id: unit.id,
      close_do: value?.close_do ?? dos[0]?.value ?? '',
      open_do: m === 'pulse' ? (value?.open_do ?? dos[1]?.value ?? null) : null,
      closed_di: value?.closed_di ?? dis[0]?.value ?? null,
      tripped_di: spec.can_trip ? (value?.tripped_di ?? dis[1]?.value ?? null) : null,
    });
  };
  const set = (patch: Partial<BreakerIoLink>) => value && onChange({ ...value, ...patch });

  if (units.length === 0) {
    return <p className="text-[11px] text-slate-500">Sin E/S remota: agrega un Decowell EX-1130 para cablear las órdenes del mando motorizado.</p>;
  }
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Cableado del mando" hint={`${spec.brand} ${spec.model}`}>
          <Select<Mode>
            value={mode}
            onChange={setMode}
            options={[
              { value: 'none', label: 'Sin cablear (solo mando local)' },
              {
                value: 'single',
                label: spec.maintained_only
                  ? `1 DO mantenido → ${spec.order_close}`
                  : `1 DO mantenido (NA → ${spec.order_close}, NC → ${spec.order_open})`,
              },
              ...(spec.maintained_only
                ? []
                : [{ value: 'pulse' as Mode, label: `2 DO por pulsos (${spec.order_close} cierre, ${spec.order_open} apertura)` }]),
            ]}
          />
        </Field>
        {value && (
          <Field label="Acoplador">
            <Select value={value.rio_id} onChange={(id) => set({ rio_id: id })} options={units.map((u) => ({ value: u.id, label: `${u.name} (${u.modbus.label})` }))} />
          </Field>
        )}
      </div>
      {value && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={mode === 'single' ? `DO ${spec.order_close} (1 cierra / 0 abre)` : `DO orden de cierre → ${spec.order_close}`}>
            <Select value={value.close_do} onChange={(v) => set({ close_do: v })} options={dos} />
          </Field>
          {mode === 'pulse' && (
            <Field label={`DO orden de apertura → ${spec.order_open}`}>
              <Select value={value.open_do ?? ''} onChange={(v) => set({ open_do: v || null })} options={dos} />
            </Field>
          )}
          <Field label={`DI contacto ${spec.contact_closed} (cerrado)`}>
            <Select value={value.closed_di ?? ''} onChange={(v) => set({ closed_di: v || null })} options={[none, ...dis]} />
          </Field>
          {spec.can_trip && (
            <Field label={`DI contacto ${spec.contact_tripped}`}>
              <Select value={value.tripped_di ?? ''} onChange={(v) => set({ tripped_di: v || null })} options={[none, ...dis]} />
            </Field>
          )}
        </div>
      )}
      {value && (
        <p className="text-[11px] text-slate-500">
          El mando actúa por flanco de la salida. Con 1 DO mantenido, si el EX-1130 apaga salidas por watchdog/timeout (4405 = 0) el totalizador abre.
          Una orden rechazada (resorte cargando, disparado) queda pendiente y se ejecuta al habilitarse.
        </p>
      )}
    </div>
  );
}
