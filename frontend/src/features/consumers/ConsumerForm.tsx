import { useEffect, useState, type ReactNode } from 'react';
import { api } from '../../api/client';
import type { Consumer, ConsumerConfig, ConsumerPreset, ConsumerKind, ConsumerPhase, MotorGroup, ReactiveWindow, Starter } from '../../api/types';
import { Button, ErrorNote, Field, NumberInput, Select, TextInput } from '../../ui/kit';
import { fmt } from '../../ui/format';
import { QuadrantDial } from './QuadrantDial';

interface Props {
  busId: string;
  busName: string;
  phases: number;
  existing?: Consumer;
  onDone: () => void;
}

const EMPTY: Omit<ConsumerConfig, 'bus_id'> = {
  name: '', kind: 'residencial', phase: '3P', min_kw: 0.3, max_kw: 4, peak_kw: 6, pf_general: 0.97,
  variation_s: 30, variability_pct: 10, motors: [], windows: [], enabled: true,
  capacitors: { mode: 'off', kvar: 0, steps: 4, target_pf: 0.97, step_delay_s: 30 },
};
const NEW_MOTOR: MotorGroup = {
  name: 'Motor', count: 1, kw: 7.5, pf_full: 0.85, efficiency: 0.92, load_min_pct: 50, load_max_pct: 85,
  starter: 'dol', on_s: 600, off_s: 300, start: '06:00', end: '22:00',
};
const NEW_WINDOW: ReactiveWindow = { kind: 'inductive', start: '08:00', end: '12:00', kvar_min: 0, kvar_max: 10, change_s: 60 };

/** Same linear scaling as the backend: the template's maximum demand becomes `kw`. */
function scalePreset(p: ConsumerPreset, kw: number): Partial<ConsumerConfig> {
  const f = kw > 0 ? kw / p.ref_kw : 1;
  const r = (v: number) => Math.round(v * f * 1000) / 1000;
  const c = structuredClone(p.cfg);
  if (c.min_kw !== undefined) c.min_kw = r(c.min_kw);
  if (c.max_kw !== undefined) c.max_kw = r(c.max_kw);
  if (c.peak_kw !== undefined) c.peak_kw = r(c.peak_kw);
  c.motors = (c.motors ?? []).map((m) => ({ ...NEW_MOTOR, ...m, kw: Math.max(0.05, r(m.kw)) }));
  if (c.capacitors) c.capacitors = { ...EMPTY.capacitors, ...c.capacitors, kvar: r(c.capacitors.kvar ?? 0) };
  c.windows = (c.windows ?? []).map((w) => ({ ...NEW_WINDOW, ...w, kvar_min: r(w.kvar_min), kvar_max: r(w.kvar_max) }));
  return c;
}
const STARTERS: { value: Starter; label: string }[] = [
  { value: 'dol', label: 'Directo (≈6×In, cos φ 0,3)' },
  { value: 'soft', label: 'Arrancador suave (≈3×In)' },
  { value: 'vfd', label: 'Variador VFD (sin pico, FP 0,95)' },
];
const timeCls = 'w-full rounded-lg border border-slate-600 bg-slate-950/60 px-2.5 py-1.5 text-sm text-slate-100 tabular-nums focus:border-amber-400 focus:outline-none';

