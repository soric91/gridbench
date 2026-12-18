import { useEffect, useMemo, useState } from 'react';
import { api } from '../../api/client';
import type { Bus, Catalog, Mppt, Site } from '../../api/types';
import { Badge, Button, ErrorNote, Field, Modal, NumberInput, Select, TextInput } from '../../ui/kit';
import { fmtVoltage } from '../../ui/format';
import { defaultTransport, toTransport, TransportEditor, type TransportDraft } from '../../ui/TransportEditor';
import { MpptEditor } from './MpptEditor';

interface Props {
  catalog: Catalog;
  buses: Bus[];
  site: Site;
  defaultBusId?: string;
  onClose: () => void;
}

/** Add N identical inverters of any brand in parallel on one busbar. */
export function InverterForm({ catalog, buses: allBuses, site, defaultBusId, onClose }: Props) {
  // inverters connect only to LV busbars (MV goes through a transformer)
  const buses = allBuses.filter((b) => b.nominal_v <= 1000);
  const brands = useMemo(() => [...new Set(catalog.inverters.map((i) => i.brand))], [catalog.inverters]);
  const [brand, setBrand] = useState(brands[0] ?? '');
  const models = catalog.inverters.filter((i) => i.brand === brand);
  const [specKey, setSpecKey] = useState(models[0]?.key ?? '');
  const spec = catalog.inverters.find((i) => i.key === specKey);
  const [busId, setBusId] = useState(buses.some((b) => b.id === defaultBusId) ? defaultBusId! : buses[0]?.id ?? '');
  const bus = buses.find((b) => b.id === busId);
  const [count, setCount] = useState(1);
  const [sharePort, setSharePort] = useState(false);
  const [name, setName] = useState('');
  const [mppts, setMppts] = useState<Mppt[]>([]);
  const [transport, setTransport] = useState<TransportDraft>(() => defaultTransport(spec?.transports ?? ['tcp'], spec?.default_unit_id ?? 1));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const suggest = (moduleKey?: string) => {
    if (!specKey) return;
    api.design(specKey, moduleKey).then(setMppts).catch((e: Error) => setError(e.message));
  };

  useEffect(() => {
    const s = catalog.inverters.find((i) => i.key === specKey);
    if (!s) return;
    setTransport(defaultTransport(s.transports, s.default_unit_id));
    suggest(mppts[0]?.module_key);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [specKey]);

  const pickBrand = (b: string) => {
    setBrand(b);
    const first = catalog.inverters.find((i) => i.brand === b);
    if (first) setSpecKey(first.key);
  };

  const fit = spec && bus ? wiringHint(spec.ac_phases, spec.ac_nominal_v, bus) : null;

  const submit = async () => {
    if (!spec || !bus) return;
    setBusy(true);
    setError(null);
    try {
      await api.addInverters({
        spec_key: spec.key,
        bus_id: bus.id,
        count,
        name: name.trim() || null,
        mppts,
        transport: toTransport(transport),
        share_port: sharePort,
      });
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="Agregar inversores" onClose={onClose} wide>
      {buses.length === 0 ? (
        <ErrorNote message="Primero crea un barraje: los inversores se conectan en paralelo a un barraje." />
      ) : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Field label="Marca">
              <Select value={brand} onChange={pickBrand} options={brands.map((b) => ({ value: b, label: b }))} />
            </Field>
            <div className="md:col-span-2">
              <Field label="Modelo" hint={spec?.notes}>
                <Select
                  value={specKey}
                  onChange={setSpecKey}
                  options={models.map((m) => ({ value: m.key, label: `${m.model} — ${m.rated_kw} kW ${m.ac_phases === 1 ? '1F' : '3F'} ${m.ac_nominal_v} V` }))}
                />
              </Field>
            </div>
            <Field label="Barraje">
              <Select value={busId} onChange={setBusId} options={buses.map((b) => ({ value: b.id, label: `${b.name} (${fmtVoltage(b.nominal_v)} ${b.system})` }))} />
            </Field>
            <Field label="Cantidad en paralelo" hint="Unit id consecutivos">
              <NumberInput value={count} min={1} max={50} onChange={setCount} />
            </Field>
          </div>

          {spec && (
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge>{spec.rated_kw} kW nominal</Badge>
              <Badge tone="muted">{spec.mppt_count} MPPT × {spec.strings_per_mppt} strings</Badge>
              <Badge tone="muted">η máx {(spec.eta_max * 100).toFixed(1)} %</Badge>
              <Badge tone="muted">Modbus vía {spec.tcp_via}</Badge>
              {fit && <Badge tone={fit.tone}>{fit.text}</Badge>}
            </div>
          )}

          <Field label="Nombre base (opcional)" hint="Vacío = marca + modelo; con varios se numeran #1, #2…">
            <TextInput value={name} onChange={setName} placeholder="p. ej. INV techo bodega" />
          </Field>

          {spec && mppts.length > 0 && (
            <div className="rounded-lg border border-slate-700/60 p-3">
              <div className="mb-2 text-xs font-medium text-slate-300">Generador FV por MPPT</div>
              <MpptEditor spec={spec} site={site} modules={catalog.modules} value={mppts} onChange={setMppts} onSuggest={suggest} />
            </div>
          )}

          <div className="rounded-lg border border-slate-700/60 p-3">
            <div className="mb-2 text-xs font-medium text-slate-300">Conexión Modbus</div>
            {spec && <TransportEditor offered={spec.transports} value={transport} onChange={setTransport} />}
            {count > 1 && <BatchPlan draft={transport} count={count} sharePort={sharePort} onSharePort={setSharePort} />}
          </div>

          <ErrorNote message={error} />
          <div className="flex justify-end gap-2">
            <Button variant="subtle" onClick={onClose}>
              Cancelar
            </Button>
            <Button variant="primary" disabled={!spec || !bus || busy || !(count >= 1)} onClick={() => void submit()}>
              Agregar {count > 1 ? `${count} inversores` : 'inversor'}
            </Button>
          </div>
        </div>
      )}
    </Modal>
  );
}

function wiringHint(phases: number, acV: number, bus: Bus): { tone: 'neutral' | 'warning' | 'alarm'; text: string } {
  if (bus.nominal_v > 1000) return { tone: 'neutral', text: `MT: transformador ${fmtVoltage(bus.nominal_v)}/${acV} V automático` };
  const three = bus.system === '3P3W' || bus.system === '3P4W';
  if (phases === 3 && !three) return { tone: 'alarm', text: 'Inversor trifásico en barraje monofásico: quedará en falla' };
  const vln = bus.system === '1P2W' ? bus.nominal_v : bus.system === '1P3W' ? bus.nominal_v / 2 : bus.nominal_v / Math.sqrt(3);
  const candidates = phases === 3 ? [bus.nominal_v] : [vln, bus.nominal_v];
  const best = candidates.reduce((a, b) => (Math.abs(b - acV) < Math.abs(a - acV) ? b : a));
  if (Math.abs(best - acV) / acV > 0.12) return { tone: 'warning', text: `Tensión AC ${acV} V ≠ barraje (${Math.round(best)} V): falla de red` };
  return { tone: 'neutral', text: `Conexión directa ${Math.round(best)} V` };
}

/** How a batch of N inverters is laid out on Modbus: preview of each one's port + unit id. */
function BatchPlan({ draft, count, sharePort, onSharePort }: { draft: TransportDraft; count: number; sharePort: boolean; onSharePort: (v: boolean) => void }) {
  const serial = draft.mode === 'rtu' && Boolean(draft.serial_port);
  const port = draft.tcp_port && !Number.isNaN(draft.tcp_port) ? draft.tcp_port : null;
  const rows = Array.from({ length: Math.min(count, 6) }, (_, k) => {
    const id = draft.unit_id + k;
    if (serial) return `${draft.serial_port} id ${id}`;
    if (sharePort) return `puerto ${port ?? 'auto'} id ${id}`;
    return `puerto ${port ? port + k : 'auto'} id ${id}`;
  });
  return (
    <div className="mt-3 space-y-2 border-t border-slate-800 pt-3 text-[11px] text-slate-400">
      {!serial && (
        <div className="flex flex-wrap gap-4">
          <label className="flex items-center gap-1.5">
            <input type="radio" checked={!sharePort} onChange={() => onSharePort(false)} />
            Un puerto TCP por inversor (puertos consecutivos)
          </label>
          <label className="flex items-center gap-1.5">
            <input type="radio" checked={sharePort} onChange={() => onSharePort(true)} />
            Mismo puerto para todos (gateway / datalogger), distinto unit id
          </label>
        </div>
      )}
      <div>
        Quedarán: {rows.join(' · ')}
        {count > rows.length ? ' …' : ''} <span className="text-slate-600">(ids/puertos ocupados se saltan)</span>
      </div>
    </div>
  );
}
