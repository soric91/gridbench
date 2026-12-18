import { useMemo, useState } from 'react';
import { api } from '../../api/client';
import type { Catalog, SystemKey } from '../../api/types';
import { Button, ErrorNote, Field, Modal, NumberInput, Select, TextInput } from '../../ui/kit';
import { fmt, fmtVoltage } from '../../ui/format';
import { MeterForm } from '../meters/MeterForm';

const PROFILES = [
  { value: 'comercial', label: 'Comercial (8–18 h)' },
  { value: 'residencial', label: 'Residencial (pico nocturno)' },
  { value: 'industrial', label: 'Industrial (turnos)' },
  { value: 'constante', label: 'Constante' },
];

/** Step 1: busbar (voltage + wiring + site load). Step 2: the meter that reads it. */
export function BusWizard({ catalog, onClose }: { catalog: Catalog; onClose: () => void }) {
  const [step, setStep] = useState<1 | 2>(1);
  const [busId, setBusId] = useState<string | null>(null);
  const [name, setName] = useState('Barraje principal');
  const [voltage, setVoltage] = useState(480);
  const [system, setSystem] = useState<SystemKey>('3P4W');
  const [peak, setPeak] = useState(0);
  const [pf, setPf] = useState(0.92);
  const [profile, setProfile] = useState('comercial');
  const [error, setError] = useState<string | null>(null);

  const preset = catalog.voltage_presets.find((p) => p.v === voltage);
  const systems = useMemo(
    () => (preset ? catalog.systems.filter((s) => preset.systems.includes(s.key)) : catalog.systems),
    [preset, catalog.systems],
  );
  const vln = system === '1P2W' ? voltage : system === '1P3W' ? voltage / 2 : voltage / Math.sqrt(3);

  const pickPreset = (v: number) => {
    setVoltage(v);
    const p = catalog.voltage_presets.find((x) => x.v === v);
    if (p && !p.systems.includes(system)) setSystem(p.systems[0]);
  };

  const create = async () => {
    setError(null);
    try {
      const bus = await api.createBus({
        name, nominal_v: voltage, system,
        load: { peak_kw: peak || 0, power_factor: pf, profile, imbalance_pct: 4 },
      });
      setBusId(bus.id);
      setStep(2);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  if (step === 2 && busId) {
    return (
      <Modal title={`Medidor del barraje “${name}” — ${fmtVoltage(voltage)} ${system}`} onClose={onClose}>
        <p className="mb-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-xs text-amber-100">
          Barraje creado (desenergizado). Configura ahora el medidor que leerá su energía; solo se listan los modelos que
          miden un sistema {system}.
        </p>
        <MeterForm catalog={catalog} busId={busId} busVoltage={voltage} busSystem={system} onDone={onClose} onSkip={onClose} />
      </Modal>
    );
  }

  return (
    <Modal title="Nuevo barraje (torre de energía)" onClose={onClose}>
      <div className="space-y-5">
        <Field label="Nombre">
          <TextInput value={name} onChange={setName} />
        </Field>

        <div>
          <div className="mb-1.5 text-xs font-medium text-slate-300">Nivel de tensión</div>
          <div className="flex flex-wrap gap-2">
            {catalog.voltage_presets.map((p) => (
              <button
                key={p.v}
                type="button"
                onClick={() => pickPreset(p.v)}
                className={`rounded-lg border px-3 py-2 text-left text-xs ${
                  voltage === p.v ? 'border-amber-400 bg-amber-500/10 text-amber-100' : 'border-slate-700 text-slate-300 hover:border-slate-500'
                }`}
              >
                <div className="font-semibold tabular-nums">{fmtVoltage(p.v)}</div>
                <div className="text-[11px] text-slate-500">{p.label}</div>
              </button>
            ))}
          </div>
          <div className="mt-3 grid grid-cols-2 gap-3">
            <Field label="Tensión del sistema (V)" hint="L-L en trifásico y split-phase; F-N en monofásico bifilar">
              <NumberInput value={voltage} min={50} max={36000} onChange={setVoltage} />
            </Field>
            <Field label="Conexión" hint={`Tensión F-N resultante: ${fmt(vln, 1)} V`}>
              <Select value={system} onChange={setSystem} options={systems.map((s) => ({ value: s.key, label: s.label }))} />
            </Field>
          </div>
          {voltage > 1000 && (
            <p className="mt-2 text-[11px] text-slate-400">
              Media tensión: cada inversor se conecta mediante un transformador elevador automático dimensionado para él.
            </p>
          )}
        </div>

        <div>
          <div className="mb-1.5 text-xs font-medium text-slate-300">Carga del sitio (para ver importación / exportación)</div>
          <div className="grid grid-cols-3 gap-3">
            <Field label="Pico (kW)" hint="0 = sin carga">
              <NumberInput value={peak} min={0} step={5} onChange={setPeak} />
            </Field>
            <Field label="Factor de potencia">
              <NumberInput value={pf} min={0.5} max={1} step={0.01} onChange={setPf} />
            </Field>
            <Field label="Perfil diario">
              <Select value={profile} onChange={setProfile} options={PROFILES} />
            </Field>
          </div>
        </div>

        <ErrorNote message={error} />
        <div className="flex justify-end gap-2">
          <Button variant="subtle" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" onClick={() => void create()} disabled={!name || !voltage || Number.isNaN(voltage)}>
            Crear y configurar medidor →
          </Button>
        </div>
      </div>
    </Modal>
  );
}
