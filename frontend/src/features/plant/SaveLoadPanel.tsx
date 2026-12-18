import { useState, type ReactNode } from 'react';
import { api, exportPlant } from '../../api/client';
import type { PlantState } from '../../api/types';
import { Button, ErrorNote, Field, Modal, TextInput, Toggle } from '../../ui/kit';

const MIN_PWD = 8;
const LABELS: Record<string, string> = {
  buses: 'barrajes', inverters: 'inversores', meters: 'medidores', batteries: 'baterías', transformers: 'transformadores',
  breakers: 'interruptores', consumers: 'consumos', stations: 'estaciones', remote_io: 'E/S remotas', serial_buses: 'buses serie',
};
const pwdCls =
  'w-full rounded-lg border border-slate-600 bg-slate-950/60 px-2.5 py-1.5 text-sm text-slate-100 placeholder:text-slate-600 focus:border-amber-400 focus:outline-none';

function Password({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <input type="password" autoComplete="new-password" className={pwdCls} value={value} onChange={(e) => onChange(e.target.value)} />;
}

function Box({ title, hint, children }: { title: string; hint: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-3 rounded-xl border border-slate-700/60 bg-slate-950/30 p-4">
      <div>
        <h3 className="text-sm font-semibold text-slate-100">{title}</h3>
        <p className="mt-0.5 text-[11px] leading-snug text-slate-500">{hint}</p>
      </div>
      {children}
    </section>
  );
}

const fmtBytes = (n: number) => (n < 1024 ? `${n} B` : `${(n / 1024).toFixed(1)} KB`);

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

/** Save the whole plant to an encrypted, compressed .gbsim file, or load one (replaces the plant). */
export function SaveLoadPanel({ state, onClose }: { state: PlantState | null; onClose: () => void }) {
  const [name, setName] = useState('');
  const [pwd, setPwd] = useState('');
  const [pwd2, setPwd2] = useState('');
  const [withClock, setWithClock] = useState(true);
  const [saved, setSaved] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [loadPwd, setLoadPwd] = useState('');
  const [loaded, setLoaded] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [keepSite, setKeepSite] = useState(true);
  const [cleared, setCleared] = useState(false);

  const pwdOk = pwd.length >= MIN_PWD && pwd === pwd2;
  const save = async () => {
    setBusy(true);
    setError(null);
    setSaved(null);
    try {
      const { blob, filename } = await exportPlant({ password: pwd, name, include_clock: withClock });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
      setSaved(`${filename} — ${fmtBytes(blob.size)}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const load = async () => {
    if (!file) return;
    if (!window.confirm('Cargar el archivo reemplaza la planta actual (equipos, puertos Modbus y configuración). ¿Continuar?')) return;
    setBusy(true);
    setError(null);
    setLoaded(null);
    try {
      const r = await api.importPlant(loadPwd, toBase64(await file.arrayBuffer()));
      const parts = Object.entries(r.summary).filter(([, n]) => n > 0).map(([k, n]) => `${n} ${LABELS[k] ?? k}`);
      setLoaded(`${r.name || file.name} (guardado ${r.saved_at.replace('T', ' ')}): ${parts.join(', ') || 'planta vacía'}`);
      setLoadPwd('');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const reset = async () => {
    if (!window.confirm('Se borran todos los barrajes, equipos, consumos y buses serie de la planta actual. Si no la guardaste, se pierde. ¿Limpiar todo?')) return;
    setBusy(true);
    setError(null);
    try {
      await api.resetPlant(keepSite);
      setCleared(true);
      setSaved(null);
      setLoaded(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const counts = state
    ? `${state.buses.length} barrajes, ${state.inverters.length} inversores, ${state.meters.length} medidores, ${(state.consumers ?? []).length} consumos`
    : '';

  return (
    <Modal title="Guardar / cargar planta" onClose={onClose} wide>
      <div className="space-y-4">
        <p className="rounded-lg border border-slate-700/60 bg-slate-950/50 p-3 text-xs text-slate-400">
          Archivo <b className="text-slate-200">.gbsim</b>: toda la planta (barrajes, inversores con sus mandos, medidores, interruptores,
          transformadores, BESS con su SOC, consumos, comunicaciones, sitio y clima). Comprimido con LZMA2 (pocos KB) y cifrado
          AES-256-GCM con llave derivada de tu contraseña (scrypt): sin la contraseña no se puede leer y cualquier alteración se detecta.
          Comparte el archivo y la contraseña por canales distintos.
        </p>

        <Box title="Guardar planta actual" hint={counts}>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Nombre"><TextInput value={name} onChange={setName} placeholder="Ej. Dos inversores Huawei" /></Field>
            <Field label="Contraseña" hint={`Mínimo ${MIN_PWD} caracteres. No se guarda: si la olvidas, el archivo no se recupera.`}>
              <Password value={pwd} onChange={setPwd} />
            </Field>
            <Field label="Repetir contraseña" hint={pwd2 && pwd !== pwd2 ? 'No coinciden' : undefined}>
              <Password value={pwd2} onChange={setPwd2} />
            </Field>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2 text-xs text-slate-300">
              <Toggle checked={withClock} onChange={setWithClock} label="Incluir hora simulada" />
              <span>Incluir hora simulada (al cargar sigue desde el mismo instante)</span>
            </div>
            <Button variant="primary" onClick={() => void save()} disabled={!pwdOk || busy}>Descargar .gbsim</Button>
          </div>
          {saved && <p className="text-xs text-emerald-300">Guardado: {saved}</p>}
        </Box>

        <Box
          title="Cargar planta desde archivo"
          hint="Reemplaza la planta en ejecución. Los puertos e IP de los equipos deben existir en este equipo; si no se puede iniciar, se restaura la planta anterior."
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Archivo .gbsim">
              <input
                type="file"
                accept=".gbsim,application/octet-stream"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="w-full min-w-0 text-xs text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-800 file:px-3 file:py-1.5 file:text-slate-200 hover:file:bg-slate-700"
              />
            </Field>
            <Field label="Contraseña"><Password value={loadPwd} onChange={setLoadPwd} /></Field>
          </div>
          <div className="flex justify-end">
            <Button variant="primary" onClick={() => void load()} disabled={!file || !loadPwd || busy}>Cargar planta</Button>
          </div>
          {loaded && <p className="text-xs text-emerald-300">Cargada: {loaded}</p>}
        </Box>

        <Box title="Planta nueva (limpiar todo)" hint="Deja la simulación vacía para armar otra cosa. Guarda antes la planta actual si quieres conservarla: después la recuperas cargando su archivo.">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2 text-xs text-slate-300">
              <Toggle checked={keepSite} onChange={setKeepSite} label="Conservar sitio y clima" />
              <span>Conservar sitio, clima y velocidad</span>
            </div>
            <Button variant="danger" onClick={() => void reset()} disabled={busy}>Limpiar todo</Button>
          </div>
          {cleared && <p className="text-xs text-emerald-300">Planta vacía lista. Crea un barraje para empezar.</p>}
        </Box>

        <ErrorNote message={error} />
      </div>
    </Modal>
  );
}
