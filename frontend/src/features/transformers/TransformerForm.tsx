import { useState } from 'react';
import { api } from '../../api/client';
import type { Bus, Catalog, Transformer } from '../../api/types';
import { Button, ErrorNote, Field, NumberInput, Select, TextInput, Toggle } from '../../ui/kit';
import { defaultTransport, toTransport, TransportEditor, type TransportDraft } from '../../ui/TransportEditor';

interface Props {
  catalog: Catalog;
  buses: Bus[];
  existing?: Transformer;
  onDone: () => void;
}

/** Datasheet-driven: kVA, voltages and taps only from the chosen reference. */
export function TransformerForm({ catalog, buses, existing, onDone }: Props) {
  const specs = catalog.transformers ?? [];
  const [specKey, setSpecKey] = useState(existing?.spec.key ?? specs[0]?.key ?? '');
  const spec = specs.find((s) => s.key === specKey);
  const [kva, setKva] = useState(existing?.kva ?? spec?.ratings_kva[0] ?? 630);
  const [name, setName] = useState(existing?.name ?? '');
  const mv = buses.filter((b) => b.nominal_v > 1000);
  const lv = buses.filter((b) => b.nominal_v <= 1000);
  const [hv, setHv] = useState(existing?.hv_bus_id ?? mv[0]?.id ?? '');
  const [lo, setLo] = useState(existing?.lv_bus_id ?? lv[0]?.id ?? '');
  const [tap, setTap] = useState(existing?.tap ?? 0);
  const [z, setZ] = useState<number | null>(existing?.z_from_nameplate ? existing.z_pct : null);
  const [error, setError] = useState<string | null>(null);
  const [withMonitor, setWithMonitor] = useState(!!existing?.monitor);
  const [monTransport, setMonTransport] = useState<TransportDraft>(() => {
    const t = existing?.monitor?.modbus.transport;
    return t
      ? { mode: 'rtu', unit_id: t.unit_id, host: t.host, tcp_port: t.tcp_port ?? null, serial_port: t.serial_port ?? '', baudrate: t.baudrate, parity: t.parity }
      : defaultTransport(['rtu'], 1, 19200, 'E');
  });

  const pick = (key: string) => {
    const s = specs.find((x) => x.key === key);
    setSpecKey(key);
    if (s && !s.ratings_kva.includes(kva)) setKva(s.ratings_kva[0]);
    if (s) setTap(Math.min(s.taps_max, Math.max(s.taps_min, tap)));
  };
  const taps = spec ? Array.from({ length: spec.taps_max - spec.taps_min + 1 }, (_, i) => spec.taps_min + i) : [0];
  const busOpts = (list: Bus[]) => list.map((b) => ({ value: b.id, label: `${b.name} — ${b.nominal_v} V` }));

  const save = () => {
    const body = {
      spec_key: specKey, name: name.trim() || null, kva, hv_bus_id: hv, lv_bus_id: lo, tap, z_pct: z && z > 0 ? z : null,
      monitor_transport: withMonitor ? toTransport(monTransport) : null,
      monitor_settings: withMonitor ? existing?.monitor?.settings ?? null : null,
      monitor_mode: existing?.monitor?.mode ?? 'safe',
    };
    const req = existing ? api.updateTransformer(existing.id, body) : api.addTransformer(body);
    void req.then(onDone).catch((e: Error) => setError(e.message));
  };
  const remove = () => {
    if (existing && window.confirm(`¿Eliminar ${existing.name}? El barraje de BT queda sin alimentación propia.`)) {
      void api.deleteTransformer(existing.id).then(onDone);
    }
  };

  return (
    <div className="space-y-4 text-xs">
      <Field label="Transformador (según ficha técnica)">
        <Select value={specKey} onChange={pick} options={specs.map((s) => ({ value: s.key, label: `${s.brand} — ${s.model}` }))} />
      </Field>
      {spec && (
        <div className="space-y-1 rounded-lg border border-slate-800 p-3 text-[11px] text-slate-400">
          <p>
            {spec.kind} · {spec.vector_group} · AT {spec.hv_options_v.join(' / ')} V · BT {spec.lv_options_v.join(' / ')} V · taps {spec.taps_min}…+
            {spec.taps_max} × 2,5 %
          </p>
          <p>{spec.notes}</p>
          <p className="text-slate-600">Fuente: {spec.source}. Sin comunicación propia (monitoreo térmico aparte).</p>
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Nombre">
          <TextInput value={name} onChange={setName} placeholder={`Trafo ${kva} kVA`} />
        </Field>
        <Field label="Potencia (kVA)">
          <Select value={String(kva)} onChange={(v) => setKva(Number(v))} options={(spec?.ratings_kva ?? []).map((k) => ({ value: String(k), label: `${k} kVA` }))} />
        </Field>
        <Field label="Tap AT (× 2,5 %)" hint="+ sube vueltas en AT: baja la tensión en BT">
          <Select value={String(tap)} onChange={(v) => setTap(Number(v))} options={taps.map((t) => ({ value: String(t), label: t > 0 ? `+${t}` : String(t) }))} />
        </Field>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Barraje AT (MT)">
          <Select value={hv} onChange={setHv} options={busOpts(mv)} />
        </Field>
        <Field label="Barraje BT">
          <Select value={lo} onChange={setLo} options={busOpts(lv)} />
        </Field>
        <Field label="Z % de placa" hint="Vacío = mínimo IEC 60076-5 (4/5/6 %)">
          <NumberInput value={z} step={0.1} min={0} max={20} onChange={(v) => setZ(Number.isNaN(v) ? null : v)} />
        </Field>
      </div>
      {(mv.length === 0 || lv.length === 0) && (
        <p className="text-amber-300">Necesitas un barraje de MT (p. ej. 13 200 V trifásico) y uno de BT con la tensión de la ficha.</p>
      )}
      <div className="space-y-2 rounded-lg border border-slate-800 p-3">
        <div className="flex items-center gap-2">
          <Toggle checked={withMonitor} onChange={setWithMonitor} label="Monitor térmico" />
          <span className="text-slate-300">Monitor térmico Tecsystem NT935 AD (4 × Pt100, Modbus RTU RS-485)</span>
        </div>
        <p className="text-[11px] text-slate-500">
          Ficha 1MN0102: solo Modbus RTU (FC03/FC16), por defecto dirección 1, 19 200 baudios, paridad par. Alarma 90 °C, disparo 119 °C,
          ventilador 70/60 °C. Es para transformadores secos; en uno de aceite es un montaje de prueba. Arranca en modo automático seguro.
        </p>
        {withMonitor && <TransportEditor offered={['rtu']} value={monTransport} onChange={setMonTransport} />}
      </div>
      <ErrorNote message={error} />
      <div className="flex justify-between">
        {existing ? <Button variant="danger" onClick={remove}>Eliminar</Button> : <span />}
        <Button variant="primary" onClick={save} disabled={!spec || !hv || !lo}>
          {existing ? 'Guardar' : 'Agregar'}
        </Button>
      </div>
    </div>
  );
}
