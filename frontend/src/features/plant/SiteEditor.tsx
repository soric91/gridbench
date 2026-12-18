import { useState } from 'react';
import { api } from '../../api/client';
import type { Site } from '../../api/types';
import { Button, ErrorNote, Field, Modal, NumberInput, TextInput } from '../../ui/kit';

type NumKey = Exclude<keyof Site, 'key' | 'name'>;

const FIELDS: { key: NumKey; label: string; step: number; hint?: string }[] = [
  { key: 'latitude', label: 'Latitud (°)', step: 0.001 },
  { key: 'longitude', label: 'Longitud (°)', step: 0.001 },
  { key: 'altitude_m', label: 'Altitud (m)', step: 10, hint: 'Más altura = más irradiancia' },
  { key: 'utc_offset_h', label: 'Huso horario (h)', step: 0.5 },
  { key: 'temp_min_c', label: 'Temp. mínima típica (°C)', step: 0.5 },
  { key: 'temp_max_c', label: 'Temp. máxima típica (°C)', step: 0.5 },
  { key: 'cloudiness', label: 'Nubosidad (0–1)', step: 0.05, hint: '0 desierto, 1 cubierto' },
  { key: 'turbidity', label: 'Turbidez Linke (2–7)', step: 0.1, hint: 'Bruma, polvo, humedad' },
  { key: 'albedo', label: 'Albedo', step: 0.05 },
  { key: 'grid_freq_hz', label: 'Frecuencia de red (Hz)', step: 10 },
  { key: 'grid_voltage_band_pct', label: 'Variación de tensión (± %)', step: 0.5, hint: 'Red urbana ~3 %, rural débil 6–8 %' },
  { key: 'grid_freq_sigma_hz', label: 'Variación de frecuencia σ (Hz)', step: 0.005 },
];

export function SiteEditor({ site, onClose }: { site: Site; onClose: () => void }) {
  const [draft, setDraft] = useState<Site>(site);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    try {
      await api.setSite({ ...draft, key: draft.key.startsWith('custom') ? draft.key : `custom_${draft.key}` });
      onClose();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <Modal title="Sitio de simulación — ubicación y rangos" onClose={onClose}>
      <p className="mb-4 text-xs text-slate-400">
        Todos los valores simulados salen de estos rangos: el sol se calcula con la ubicación y la hora, la temperatura
        recorre el rango diario, las nubes siguen la nubosidad del clima y la red deriva dentro de su banda.
      </p>
      <div className="mb-3">
        <Field label="Nombre">
          <TextInput value={draft.name} onChange={(name) => setDraft({ ...draft, name })} />
        </Field>
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {FIELDS.map((f) => (
          <Field key={f.key} label={f.label} hint={f.hint}>
            <NumberInput value={draft[f.key]} step={f.step} onChange={(v) => setDraft({ ...draft, [f.key]: v })} />
          </Field>
        ))}
      </div>
      <div className="mt-4 space-y-3">
        <ErrorNote message={error} />
        <div className="flex justify-end gap-2">
          <Button variant="subtle" onClick={onClose}>
            Cancelar
          </Button>
          <Button variant="primary" onClick={() => void save()}>
            Aplicar sitio
          </Button>
        </div>
      </div>
    </Modal>
  );
}
