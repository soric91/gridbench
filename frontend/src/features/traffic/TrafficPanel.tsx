import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../../api/client';
import type { TrafficDevice, TrafficEntry } from '../../api/types';
import { Badge, Button, Modal, Toggle } from '../../ui/kit';

const POLL_MS = 1000;
const KEEP = 1500;
const FC_NAMES: Record<number, string> = {
  1: 'Leer coils', 2: 'Leer entradas', 3: 'Leer holding', 4: 'Leer input',
  5: 'Escribir coil', 6: 'Escribir registro', 15: 'Escribir coils', 16: 'Escribir registros', 23: 'Leer/escribir',
};
const EXC: Record<number, string> = { 1: 'función ilegal', 2: 'dirección ilegal', 3: 'valor ilegal', 4: 'falla del equipo' };

/** Modbus request log of every simulated device, filterable per device. */
export function TrafficPanel({ onClose }: { onClose: () => void }) {
  const [devices, setDevices] = useState<TrafficDevice[]>([]);
  const [selected, setSelected] = useState<string[]>([]);       // [] = all
  const [entries, setEntries] = useState<TrafficEntry[]>([]);
  const [paused, setPaused] = useState(false);
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const since = useRef(0);

  // new filter → reload from the start of what the server keeps
  useEffect(() => {
    since.current = 0;
    setEntries([]);
  }, [selected, errorsOnly]);

  useEffect(() => {
    if (paused) return undefined;
    let alive = true;
    const poll = () =>
      api
        .traffic(selected, since.current, errorsOnly)
        .then((r) => {
          if (!alive) return;
          setDevices(r.devices);
          since.current = r.last_seq;
          if (r.entries.length) setEntries((old) => [...old, ...r.entries].slice(-KEEP));
          setError(null);
        })
        .catch((e: Error) => alive && setError(e.message));
    void poll();
    const id = window.setInterval(poll, POLL_MS);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [paused, selected, errorsOnly]);

  const names = useMemo(() => Object.fromEntries(devices.map((d) => [d.id, d.name])), [devices]);
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const clear = () => void api.clearTraffic().then(() => setEntries([]));
  const sorted = [...devices].sort((a, b) => b.rate - a.rate || a.name.localeCompare(b.name));

  return (
    <Modal title="Tráfico Modbus" onClose={onClose} wide>
      <div className="grid gap-3 text-xs lg:grid-cols-[17rem_1fr]">
        <aside className="space-y-1">
          <div className="mb-1 flex items-center justify-between">
            <span className="text-[11px] font-semibold text-slate-300">Equipos</span>
            <button type="button" className="text-[11px] text-amber-300 hover:underline" onClick={() => setSelected([])}>
              {selected.length ? 'Ver todos' : 'Todos'}
            </button>
          </div>
          <div className="max-h-[60vh] space-y-1 overflow-auto pr-1">
            {sorted.map((d) => {
              const on = selected.includes(d.id);
              return (
                <button
                  key={d.id}
                  type="button"
                  onClick={() => toggle(d.id)}
                  className={`w-full rounded-lg border px-2 py-1.5 text-left ${on ? 'border-amber-500/60 bg-amber-500/10' : 'border-slate-800 hover:border-slate-600'}`}
                >
                  <div className="flex items-center gap-1.5">
                    <span className={`h-1.5 w-1.5 rounded-full ${d.rate > 0 ? 'bg-emerald-400' : 'bg-slate-600'}`} />
                    <span className="truncate text-slate-200">{d.name}</span>
                    <span className="ml-auto font-mono text-[10px] text-slate-400">{d.rate.toFixed(1)}/s</span>
                  </div>
                  <div className="mt-0.5 flex min-w-0 gap-2 whitespace-nowrap text-[10px] text-slate-500">
                    <span className="shrink-0">{d.kind}</span>
                    <span className="truncate font-mono" title={d.label}>{d.label}</span>
                    {d.errors > 0 && <span className="text-red-400">{d.errors} err</span>}
                  </div>
                </button>
              );
            })}
            {devices.length === 0 && <p className="text-slate-500">Sin equipos Modbus montados.</p>}
          </div>
        </aside>
        <section className="min-w-0">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <Badge tone="neutral">{selected.length ? `${selected.length} equipo(s)` : 'Todos los equipos'}</Badge>
            <Toggle checked={errorsOnly} onChange={setErrorsOnly} label="Solo errores" />
            <span className="text-[11px] text-slate-400">Solo errores</span>
            <div className="ml-auto flex gap-1">
              <Button variant="subtle" onClick={() => setPaused((p) => !p)}>{paused ? '▶ Reanudar' : '⏸ Pausar'}</Button>
              <Button variant="subtle" onClick={clear}>Limpiar</Button>
            </div>
          </div>
          {error && <p className="mb-2 text-red-400">{error}</p>}
          <div className="max-h-[60vh] overflow-auto rounded-lg border border-slate-800 bg-slate-950">
            <table className="w-full font-mono text-[11px]">
              <thead className="sticky top-0 bg-slate-900 text-slate-400">
                <tr>
                  {['Hora', 'Equipo', 'Id', 'FC', 'Dir.', 'Cant.', 'Valores', 'Resultado', 'PDU'].map((h) => (
                    <th key={h} className="px-2 py-1 text-left font-medium">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {[...entries].reverse().map((e) => (
                  <tr key={e.seq} className={`border-t border-slate-900 ${e.exception !== null ? 'text-red-300' : 'text-slate-300'}`}>
                    <td className="whitespace-nowrap px-2 py-0.5 text-slate-500" title={`Simulado ${e.sim_time}`}>
                      {new Date(e.t * 1000).toLocaleTimeString('es-CO', { hour12: false })}.{String(Math.round((e.t % 1) * 1000)).padStart(3, '0')}
                    </td>
                    <td className="max-w-[10rem] truncate px-2" title={e.label}>{names[e.device_id] ?? e.device_id}</td>
                    <td className="px-2">{e.unit_id}</td>
                    <td className="px-2" title={FC_NAMES[e.fc] ?? ''}>{String(e.fc).padStart(2, '0')}</td>
                    <td className="px-2">{e.address}</td>
                    <td className="px-2">{e.count}</td>
                    <td className="max-w-[14rem] truncate px-2" title={e.values.join(' ')}>{e.values.join(' ')}</td>
                    <td className="whitespace-nowrap px-2">{e.exception === null ? 'OK' : `Exc ${e.exception} ${EXC[e.exception] ?? ''}`}</td>
                    <td className="whitespace-nowrap px-2 text-slate-500">{e.pdu}</td>
                  </tr>
                ))}
                {entries.length === 0 && (
                  <tr><td colSpan={9} className="px-2 py-4 text-center text-slate-500">Sin peticiones todavía{paused ? ' (en pausa)' : ''}.</td></tr>
                )}
              </tbody>
            </table>
          </div>
          <p className="mt-1 text-[10px] text-slate-500">
            Toca uno o varios equipos para ver solo sus peticiones. Ritmo = peticiones/s de los últimos 10 s. El servidor guarda las últimas 5000;
            la PDU se reconstruye de la petición ya decodificada (sin MBAP ni CRC).
          </p>
        </section>
      </div>
    </Modal>
  );
}
