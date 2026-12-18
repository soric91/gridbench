import { useState } from 'react';
import { api } from '../../api/client';
import type { Catalog } from '../../api/types';
import { Badge, Button, ErrorNote, Field, NumberInput, Select, TextInput } from '../../ui/kit';
import { fmt } from '../../ui/format';
import { defaultTransport, toTransport, TransportEditor, type TransportDraft } from '../../ui/TransportEditor';

interface Props {
  catalog: Catalog;
  busId: string;
  busVoltage: number;
  onDone: () => void;
}

/** Add a BESS container to a busbar: datasheet model, optional energy/power override, SOC/SOH, Modbus. */
export function BatteryForm({ catalog, busId, busVoltage, onDone }: Props) {
  const [specKey, setSpecKey] = useState(catalog.batteries[0]?.key ?? '');
  const spec = catalog.batteries.find((s) => s.key === specKey);
  const [name, setName] = useState('');
  const [energy, setEnergy] = useState<number | null>(null);
  const [power, setPower] = useState<number | null>(null);
  const [soc, setSoc] = useState(50);
  const [soh, setSoh] = useState(98);
  const [transport, setTransport] = useState<TransportDraft>(defaultTransport(spec?.transports ?? ['tcp'], spec?.default_unit_id ?? 1));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const choose = (key: string) => {
    setSpecKey(key);
    const s = catalog.batteries.find((x) => x.key === key);
    if (s) setTransport(defaultTransport(s.transports, s.default_unit_id));
    setEnergy(null);
    setPower(null);
  };
  const submit = () => {
    if (!spec) return;
    setBusy(true);
    setError(null);
    api
      .addBattery({
        spec_key: spec.key, bus_id: busId, name: name || null, energy_kwh: energy, power_kw: power,
        soc_pct: soc, soh_pct: soh, transport: toTransport(transport),
      })
      .then(onDone)
      .catch((e: Error) => {
        setError(e.message);
        setBusy(false);
      });
  };
  const mismatch = spec && Math.abs(busVoltage - spec.ac_nominal_v) / spec.ac_nominal_v > 0.15;

  return (
    <div className="space-y-4">
      <p className="rounded-lg border border-slate-700/60 bg-slate-950/50 p-3 text-xs text-slate-400">
        BESS de gran escala (LFP) acoplado en AC por su PCS. Convención: P + descarga (entrega al barraje), P − carga (el medidor lo ve como consumo).
        Un interruptor “Alimentador BESS” opcional aísla todas las baterías del barraje.
      </p>
      <Field label="Modelo">
        <Select value={specKey} onChange={choose} options={catalog.batteries.map((s) => ({ value: s.key, label: `${s.brand} ${s.model} — ${fmt(s.energy_kwh, 0)} kWh / ${fmt(s.power_kw, 0)} kW` }))} />
      </Field>
      {spec && (
        <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
          <Badge tone="neutral">{spec.chemistry}</Badge>
          <Badge tone="neutral">PCS {fmt(spec.ac_nominal_v, 0)} V</Badge>
          <Badge tone="neutral">η ida y vuelta {fmt(spec.eta_roundtrip * 100, 0)} %</Badge>
          <Badge tone="neutral">{spec.profile}</Badge>
          {spec.illustrative && <Badge tone="warning" title={spec.notes}>mapa ilustrativo — VERIFICAR con el manual</Badge>}
          {mismatch && <Badge tone="warning">PCS {fmt(spec.ac_nominal_v, 0)} V ≠ barraje {fmt(busVoltage, 0)} V (se asume transformador)</Badge>}
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Nombre"><TextInput value={name} onChange={setName} placeholder={spec?.model ?? ''} /></Field>
        <Field label="SOC inicial (%)"><NumberInput value={soc} min={0} max={100} onChange={setSoc} /></Field>
        <Field label="Energía nominal (kWh)" hint={`Ficha: ${fmt(spec?.energy_kwh, 0)} kWh`}>
          <NumberInput value={energy ?? spec?.energy_kwh ?? null} min={1} onChange={setEnergy} />
        </Field>
        <Field label="Potencia carga/descarga (kW)" hint={`Ficha: ${fmt(spec?.power_kw, 0)} kW`}>
          <NumberInput value={power ?? spec?.power_kw ?? null} min={1} onChange={setPower} />
        </Field>
        <Field label="SOH (%)"><NumberInput value={soh} min={50} max={100} onChange={setSoh} /></Field>
      </div>
      <div>
        <div className="mb-2 text-xs font-medium text-slate-300">Modbus</div>
        <TransportEditor offered={spec?.transports ?? ['tcp']} value={transport} onChange={setTransport} />
      </div>
      <ErrorNote message={error} />
      <div className="flex justify-end gap-2">
        <Button variant="subtle" onClick={onDone}>Cancelar</Button>
        <Button variant="primary" onClick={submit} disabled={busy || !spec || Number.isNaN(soc)}>Agregar batería</Button>
      </div>
    </div>
  );
}
