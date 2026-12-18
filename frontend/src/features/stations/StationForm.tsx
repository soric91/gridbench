import { useMemo, useState } from 'react';
import { api } from '../../api/client';
import type { Catalog, Station } from '../../api/types';
import { Badge, Button, ErrorNote, Field, NumberInput, Select, TextInput } from '../../ui/kit';
import { defaultTransport, toTransport, TransportEditor, type TransportDraft } from '../../ui/TransportEditor';

export const MEASURE_LABEL: Record<string, string> = {
  poa: 'Irradiancia',
  ghi: 'Irradiancia horizontal',
  ambient: 'T ambiente',
  module: 'T módulo',
  body: 'T sensor',
  rh: 'Humedad',
  wind: 'Viento',
};

interface Props {
  catalog: Catalog;
  existing?: Station;
  onDone: () => void;
}

/** Add / reconfigure a weather sensor: brand → model, plane of the irradiance sensor, Modbus. */
export function StationForm({ catalog, existing, onDone }: Props) {
  const sensors = catalog.sensors;
  const brands = useMemo(() => [...new Set(sensors.map((s) => s.brand))], [sensors]);
  const [specKey, setSpecKey] = useState(existing?.spec_key ?? sensors[0]?.key ?? '');
  const spec = sensors.find((s) => s.key === specKey);
  const [brand, setBrand] = useState(spec?.brand ?? brands[0] ?? '');
  const [name, setName] = useState(existing?.name ?? '');
  const [tilt, setTilt] = useState<number | null>(existing?.tilt_deg ?? null);
  const [azimuth, setAzimuth] = useState<number | null>(existing?.azimuth_deg ?? null);
  const draftFor = (key: string): TransportDraft => {
    const s = sensors.find((x) => x.key === key);
    return defaultTransport(s?.transports ?? ['rtu'], s?.default_unit_id ?? 1, s?.default_baud ?? 9600, s?.default_parity ?? 'N');
  };
  const [transport, setTransport] = useState<TransportDraft>(() => {
    const t = existing?.modbus.transport;
    return t
      ? { mode: t.mode, unit_id: t.unit_id, host: t.host, tcp_port: t.tcp_port, serial_port: t.serial_port ?? '', baudrate: t.baudrate, parity: t.parity }
      : draftFor(specKey);
  });
  const [error, setError] = useState<string | null>(null);

  const pickSpec = (key: string) => {
    setSpecKey(key);
    if (!existing) setTransport(draftFor(key));
  };
  const pickBrand = (b: string) => {
    setBrand(b);
    const first = sensors.find((s) => s.brand === b);
    if (first) pickSpec(first.key);
  };

  const save = () => {
    const body = { spec_key: specKey, name: name.trim() || null, tilt_deg: tilt, azimuth_deg: azimuth, transport: toTransport(transport) };
    const req = existing ? api.updateStation(existing.id, body) : api.addStation(body);
    void req.then(onDone).catch((e: Error) => setError(e.message));
  };
  const remove = () => {
    if (existing && window.confirm(`¿Eliminar ${existing.name}?`)) void api.deleteStation(existing.id).then(onDone);
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Marca">
          <Select value={brand} onChange={pickBrand} options={brands.map((b) => ({ value: b, label: b }))} />
        </Field>
        <Field label="Modelo">
          <Select
            value={specKey}
            onChange={pickSpec}
            options={sensors.filter((s) => s.brand === brand).map((s) => ({ value: s.key, label: `${s.model} — ${s.kind}` }))}
          />
        </Field>
      </div>

      {spec && (
        <div className="space-y-2 rounded-lg border border-slate-700/60 bg-slate-950/50 p-3 text-xs text-slate-400">
          <div className="flex flex-wrap gap-1.5">
            {spec.measures.map((m) => (
              <Badge key={m} tone={m === 'poa' || m === 'ambient' ? 'active' : 'muted'}>
                {MEASURE_LABEL[m]}
              </Badge>
            ))}
            {spec.irradiance_class && <Badge tone="neutral">{spec.irradiance_class}</Badge>}
            <Badge tone="muted">
              {spec.transports.includes('tcp')
                ? `Modbus TCP · unit id ${spec.default_unit_id}`
                : `RS-485 ${spec.default_baud} 8${spec.default_parity}1 · id ${spec.default_unit_id}`}
            </Badge>
          </div>
          <p>{spec.notes}</p>
          {spec.source && <p className="text-[11px] text-slate-500">Mapa tomado de: {spec.source}</p>}
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Nombre" hint="Vacío = marca + modelo">
          <TextInput value={name} onChange={setName} placeholder="p. ej. Piranómetro POA techo" />
        </Field>
        {spec?.measures.includes('poa') && (
          <>
            <Field label="Inclinación (°)" hint="Vacío = igual al arreglo FV · 0 = GHI horizontal">
              <NumberInput value={tilt} min={0} max={90} onChange={setTilt} />
            </Field>
            <Field label="Azimut (°)" hint="180 = mirando al sur">
              <NumberInput value={azimuth} min={0} max={359} onChange={setAzimuth} />
            </Field>
          </>
        )}
      </div>

      <div>
        <div className="mb-2 text-xs font-medium text-slate-300">Conexión Modbus</div>
        {spec && <TransportEditor offered={spec.transports} value={transport} onChange={setTransport} />}
        <p className="mt-2 text-[11px] text-slate-500">
          {spec?.key === 'huawei_emi'
            ? 'Como en campo, se lee a través del SmartLogger: unit id = dirección RS-485 de la EMI. Puedes darle el mismo puerto TCP que tus inversores Huawei con otro unit id.'
            : 'Sensor RS-485: sin puerto serie se expone como RTU-over-TCP. Varios sensores pueden compartir el mismo puerto (gateway) con unit id distintos.'}
        </p>
      </div>

      <ErrorNote message={error} />
      <div className="flex items-center justify-between gap-2">
        {existing ? (
          <Button variant="danger" onClick={remove}>
            Eliminar sensor
          </Button>
        ) : (
          <span />
        )}
        <div className="flex gap-2">
          <Button variant="subtle" onClick={onDone}>
            Cancelar
          </Button>
          <Button variant="primary" onClick={save} disabled={!spec}>
            {existing ? 'Guardar' : 'Agregar sensor'}
          </Button>
        </div>
      </div>
    </div>
  );
}
