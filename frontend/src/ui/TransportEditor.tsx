import { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { CommInfo, Transport, TransportMode } from '../api/types';
import { Field, NumberInput, Select } from './kit';

export type TransportDraft = {
  mode: TransportMode;
  unit_id: number;
  host?: string;          // listen address for TCP / RTU-over-TCP ('0.0.0.0' = all)
  tcp_port: number | null;
  serial_port: string;    // RTU on a defined serial bus; '' = RTU-over-TCP
  baudrate: number;
  parity: 'N' | 'E' | 'O';
};

export const ANY_HOST = '0.0.0.0';

export const defaultTransport = (offered: TransportMode[], unitId: number, baud = 9600,
  parity: 'N' | 'E' | 'O' = 'N'): TransportDraft => ({
  mode: offered.includes('tcp') ? 'tcp' : 'rtu',
  unit_id: unitId,
  host: ANY_HOST,
  tcp_port: null,
  serial_port: '',
  baudrate: baud,
  parity,
});

export const toTransport = (d: TransportDraft): Partial<Transport> => ({
  mode: d.mode,
  unit_id: d.unit_id,
  host: d.host || ANY_HOST,
  tcp_port: d.tcp_port && !Number.isNaN(d.tcp_port) ? d.tcp_port : null,
  serial_port: d.mode === 'rtu' && d.serial_port ? d.serial_port : null,
  baudrate: d.baudrate,
  parity: d.parity,
  stopbits: 1,
});

/** Modbus transport: modes from the datasheet; serial buses and listen IPs come from
 *  the plant's «Comunicaciones» (defined once, picked here). */
export function TransportEditor({ offered, value, onChange }: { offered: TransportMode[]; value: TransportDraft; onChange: (v: TransportDraft) => void }) {
  const [comm, setComm] = useState<CommInfo | null>(null);
  useEffect(() => {
    api.comm().then(setComm).catch(() => setComm(null));
  }, []);
  const set = (patch: Partial<TransportDraft>) => onChange({ ...value, ...patch });
  const serial = value.mode === 'rtu' && !!value.serial_port;
  const buses = comm?.serial_buses ?? [];
  const bus = buses.find((b) => b.device === value.serial_port);
  const link = value.mode === 'tcp' ? 'tcp' : serial ? 'serial' : 'rtu_tcp';

  const pickLink = (l: string) => {
    if (l === 'tcp') set({ mode: 'tcp', serial_port: '' });
    else if (l === 'rtu_tcp') set({ mode: 'rtu', serial_port: '' });
    else {
      const b = buses[0];
      set({ mode: 'rtu', serial_port: b?.device ?? '', baudrate: b?.baudrate ?? value.baudrate, parity: b?.parity ?? value.parity });
    }
  };
  const links = [
    ...(offered.includes('tcp') ? [{ value: 'tcp', label: 'Modbus TCP (red)' }] : []),
    ...(offered.includes('rtu')
      ? [
          { value: 'serial', label: 'Modbus RTU — bus serie RS-485' },
          { value: 'rtu_tcp', label: 'Modbus RTU sobre TCP (conversor/gateway)' },
        ]
      : []),
  ];
  const ipOptions = [
    { value: ANY_HOST, label: '0.0.0.0 — todas las interfaces' },
    ...(comm?.ips ?? []).filter((a) => a.iface !== 'lo').map((a) => ({ value: a.ip, label: `${a.ip}/${a.prefix} — ${a.iface}` })),
    ...(comm?.ips.some((a) => a.ip === '127.0.0.1') ? [{ value: '127.0.0.1', label: '127.0.0.1 — solo local' }] : []),
  ];
  if (value.host && !ipOptions.some((o) => o.value === value.host)) {
    ipOptions.push({ value: value.host, label: `${value.host} — ¡ya no existe en el equipo!` });
  }

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-3 gap-3">
        <Field label="Enlace" hint={offered.includes('tcp') ? 'Ficha ofrece TCP: prioridad TCP' : 'Ficha: solo RS-485 (RTU)'}>
          <Select value={link} onChange={pickLink} options={links} />
        </Field>
        <Field label="Unit ID / esclavo">
          <NumberInput value={value.unit_id} min={1} max={247} onChange={(unit_id) => set({ unit_id })} />
        </Field>
        {link !== 'serial' && (
          <Field label="Puerto TCP" hint="Vacío = asignar libre (5021+)">
            <NumberInput value={value.tcp_port} min={1} max={65535} onChange={(tcp_port) => set({ tcp_port })} />
          </Field>
        )}
      </div>

      {link !== 'serial' && (
        <Field label="IP de escucha (interfaz de red)" hint="Una IP propia por equipo permite repetir el puerto (p. ej. 502) como en planta">
          <Select value={value.host || ANY_HOST} onChange={(host) => set({ host })} options={ipOptions} />
        </Field>
      )}

      {link === 'serial' &&
        (buses.length === 0 ? (
          <p className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-2 text-[11px] text-amber-200">
            No hay buses serie definidos. Créalo en la barra superior «🔌 Comunicaciones» (puerto, velocidad, paridad) y vuelve aquí.
          </p>
        ) : (
          <div className="grid grid-cols-3 gap-3">
            <Field label="Bus serie RS-485" hint="Los equipos del mismo bus comparten la línea">
              <Select
                value={value.serial_port}
                onChange={(device) => {
                  const b = buses.find((x) => x.device === device);
                  set({ serial_port: device, baudrate: b?.baudrate ?? value.baudrate, parity: b?.parity ?? value.parity });
                }}
                options={buses.map((b) => ({ value: b.device, label: `${b.name} — ${b.device}${b.present ? '' : ' (no presente)'}` }))}
              />
            </Field>
            <Field label="Línea (del bus)">
              <span className="block py-1.5 font-mono text-sm text-slate-300">
                {bus ? `${bus.baudrate} ${bus.bytesize}${bus.parity}${bus.stopbits}` : '—'}
              </span>
            </Field>
            <Field label="Equipos en el bus">
              <span className="block py-1.5 text-sm text-slate-300">{bus?.devices ?? 0}</span>
            </Field>
          </div>
        ))}
      {link === 'rtu_tcp' && (
        <p className="text-[11px] text-slate-500">Tramas RTU con CRC sobre TCP, como un conversor RS-485/Ethernet en modo transparente.</p>
      )}
    </div>
  );
}
