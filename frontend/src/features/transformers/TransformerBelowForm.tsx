import { useState } from 'react';
import { api } from '../../api/client';
import type { Bus, Catalog } from '../../api/types';
import { Button, ErrorNote, Field, NumberInput, Select, TextInput, Toggle } from '../../ui/kit';
import { defaultTransport, toTransport, TransportEditor, type TransportDraft } from '../../ui/TransportEditor';

/** MV busbar → transformer → new LV busbar at a voltage offered by the datasheet. */
export function TransformerBelowForm({ mv, catalog, onDone }: { mv: Bus; catalog: Catalog; onDone: () => void }) {
  const specs = (catalog.transformers ?? []).filter((s) => s.hv_options_v.some((v) => Math.abs(v - mv.nominal_v) <= v * 0.01));
  const [specKey, setSpecKey] = useState(specs[0]?.key ?? '');
  const spec = specs.find((s) => s.key === specKey);
  const [kva, setKva] = useState(spec?.ratings_kva[0] ?? 630);
  const [lvV, setLvV] = useState(spec?.lv_options_v[0] ?? 460);
  const [lvSystem, setLvSystem] = useState<'3P4W' | '3P3W'>('3P4W');
  const [name, setName] = useState('');
  const [tap, setTap] = useState(0);
  const [z, setZ] = useState<number | null>(null);
  const [withMonitor, setWithMonitor] = useState(false);
  const [monT, setMonT] = useState<TransportDraft>(defaultTransport(['rtu'], 1, 19200, 'E'));
  const [error, setError] = useState<string | null>(null);

  const pick = (key: string) => {
    const s = specs.find((x) => x.key === key);
    setSpecKey(key);
    if (!s) return;
    if (!s.ratings_kva.includes(kva)) setKva(s.ratings_kva[0]);
    if (!s.lv_options_v.includes(lvV)) setLvV(s.lv_options_v[0]);
    setTap(Math.min(s.taps_max, Math.max(s.taps_min, tap)));
  };
  const taps = spec ? Array.from({ length: spec.taps_max - spec.taps_min + 1 }, (_, i) => spec.taps_min + i) : [0];
  const save = () =>
    void api
      .addTransformerBelow(mv.id, {
        spec_key: specKey, name: name.trim() || null, kva, lv_v: lvV, lv_system: lvSystem, lv_name: null,
        tap, z_pct: z && z > 0 ? z : null, monitor_transport: withMonitor ? toTransport(monT) : null, monitor_mode: 'safe',
      })
      .then(onDone)
      .catch((e: Error) => setError(e.message));

  if (specs.length === 0) {
    return <p className="text-xs text-amber-300">Ningún transformador del catálogo tiene primario de {mv.nominal_v} V.</p>;
  }
  return (
    <div className="space-y-4 text-xs">
      <p className="text-slate-400">
        Primario: <b className="text-slate-200">{mv.name}</b> ({mv.nominal_v} V). Al agregar se crea el barraje de baja tensión con la tensión que elijas;
        ahí van los inversores, baterías y totalizadores.
      </p>
      <Field label="Transformador (según ficha técnica)">
        <Select value={specKey} onChange={pick} options={specs.map((s) => ({ value: s.key, label: `${s.brand} — ${s.model}` }))} />
      </Field>
      {spec && <p className="text-[11px] text-slate-500">{spec.kind} · {spec.vector_group} · {spec.notes}</p>}
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Potencia (kVA)">
          <Select value={String(kva)} onChange={(v) => setKva(Number(v))} options={(spec?.ratings_kva ?? []).map((k) => ({ value: String(k), label: `${k} kVA` }))} />
        </Field>
        <Field label="Tensión de operación BT" hint="Según ficha; elige la de tus inversores">
          <Select value={String(lvV)} onChange={(v) => setLvV(Number(v))} options={(spec?.lv_options_v ?? []).map((v) => ({ value: String(v), label: `${v} V` }))} />
        </Field>
        <Field label="Sistema BT">
          <Select value={lvSystem} onChange={setLvSystem} options={[{ value: '3P4W', label: 'Trifásico 4 hilos (con neutro)' }, { value: '3P3W', label: 'Trifásico 3 hilos' }]} />
        </Field>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Nombre">
          <TextInput value={name} onChange={setName} placeholder={`Trafo ${kva} kVA`} />
        </Field>
        <Field label="Tap AT (× 2,5 %)">
          <Select value={String(tap)} onChange={(v) => setTap(Number(v))} options={taps.map((t) => ({ value: String(t), label: t > 0 ? `+${t}` : String(t) }))} />
        </Field>
        <Field label="Z % de placa" hint="Vacío = mínimo IEC 60076-5">
          <NumberInput value={z} step={0.1} min={0} max={20} onChange={(v) => setZ(Number.isNaN(v) ? null : v)} />
        </Field>
      </div>
      <div className="space-y-2 rounded-lg border border-slate-800 p-3">
        <div className="flex items-center gap-2">
          <Toggle checked={withMonitor} onChange={setWithMonitor} label="Monitor térmico" />
          <span className="text-slate-300">Monitor térmico Tecsystem NT935 AD (Modbus RTU)</span>
        </div>
        {withMonitor && <TransportEditor offered={['rtu']} value={monT} onChange={setMonT} />}
      </div>
      <ErrorNote message={error} />
      <div className="flex justify-end">
        <Button variant="primary" onClick={save} disabled={!spec}>Agregar transformador y barraje BT</Button>
      </div>
    </div>
  );
}
