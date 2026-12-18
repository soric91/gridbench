import { useEffect, useState } from 'react';
import { api, type SerialBusBody } from '../../api/client';
import type { CommInfo, SerialBus } from '../../api/types';
import { Badge, Button, ErrorNote, Field, Modal, Select, TextInput } from '../../ui/kit';

const EMPTY: SerialBusBody = { name: 'RS-485 A', device: '', baudrate: 19200, parity: 'E', stopbits: 1, bytesize: 8 };

/** Plant communication resources: serial buses (RTU) and host IPs (TCP), picked by devices. */
export function CommPanel({ onClose }: { onClose: () => void }) {
  const [comm, setComm] = useState<CommInfo | null>(null);
  const [edit, setEdit] = useState<{ id?: string; body: SerialBusBody } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => void api.comm().then(setComm).catch((e: Error) => setError(e.message));
  useEffect(load, []);

  const save = () => {
    if (!edit) return;
    const req = edit.id ? api.updateSerialBus(edit.id, edit.body) : api.addSerialBus(edit.body);
    void req.then(() => { setEdit(null); setError(null); load(); }).catch((e: Error) => setError(e.message));
  };
  const remove = (b: SerialBus) => void api.deleteSerialBus(b.id).then(load).catch((e: Error) => setError(e.message));
  const set = (patch: Partial<SerialBusBody>) => edit && setEdit({ ...edit, body: { ...edit.body, ...patch } });

  return (
    <Modal title="Comunicaciones de la planta" onClose={onClose} wide>
      <div className="grid gap-5 text-xs lg:grid-cols-2">
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-100">Buses serie RS-485 (Modbus RTU)</h3>
            <Button variant="subtle" onClick={() => setEdit({ body: { ...EMPTY, device: comm?.serial_detected[0] ?? '' } })}>+ Bus serie</Button>
          </div>
          <p className="text-[11px] text-slate-500">
            Defínelo una vez: puerto, velocidad y paridad. Al agregar un equipo RTU eliges el bus y toma su línea; todos los esclavos del bus quedan iguales.
          </p>
          {(comm?.serial_buses ?? []).map((b) => (
            <div key={b.id} className="flex items-center gap-2 rounded-lg border border-slate-800 p-2">
              <div className="flex-1">
                <div className="text-slate-100">{b.name} <span className="font-mono text-slate-400">{b.device}</span></div>
                <div className="font-mono text-[11px] text-slate-500">{b.baudrate} {b.bytesize}{b.parity}{b.stopbits} · {b.devices} equipo(s)</div>
              </div>
              {b.present ? <Badge tone="active">presente</Badge> : <Badge tone="alarm">no presente</Badge>}
              <Button variant="subtle" onClick={() => setEdit({ id: b.id, body: { name: b.name, device: b.device, baudrate: b.baudrate, parity: b.parity, stopbits: b.stopbits, bytesize: b.bytesize } })}>Editar</Button>
              <Button variant="danger" disabled={b.devices > 0} onClick={() => remove(b)}>Borrar</Button>
            </div>
          ))}
          {comm && comm.serial_buses.length === 0 && <p className="text-slate-500">Sin buses serie.</p>}
          {edit && (
            <div className="space-y-3 rounded-lg border border-amber-500/40 p-3">
              <div className="grid grid-cols-2 gap-3">
                <Field label="Nombre"><TextInput value={edit.body.name} onChange={(name) => set({ name })} /></Field>
                <Field label="Puerto" hint="Detectados en el contenedor">
                  <input
                    list="gridbench-serial-detected"
                    className="w-full rounded-lg border border-slate-600 bg-slate-950/60 px-2.5 py-1.5 text-sm text-slate-100 focus:border-amber-400 focus:outline-none"
                    value={edit.body.device}
                    placeholder="/dev/ttyUSB0"
                    onChange={(e) => set({ device: e.target.value.trim() })}
                  />
                  <datalist id="gridbench-serial-detected">
                    {(comm?.serial_detected ?? []).map((d) => <option key={d} value={d} />)}
                  </datalist>
                </Field>
                <Field label="Velocidad">
                  <Select value={String(edit.body.baudrate)} onChange={(v) => set({ baudrate: Number(v) })} options={(comm?.bauds ?? [9600, 19200]).map((b) => ({ value: String(b), label: `${b} bit/s` }))} />
                </Field>
                <Field label="Paridad / stop">
                  <Select
                    value={`${edit.body.parity}${edit.body.stopbits}`}
                    onChange={(v) => set({ parity: v[0] as 'N' | 'E' | 'O', stopbits: Number(v[1]) })}
                    options={[
                      { value: 'E1', label: 'Par, 1 stop (8E1 — estándar Modbus)' },
                      { value: 'O1', label: 'Impar, 1 stop (8O1)' },
                      { value: 'N2', label: 'Ninguna, 2 stop (8N2)' },
                      { value: 'N1', label: 'Ninguna, 1 stop (8N1)' },
                    ]}
                  />
                </Field>
              </div>
              <div className="flex justify-end gap-2">
                <Button variant="subtle" onClick={() => setEdit(null)}>Cancelar</Button>
                <Button variant="primary" onClick={save} disabled={!edit.body.device}>{edit.id ? 'Guardar' : 'Agregar'}</Button>
              </div>
            </div>
          )}
          <p className="text-[11px] text-slate-500">
            En Docker el puerto debe estar mapeado en <code className="text-slate-300">docker-compose.yml</code> → <code className="text-slate-300">devices: - /dev/ttyUSB0:/dev/ttyUSB0</code> y reiniciar el contenedor.
          </p>
        </section>

        <section className="space-y-2">
          <h3 className="text-sm font-semibold text-slate-100">Interfaces de red (Modbus TCP)</h3>
          <p className="text-[11px] text-slate-500">
            El contenedor usa la red del host: cada IP de aquí se puede elegir como IP de escucha de un equipo. Con una IP por equipo puedes repetir el puerto 502.
          </p>
          <table className="w-full font-mono text-[11px]">
            <thead className="text-slate-500"><tr><th className="text-left">Interfaz</th><th className="text-left">IP</th></tr></thead>
            <tbody>
              {(comm?.ips ?? []).map((a) => (
                <tr key={a.ip} className="border-t border-slate-900 text-slate-300"><td className="py-0.5">{a.iface}</td><td>{a.ip}/{a.prefix}</td></tr>
              ))}
            </tbody>
          </table>
          <div className="rounded-lg border border-slate-800 bg-slate-950 p-2 text-[11px] text-slate-400">
            <p className="mb-1 text-slate-300">Crear un segmento para los equipos (en el host, con sudo):</p>
            <pre className="whitespace-pre-wrap font-mono">{`cd simuladores/scripts
# red aislada solo en este PC
sudo ./net-segment.sh dummy gridbench0 10.50.0.1/24
sudo ./net-segment.sh range gridbench0 10.50.0.0/24 10 19
# o IPs extra en la LAN (eno1), visibles para el SCADA externo
sudo ./net-segment.sh alias eno1 192.168.1.240/24`}</pre>
            <p className="mt-1">Luego pulsa «Actualizar»: las IPs nuevas aparecen al elegir la IP de escucha.</p>
          </div>
          <Button variant="subtle" onClick={load}>Actualizar</Button>
        </section>
      </div>
      <ErrorNote message={error} />
    </Modal>
  );
}