function Section({ title, hint, children, action }: { title: string; hint?: ReactNode; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="space-y-3 rounded-xl border border-slate-700/60 bg-slate-950/30 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-100">{title}</h3>
          {hint && <p className="mt-0.5 text-[11px] leading-snug text-slate-500">{hint}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

function Time({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <input type="time" className={timeCls} value={value} onChange={(e) => onChange(e.target.value)} />;
}

/** Full-page-style panel to configure a non-Modbus consumer: operating range, demand cap, how
 *  often it varies, motors (inductive), capacitor bank (capacitive) and timed reactive windows. */
export function ConsumerForm({ busId, busName, phases, existing, onDone }: Props) {
  const [d, setD] = useState<Omit<ConsumerConfig, 'bus_id'>>(() => {
    if (!existing) return EMPTY;
    const { bus_id: _b, ...cfg } = existing;
    return cfg;
  });
  const [presets, setPresets] = useState<Record<string, ConsumerPreset>>({});
  const [mode, setMode] = useState<'quick' | 'manual'>(existing ? 'manual' : 'quick');
  const [pick, setPick] = useState('residencia_resistiva');
  const [kw, setKw] = useState<number>(4);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.consumerPresets().then(setPresets).catch(() => setPresets({}));
  }, []);

  const set = <K extends keyof typeof d>(k: K, v: (typeof d)[K]) => setD((x) => ({ ...x, [k]: v }));
  const setMotor = (i: number, patch: Partial<MotorGroup>) =>
    set('motors', d.motors.map((m, k) => (k === i ? { ...m, ...patch } : m)));
  const setWindow = (i: number, patch: Partial<ReactiveWindow>) =>
    set('windows', d.windows.map((w, k) => (k === i ? { ...w, ...patch } : w)));
  const choose = (key: string) => {
    setPick(key);
    if (presets[key]) setKw(presets[key].ref_kw);
  };
  const customize = () => {
    const p = presets[pick];
    if (!p) return;
    setD((x) => ({ ...EMPTY, ...scalePreset(p, kw), name: x.name || p.label, phase: x.phase } as typeof d));
    setMode('manual');
  };
  const groups = Object.entries(presets).reduce<Record<string, [string, ConsumerPreset][]>>((acc, e) => {
    (acc[e[1].group] ??= []).push(e);
    return acc;
  }, {});

  const motorKw = d.motors.reduce((a, m) => a + m.count * m.kw, 0);
  const submit = () => {
    setBusy(true);
    setError(null);
    const body = { ...d, bus_id: busId, name: d.name || 'Consumo' };
    const quick = { preset: pick, power_kw: kw, bus_id: busId, phase: d.phase, ...(d.name ? { name: d.name } : {}) };
    (existing ? api.updateConsumer(existing.id, body) : mode === 'quick' ? api.addConsumer(quick) : api.addConsumer(body))
      .then(onDone)
      .catch((e: Error) => {
        setError(e.message);
        setBusy(false);
      });
  };
  const phaseOpts: { value: ConsumerPhase; label: string }[] = [
    { value: '3P', label: phases > 1 ? 'Todas las fases (equilibrado)' : 'Monofásico' },
    ...(phases > 1 ? (['A', 'B', 'C'] as ConsumerPhase[]).slice(0, phases).map((f) => ({ value: f, label: `Solo fase ${f}` })) : []),
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-4 rounded-xl border border-slate-700/60 bg-slate-950/50 p-4">
        <QuadrantDial p={existing?.p_kw} q={existing?.q_kvar} size={128} />
        <div className="min-w-0 flex-1 space-y-1.5 text-xs text-slate-400">
          <p>
            Consumo eléctrico en <b className="text-slate-200">{busName}</b>, <b className="text-slate-200">sin Modbus</b>: solo toma P y Q del barraje y
            se refleja en interruptores, transformador y medidores.
          </p>
          <p>
            Cuadrantes IEC 62053-23 (tensión como referencia, vistos desde la carga): <b className="text-amber-300">I</b> = importa P con Q inductiva
            (motores, FP en atraso) · <b className="text-amber-300">IV</b> = importa P con Q capacitiva (condensadores sobrecompensando, cables,
            fuentes conmutadas — FP en adelanto). II y III aparecen en el medidor de frontera cuando la FV exporta.
          </p>
          <p>Prioridad: la generación del mismo barraje alimenta primero este consumo; solo el faltante viene de la red.</p>
        </div>
      </div>

      {!existing && (
        <div role="tablist" className="inline-flex rounded-lg border border-slate-700 p-0.5">
          {([['quick', 'Plantilla — solo potencia'], ['manual', 'Manual — configurar todo']] as const).map(([k, label]) => (
            <button key={k} role="tab" aria-selected={mode === k} type="button" onClick={() => setMode(k)}
              className={`rounded-md px-3 py-1.5 text-xs transition-colors ${mode === k ? 'bg-amber-500/90 text-slate-950 font-semibold' : 'text-slate-300 hover:bg-slate-800'}`}>
              {label}
            </button>
          ))}
        </div>
      )}

      {mode === 'quick' && !existing && (
        <>
          {Object.entries(groups).map(([group, items]) => (
            <Section key={group} title={group}>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {items.map(([key, p]) => (
                  <button key={key} type="button" onClick={() => choose(key)}
                    className={`min-w-0 rounded-lg border p-3 text-left transition-colors ${pick === key ? 'border-amber-400 bg-amber-500/10' : 'border-slate-700 hover:border-slate-500'}`}>
                    <span className="block text-sm font-medium text-slate-100">{p.label}</span>
                    <span className="mt-1 block text-[11px] leading-snug text-slate-400">{p.desc}</span>
                    <span className="mt-1 block text-[11px] text-slate-500">Referencia {fmt(p.ref_kw, 1)} kW</span>
                  </button>
                ))}
              </div>
            </Section>
          ))}
          <Section title="Potencia a simular" hint="Demanda máxima. Rango, tope, motores, condensadores y reactiva de la plantilla se escalan a esta potencia; FP y horarios se mantienen.">
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="Potencia máxima kW"><NumberInput value={kw} step={0.5} min={0.1} onChange={setKw} /></Field>
              <Field label="Nombre"><TextInput value={d.name} onChange={(v) => set('name', v)} placeholder={presets[pick]?.label ?? 'Consumo'} /></Field>
              <Field label="Conexión"><Select<ConsumerPhase> value={d.phase} onChange={(v) => set('phase', v)} options={phaseOpts} /></Field>
            </div>
            <div className="flex justify-end">
              <Button variant="subtle" onClick={customize} disabled={!presets[pick]}>Personalizar en modo manual →</Button>
            </div>
          </Section>
        </>
      )}

      {mode === 'manual' && (
      <>
      <Section title="General">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Nombre"><TextInput value={d.name} onChange={(v) => set('name', v)} placeholder="Casa 1, Planta norte…" /></Field>
          <Field label="Perfil diario" hint="Forma horaria entre el mínimo y el máximo">
            <Select<ConsumerKind> value={d.kind} onChange={(v) => set('kind', v)} options={[
              { value: 'residencial', label: 'Residencial (pico noche)' },
              { value: 'comercial', label: 'Comercial (horario de oficina)' },
              { value: 'industrial', label: 'Industrial (turnos)' },
              { value: 'constante', label: 'Constante' },
            ]} />
          </Field>
          <Field label="Conexión"><Select<ConsumerPhase> value={d.phase} onChange={(v) => set('phase', v)} options={phaseOpts} /></Field>
        </div>
      </Section>

      <Section title="Rango de operación y tope" hint="Carga general (iluminación, tomas, electrónica). El tope recorta la carga general para no pasar la demanda máxima.">
        <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Field label="Mínimo kW"><NumberInput value={d.min_kw} step={0.1} min={0} onChange={(v) => set('min_kw', v)} /></Field>
          <Field label="Máximo kW"><NumberInput value={d.max_kw} step={0.1} min={0} onChange={(v) => set('max_kw', v)} /></Field>
          <Field label="Tope demanda kW"><NumberInput value={d.peak_kw} step={0.5} min={0.1} onChange={(v) => set('peak_kw', v)} /></Field>
          <Field label="FP carga general"><NumberInput value={d.pf_general} step={0.01} min={0.7} max={1} onChange={(v) => set('pf_general', v)} /></Field>
          <Field label="Cambia cada (s)"><NumberInput value={d.variation_s} step={5} min={1} onChange={(v) => set('variation_s', v)} /></Field>
          <Field label="Variabilidad %"><NumberInput value={d.variability_pct} step={1} min={0} max={60} onChange={(v) => set('variability_pct', v)} /></Field>
        </div>
        {motorKw > 0 && (
          <p className="text-[11px] text-slate-500">
            Motores instalados: {fmt(motorKw, 1)} kW en eje. Tope total ≥ máximo general + motores para no recortar en hora pico.
          </p>
        )}
      </Section>

      <Section
        title={`Motores de inducción (${d.motors.length})`}
        hint="Generan reactiva inductiva (cuadrante I). FP cae con poca carga: 0,17 en vacío · 0,55 al 25 % · 0,73 al 50 % · 0,80 al 75 % · nominal al 100 %."
        action={<Button variant="subtle" onClick={() => set('motors', [...d.motors, { ...NEW_MOTOR, name: `Motor ${d.motors.length + 1}` }])} disabled={d.motors.length >= 10}>+ Motor</Button>}
      >
        {d.motors.length === 0 && <p className="text-xs text-slate-500">Sin motores.</p>}
        {d.motors.map((m, i) => (
          <div key={i} className="space-y-3 rounded-lg border border-slate-700/60 p-3">
            <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
              <Field label="Nombre"><TextInput value={m.name} onChange={(v) => setMotor(i, { name: v })} /></Field>
              <Field label="Cantidad"><NumberInput value={m.count} min={1} max={50} onChange={(v) => setMotor(i, { count: v })} /></Field>
              <Field label="kW c/u (eje)"><NumberInput value={m.kw} step={0.25} min={0.1} onChange={(v) => setMotor(i, { kw: v })} /></Field>
              <Field label="FP nominal"><NumberInput value={m.pf_full} step={0.01} min={0.6} max={0.95} onChange={(v) => setMotor(i, { pf_full: v })} /></Field>
              <Field label="Eficiencia"><NumberInput value={m.efficiency} step={0.01} min={0.7} max={0.98} onChange={(v) => setMotor(i, { efficiency: v })} /></Field>
              <Field label="Arranque"><Select<Starter> value={m.starter} onChange={(v) => setMotor(i, { starter: v })} options={STARTERS} /></Field>
            </div>
            <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
              <Field label="Carga mín %"><NumberInput value={m.load_min_pct} min={0} max={110} onChange={(v) => setMotor(i, { load_min_pct: v })} /></Field>
              <Field label="Carga máx %"><NumberInput value={m.load_max_pct} min={0} max={110} onChange={(v) => setMotor(i, { load_max_pct: v })} /></Field>
              <Field label="Encendido (s)"><NumberInput value={m.on_s} step={30} min={5} onChange={(v) => setMotor(i, { on_s: v })} /></Field>
              <Field label="Apagado (s)" hint="0 = continuo"><NumberInput value={m.off_s} step={30} min={0} onChange={(v) => setMotor(i, { off_s: v })} /></Field>
              <Field label="Desde"><Time value={m.start} onChange={(v) => setMotor(i, { start: v })} /></Field>
              <Field label="Hasta" hint="Igual a desde = 24 h"><Time value={m.end} onChange={(v) => setMotor(i, { end: v })} /></Field>
            </div>
            <div className="flex justify-end">
              <Button variant="danger" onClick={() => set('motors', d.motors.filter((_, k) => k !== i))}>Quitar</Button>
            </div>
          </div>
        ))}
      </Section>

      <Section title="Banco de condensadores" hint="Compensa la inductiva. Q ∝ V². Fijo o con tanto en exceso para la carga: sobrecompensa y pasa a capacitivo (cuadrante IV). Automático: regulador por pasos hacia el FP objetivo.">
        <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
          <Field label="Modo">
            <Select value={d.capacitors.mode} onChange={(v) => set('capacitors', { ...d.capacitors, mode: v })} options={[
              { value: 'off', label: 'Sin banco' }, { value: 'fixed', label: 'Fijo (siempre conectado)' }, { value: 'auto', label: 'Automático (regulador)' },
            ]} />
          </Field>
          <Field label="kvar total"><NumberInput value={d.capacitors.kvar} step={5} min={0} disabled={d.capacitors.mode === 'off'} onChange={(v) => set('capacitors', { ...d.capacitors, kvar: v })} /></Field>
          <Field label="Pasos"><NumberInput value={d.capacitors.steps} min={1} max={12} disabled={d.capacitors.mode === 'off'} onChange={(v) => set('capacitors', { ...d.capacitors, steps: v })} /></Field>
          <Field label="FP objetivo"><NumberInput value={d.capacitors.target_pf} step={0.01} min={0.85} max={1} disabled={d.capacitors.mode !== 'auto'} onChange={(v) => set('capacitors', { ...d.capacitors, target_pf: v })} /></Field>
          <Field label="Retardo paso (s)"><NumberInput value={d.capacitors.step_delay_s} min={1} max={600} disabled={d.capacitors.mode !== 'auto'} onChange={(v) => set('capacitors', { ...d.capacitors, step_delay_s: v })} /></Field>
        </div>
      </Section>

      <Section
        title={`Ventanas de reactiva (${d.windows.length})`}
        hint="Franjas horarias con reactiva extra en un rango, que cambia aleatoriamente cada N s. Inductiva: soldadoras, hornos de inducción (cuadrante I). Capacitiva: cables largos en vacío, UPS, drivers LED de noche (cuadrante IV)."
        action={<Button variant="subtle" onClick={() => set('windows', [...d.windows, { ...NEW_WINDOW }])} disabled={d.windows.length >= 10}>+ Ventana</Button>}
      >
        {d.windows.length === 0 && <p className="text-xs text-slate-500">Sin ventanas.</p>}
        {d.windows.map((w, i) => (
          <div key={i} className="grid items-end gap-3 rounded-lg border border-slate-700/60 p-3 sm:grid-cols-3 lg:grid-cols-7">
            <Field label="Tipo">
              <Select value={w.kind} onChange={(v) => setWindow(i, { kind: v })} options={[
                { value: 'inductive', label: 'Inductiva (I)' }, { value: 'capacitive', label: 'Capacitiva (IV)' },
              ]} />
            </Field>
            <Field label="Desde"><Time value={w.start} onChange={(v) => setWindow(i, { start: v })} /></Field>
            <Field label="Hasta"><Time value={w.end} onChange={(v) => setWindow(i, { end: v })} /></Field>
            <Field label="kvar mín"><NumberInput value={w.kvar_min} step={0.5} min={0} onChange={(v) => setWindow(i, { kvar_min: v })} /></Field>
            <Field label="kvar máx"><NumberInput value={w.kvar_max} step={0.5} min={0} onChange={(v) => setWindow(i, { kvar_max: v })} /></Field>
            <Field label="Cambia cada (s)"><NumberInput value={w.change_s} min={1} max={3600} onChange={(v) => setWindow(i, { change_s: v })} /></Field>
            <Button variant="danger" onClick={() => set('windows', d.windows.filter((_, k) => k !== i))}>Quitar</Button>
          </div>
        ))}
      </Section>

      </>
      )}

      <ErrorNote message={error} />
      <div className="flex justify-end gap-2">
        <Button onClick={onDone}>Cancelar</Button>
        <Button variant="primary" onClick={submit} disabled={busy}>{existing ? 'Guardar' : 'Agregar consumo'}</Button>
      </div>
    </div>
  );
}
