import { useMemo, useState } from 'react';
import { api } from '../../api/client';
import type { Catalog, Meter, SystemKey } from '../../api/types';
import { Badge, Button, ErrorNote, Field, NumberInput, Select, TextInput } from '../../ui/kit';
import { fmt } from '../../ui/format';
import { defaultTransport, toTransport, TransportEditor, type TransportDraft } from '../../ui/TransportEditor';

const CT_PRIMARIES = [5, 10, 15, 20, 25, 30, 40, 50, 60, 75, 100, 150, 200, 250, 300, 400, 500, 600, 800, 1000, 1200, 1500, 2000, 2500, 3000, 4000];

interface Props {
  catalog: Catalog;
  busId: string;
  busVoltage: number;
  busSystem: SystemKey;
  existing?: Meter;
  onDone: () => void;
  onSkip?: () => void;
}

export function MeterForm({ catalog, busId, busVoltage, busSystem, existing, onDone, onSkip }: Props) {
  const compatible = useMemo(() => catalog.meters.filter((m) => m.systems.includes(busSystem)), [catalog.meters, busSystem]);
  const hidden = catalog.meters.filter((m) => !m.systems.includes(busSystem));
  const [specKey, setSpecKey] = useState(existing?.spec.key ?? compatible[0]?.key ?? '');
  const spec = catalog.meters.find((m) => m.key === specKey);
  const [name, setName] = useState(existing?.name ?? 'Medidor frontera');
  const [expectedKva, setExpectedKva] = useState(100);
  const [ctP, setCtP] = useState(existing?.config.ct_primary_a ?? 5);
  const [ctS, setCtS] = useState(existing?.config.ct_secondary_a ?? 5);
  const vln = busSystem === '1P2W' ? busVoltage : busSystem === '1P3W' ? busVoltage / 2 : busVoltage / Math.sqrt(3);
  const needsPt = !!spec && vln > spec.max_direct_v_ln * 1.1;
  const [ptP, setPtP] = useState(existing?.config.pt_primary_v ?? (needsPt ? busVoltage : 1));
  const [ptS, setPtS] = useState(existing?.config.pt_secondary_v ?? (needsPt ? 120 : 1));
  const [transport, setTransport] = useState<TransportDraft>(() =>
    existing
      ? {
          mode: existing.config.transport.mode,
          unit_id: existing.config.transport.unit_id,
          tcp_port: existing.config.transport.tcp_port,
          serial_port: existing.config.transport.serial_port ?? '',
          baudrate: existing.config.transport.baudrate,
          parity: existing.config.transport.parity,
        }
      : defaultTransport(spec?.transports ?? ['rtu'], spec?.default_unit_id ?? 1, spec?.default_baud, spec?.default_parity),
  );
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const phases = busSystem.startsWith('3') ? 3 : 1;
  const expectedA = (expectedKva * 1000) / (phases === 3 ? Math.sqrt(3) * busVoltage : busVoltage);
  const suggestedCt = CT_PRIMARIES.find((c) => c >= expectedA * 1.25) ?? 4000;
  const directOk = !!spec && expectedA <= spec.max_direct_a;

  const chooseSpec = (key: string) => {
    setSpecKey(key);
    const s = catalog.meters.find((m) => m.key === key);
    if (!s) return;
    setTransport(defaultTransport(s.transports, s.default_unit_id, s.default_baud, s.default_parity));
    if (vln > s.max_direct_v_ln * 1.1 && s.supports_pt) {
      setPtP(busVoltage);
      setPtS(120);
    } else {
      setPtP(1);
      setPtS(1);
    }
  };

  const submit = async () => {
    if (!spec) return;
    setBusy(true);
    setError(null);
    const body = {
      name, spec_key: spec.key, transport: toTransport(transport),
      ct_primary_a: ctP, ct_secondary_a: ctS, pt_primary_v: ptP, pt_secondary_v: ptS,
    };
    try {
      if (existing) await api.updateMeter(existing.id, body);
      else await api.addMeter(busId, body);
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  if (!compatible.length) {
    return <ErrorNote message={`Ningún medidor del catálogo mide sistemas ${busSystem}.`} />;
  }

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Modelo de medidor" hint={spec?.notes}>
          <Select value={specKey} onChange={chooseSpec} options={compatible.map((m) => ({ value: m.key, label: `${m.brand} ${m.model}` }))} />
        </Field>
        <Field label="Nombre">
          <TextInput value={name} onChange={setName} />
        </Field>
      </div>

      {hidden.length > 0 && (
        <p className="text-[11px] text-slate-500">
          No miden {busSystem}: {hidden.map((m) => `${m.brand} ${m.model} (${m.systems.join(', ')})`).join(' · ')}
        </p>
      )}

      {spec && (
        <div className="flex flex-wrap gap-1.5">
          {spec.transports.map((t) => (
            <Badge key={t}>{t === 'tcp' ? 'Modbus TCP' : 'Modbus RTU (RS-485)'}</Badge>
          ))}
          <Badge tone="muted">
            Entrada directa ≤ {spec.max_direct_v_ln} V F-N / {spec.max_direct_a} A
          </Badge>
          <Badge tone="muted">{spec.supports_ct ? 'Admite TC' : 'Sin TC'}</Badge>
          <Badge tone="muted">{spec.supports_pt ? 'Admite TP' : 'Sin TP'}</Badge>
        </div>
      )}

      <div className="rounded-lg border border-slate-700/60 p-3">
        <div className="mb-2 text-xs font-medium text-slate-300">Transformadores de medida</div>
        <div className="grid grid-cols-3 gap-3">
          <Field label="Potencia máx. esperada (kVA)" hint={`≈ ${fmt(expectedA, 0)} A por fase`}>
            <NumberInput value={expectedKva} min={1} onChange={setExpectedKva} />
          </Field>
          <Field label="TC primario (A)" hint={directOk && ctP === ctS ? 'Conexión directa válida' : `Sugerido: ${suggestedCt}/${ctS} A`}>
            <NumberInput value={ctP} min={1} onChange={setCtP} disabled={!spec?.supports_ct} />
          </Field>
          <Field label="TC secundario (A)">
            <Select value={String(ctS)} onChange={(v) => setCtS(Number(v))} options={[{ value: '5', label: '5 A' }, { value: '1', label: '1 A' }]} />
          </Field>
          <Field label="TP primario (V)" hint={needsPt ? `Obligatorio: ${fmt(vln, 0)} V F-N supera la entrada directa` : '1/1 = conexión directa'}>
            <NumberInput value={ptP} min={1} onChange={setPtP} disabled={!spec?.supports_pt} />
          </Field>
          <Field label="TP secundario (V)">
            <NumberInput value={ptS} min={1} onChange={setPtS} disabled={!spec?.supports_pt} />
          </Field>
          <div className="flex items-end">
            {!directOk && ctP === ctS && spec?.supports_ct && (
              <Button variant="subtle" onClick={() => setCtP(suggestedCt)}>
                Usar TC {suggestedCt}/{ctS}
              </Button>
            )}
          </div>
        </div>
      </div>

      <div className="rounded-lg border border-slate-700/60 p-3">
        <div className="mb-2 text-xs font-medium text-slate-300">Conexión Modbus</div>
        {spec && <TransportEditor offered={spec.transports} value={transport} onChange={setTransport} />}
      </div>

      <ErrorNote message={error} />
      <div className="flex justify-end gap-2">
        {onSkip && (
          <Button variant="subtle" onClick={onSkip}>
            Omitir por ahora
          </Button>
        )}
        <Button variant="primary" disabled={!spec || busy} onClick={() => void submit()}>
          {existing ? 'Guardar medidor' : 'Crear medidor'}
        </Button>
      </div>
    </div>
  );
}
