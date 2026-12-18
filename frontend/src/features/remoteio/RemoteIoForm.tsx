import { useState } from 'react';
import { api } from '../../api/client';
import type { Catalog, RemoteIo } from '../../api/types';
import { Button, Field, NumberInput, Select, TextInput } from '../../ui/kit';
import { defaultTransport, toTransport, TransportEditor, type TransportDraft } from '../../ui/TransportEditor';

const DEFAULT_RAIL = ['EX-200H', 'EX-300H', 'EX-4014', 'EX-5014'];

interface Props {
  catalog: Catalog;
  existing?: RemoteIo;
  onDone: () => void;
}

export function RemoteIoForm({ catalog, existing, onDone }: Props) {
  const mods = catalog.io_modules ?? [];
  const [name, setName] = useState(existing?.name ?? '');
  const [rail, setRail] = useState<string[]>(existing?.modules ?? DEFAULT_RAIL);
  const [add, setAdd] = useState(mods[0]?.key ?? 'EX-200H');
  const [wd, setWd] = useState(existing?.watchdog_10ms ?? 0);
  const [timeout, setTimeoutS] = useState(existing?.timeout_s ?? 30);
  const [action, setAction] = useState<'0' | '2'>(existing?.fail_action === 2 ? '2' : '0');
  const [transport, setTransport] = useState<TransportDraft>(() => {
    const t = existing?.modbus.transport;
    return t ? { mode: t.mode, unit_id: t.unit_id, host: t.host, tcp_port: t.tcp_port, serial_port: '', baudrate: t.baudrate, parity: t.parity }
      : defaultTransport(['tcp'], 1);
  });
  const [error, setError] = useState<string | null>(null);

  const move = (i: number, d: -1 | 1) => {
    const j = i + d;
    if (j < 0 || j >= rail.length) return;
    const next = [...rail];
    [next[i], next[j]] = [next[j], next[i]];
    setRail(next);
  };

  const save = () => {
    const body = { name: name.trim() || null, modules: rail, watchdog_10ms: wd || 0, timeout_s: timeout || 0,
      fail_action: Number(action), transport: toTransport(transport) };
    const req = existing ? api.updateRemoteIo(existing.id, body) : api.addRemoteIo(body);
    void req.then(onDone).catch((e: Error) => setError(e.message));
  };
  const remove = () => {
    if (existing && window.confirm(`¿Eliminar ${existing.name}?`)) void api.deleteRemoteIo(existing.id).then(onDone);
  };

  return (
    <div className="space-y-4 text-xs">
      <Field label="Nombre">
        <TextInput value={name} onChange={setName} placeholder="Decowell EX-1130" />
      </Field>

      <Field label="Módulos (orden físico)" hint="Mover un módulo cambia las direcciones de los que siguen. Canales y rangos: VERIFICAR con el manual EX.">
        <ol className="space-y-1">
          {rail.map((key, i) => (
            <li key={`${key}-${i}`} className="flex items-center gap-2 rounded border border-slate-800 px-2 py-1">
              <span className="w-12 text-slate-500">slot {i + 1}</span>
              <span className="flex-1 text-slate-200">{key} <span className="text-slate-500">{mods.find((m) => m.key === key)?.label}</span></span>
              <Button variant="subtle" onClick={() => move(i, -1)} disabled={i === 0}>↑</Button>
              <Button variant="subtle" onClick={() => move(i, 1)} disabled={i === rail.length - 1}>↓</Button>
              <Button variant="danger" onClick={() => setRail(rail.filter((_, k) => k !== i))} disabled={rail.length === 1}>✕</Button>
            </li>
          ))}
        </ol>
        <div className="mt-2 flex gap-2">
          <Select value={add} onChange={setAdd} options={mods.map((m) => ({ value: m.key, label: `${m.key} — ${m.label}` }))} />
          <Button onClick={() => setRail([...rail, add])} disabled={rail.length >= 32}>+ Módulo</Button>
        </div>
      </Field>

      <div className="grid grid-cols-3 gap-3">
        <Field label="Watchdog 4384 (×10 ms)" hint="0 = desactivado">
          <NumberInput value={wd} min={0} max={65535} onChange={setWd} />
        </Field>
        <Field label="Timeout conexión 4401 (s)" hint="Defecto 30 s">
          <NumberInput value={timeout} min={0} max={65535} onChange={setTimeoutS} />
        </Field>
        <Field label="Tras falla de bus 4405">
          <Select value={action} onChange={setAction} options={[{ value: '0', label: '0x0000 apagar salidas' }, { value: '2', label: '0x0002 mantener último valor' }]} />
        </Field>
      </div>

      <TransportEditor offered={['tcp']} value={transport} onChange={setTransport} />

      {error && <p className="text-red-400">{error}</p>}
      <div className="flex justify-between">
        {existing ? <Button variant="danger" onClick={remove}>Eliminar</Button> : <span />}
        <Button variant="primary" onClick={save}>{existing ? 'Guardar' : 'Agregar'}</Button>
      </div>
    </div>
  );
}
