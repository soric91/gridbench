import { TransformerBelowForm } from '../transformers/TransformerBelowForm';
import { OutOfServiceBadge, ServiceButton } from '../../ui/ServiceButton';
import { useState } from 'react';
import { api } from '../../api/client';
import type { Battery, Breaker, BreakerRole, Bus, Catalog, Consumer, Inverter, Meter } from '../../api/types';
import { ConsumerCard } from '../consumers/ConsumerCard';
import { ConsumerForm } from '../consumers/ConsumerForm';
import { Badge, Button, Card, CardHeader, Modal, NumberInput, SectionTitle, Toggle } from '../../ui/kit';
import { fmt, fmtPower, fmtVoltage, PHASES, SYSTEM_SHORT } from '../../ui/format';
import { BatteryCard } from '../batteries/BatteryCard';
import { BatteryForm } from '../batteries/BatteryForm';
import { BreakerCard } from '../breakers/BreakerCard';
import { BreakerForm } from '../breakers/BreakerForm';
import { InverterCard } from '../inverters/InverterCard';
import { MeterCard } from '../meters/MeterCard';
import { MeterDetail } from '../meters/MeterDetail';
import { MeterForm } from '../meters/MeterForm';
import { RegisterViewer } from '../registers/RegisterViewer';

interface Props {
  bus: Bus;
  meters: Meter[];
  inverters: Inverter[];
  breakers: Breaker[];
  batteries: Battery[];
  consumers: Consumer[];
  catalog: Catalog;
  onAddInverter: (busId: string) => void;
  onOpenInverter: (id: string, modbus?: boolean) => void;
}

/** One power tower: busbar state, fault injection, its meter(s) and the inverters in parallel. */
export function BusCard({ bus, meters, inverters, breakers, batteries, consumers, catalog, onAddInverter, onOpenInverter }: Props) {
  const [meterEdit, setMeterEdit] = useState<Meter | 'new' | null>(null);
  const [meterOpen, setMeterOpen] = useState<string | null>(null);
  const [regs, setRegs] = useState<{ id: string; name: string } | null>(null);
  const [brkEdit, setBrkEdit] = useState<{ role: BreakerRole; existing?: Breaker } | null>(null);
  const incoming = breakers.find((b) => b.role === 'incoming');
  const totalizer = breakers.find((b) => b.role === 'pv_totalizer');
  const bessFeeder = breakers.find((b) => b.role === 'bess_feeder');
  const trafoFeeder = breakers.find((b) => b.role === 'trafo_feeder');
  const [trafoAdd, setTrafoAdd] = useState(false);
  // MV busbar: line → meters → breakers → transformer. Inverters/BESS only on the LV side.
  const mv = bus.nominal_v > 1000;
  const [batAdd, setBatAdd] = useState(false);
  const [consEdit, setConsEdit] = useState<Consumer | 'new' | null>(null);
  const openMeter = meters.find((m) => m.id === meterOpen) ?? null;
  const [faultsOpen, setFaultsOpen] = useState(false);
  const g = bus.grid;
  const n = g ? g.v_ln.length : 1;

  const remove = () => {
    if (window.confirm(`¿Eliminar el barraje “${bus.name}” con ${meters.length} medidor(es), ${inverters.length} inversor(es) y ${batteries.length} batería(s)?`)) {
      void api.deleteBus(bus.id);
    }
  };

  return (
    <Card className={`@container ${bus.energized ? '' : 'opacity-95'}`}>
      <CardHeader
        title={
          <span className="flex items-center gap-2">
            {bus.name}
            <Badge tone="neutral">
              {fmtVoltage(bus.nominal_v)} · {SYSTEM_SHORT[bus.system] ?? bus.system}
            </Badge>
            {bus.fed_by && <Badge tone="neutral">Alimentado por transformador</Badge>}
            {!bus.fed_by && !bus.energized && <Badge tone="alarm">Sin energía</Badge>}
            {bus.fed_by && !bus.live && <Badge tone="alarm">Sin tensión (MT o entrada)</Badge>}
            {!bus.fed_by && bus.energized && !bus.live && <Badge tone="alarm">Entrada abierta</Badge>}
            {bus.live && !bus.pv_feeder_closed && <Badge tone="warning">Totalizador FV abierto</Badge>}
            {bus.live && !bus.bess_feeder_closed && <Badge tone="warning">Alimentador BESS abierto</Badge>}
            {bus.voltage_override_pct !== null && <Badge tone="warning">Tensión forzada {bus.voltage_override_pct} %</Badge>}
            {bus.frequency_offset_hz !== 0 && <Badge tone="warning">Δf {bus.frequency_offset_hz} Hz</Badge>}
          </span>
        }
        subtitle={`Carga ${fmtPower(bus.load_kw)} · Generación ${fmtPower(bus.gen_kw)}${batteries.length ? ` (BESS ${bus.bess_kw >= 0 ? 'descarga' : 'carga'} ${fmtPower(Math.abs(bus.bess_kw))})` : ''} · Red ${bus.net_kw >= 0 ? 'importa' : 'exporta'} ${fmtPower(Math.abs(bus.net_kw))}`}
        actions={
          <>
            {!bus.fed_by && (
              <>
                <span className="text-xs text-slate-400">Red {bus.energized ? 'presente' : 'ausente'}</span>
                <Toggle checked={bus.energized} label="Red de la empresa de energía" onChange={(on) => void api.energize(bus.id, on)} />
              </>
            )}
            <OutOfServiceBadge inService={bus.in_service} />
            <ServiceButton id={bus.id} inService={bus.in_service !== false} />
            <Button variant="subtle" onClick={() => setFaultsOpen(true)} title="Perturbaciones de red">
              ⚡ Perturbaciones
            </Button>
            <Button variant="danger" onClick={remove}>
              Eliminar
            </Button>
          </>
        }
      />
      <div className="space-y-4 p-4">
        <div className="flex flex-wrap gap-6 text-xs tabular-nums">
          {g?.energized ? (
            <>
              {PHASES.slice(0, n).map((p, i) => (
                <div key={p}>
                  <div className="text-[11px] text-slate-500">{p}-N</div>
                  <div className="text-sm text-slate-100">{fmt(g.v_ln[i], 1)} V</div>
                </div>
              ))}
              {n > 1 &&
                g.v_ll.slice(0, n === 2 ? 1 : 3).map((v, i) => (
                  <div key={`ll${i}`}>
                    <div className="text-[11px] text-slate-500">{n === 2 ? 'L1-L2' : ['L1-L2', 'L2-L3', 'L3-L1'][i]}</div>
                    <div className="text-sm text-slate-100">{fmt(v, 1)} V</div>
                  </div>
                ))}
              <div>
                <div className="text-[11px] text-slate-500">Frecuencia</div>
                <div className="text-sm text-slate-100">{fmt(g.frequency_hz, 3)} Hz</div>
              </div>
              <div>
                <div className="text-[11px] text-slate-500">V p.u.</div>
                <div className="text-sm text-slate-100">{fmt(g.v_pu, 3)}</div>
              </div>
            </>
          ) : (
            <p className="text-xs text-red-300">
              {bus.energized
                ? 'Interruptor de entrada abierto: barraje sin tensión, los inversores reportan “ausencia de red”.'
                : 'Red ausente: los inversores conectados reportan “ausencia de red” y no generan. Actívala con el selector.'}
            </p>
          )}
        </div>

        <div>
          <SectionTitle>Unifilar — interruptores motorizados</SectionTitle>
          <div className={`grid items-stretch gap-3 [&>*]:min-w-0 ${mv
            ? '@2xl:grid-cols-[minmax(0,1fr)_8rem_minmax(0,1fr)]'
            : '@2xl:grid-cols-[minmax(0,1fr)_8rem_minmax(0,1fr)] @6xl:grid-cols-[minmax(0,1.2fr)_8rem_minmax(0,1fr)_minmax(0,1fr)]'}`}>
            <BreakerSlot
              title="Antes del barraje"
              breaker={incoming}
              onAdd={() => setBrkEdit({ role: 'incoming' })}
              onEdit={(b) => setBrkEdit({ role: 'incoming', existing: b })}
              onRegisters={(b) => setRegs(b)}
            />
            <Busbar bus={bus} />
            {mv ? (
              <BreakerSlot
                title="Después del barraje — hacia el transformador"
                breaker={trafoFeeder}
                onAdd={() => setBrkEdit({ role: 'trafo_feeder' })}
                onEdit={(b) => setBrkEdit({ role: 'trafo_feeder', existing: b })}
                onRegisters={(b) => setRegs(b)}
              />
            ) : (
            <>
            <BreakerSlot
              title="Después del barraje — inversores"
              breaker={totalizer}
              onAdd={() => setBrkEdit({ role: 'pv_totalizer' })}
              onEdit={(b) => setBrkEdit({ role: 'pv_totalizer', existing: b })}
              onRegisters={(b) => setRegs(b)}
            />
            <BreakerSlot
              title="Después del barraje — baterías (BESS)"
              breaker={bessFeeder}
              onAdd={() => setBrkEdit({ role: 'bess_feeder' })}
              onEdit={(b) => setBrkEdit({ role: 'bess_feeder', existing: b })}
              onRegisters={(b) => setRegs(b)}
            />
            </>
            )}
          </div>
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between">
            <SectionTitle>Medidor de energía</SectionTitle>
            <Button variant="subtle" onClick={() => setMeterEdit('new')}>
              + Medidor
            </Button>
          </div>
          {meters.length === 0 ? (
            <p className="text-xs text-slate-500">Sin medidor. Agrega uno para leer la energía del barraje por Modbus.</p>
          ) : (
            <div className="grid gap-3 grid-cols-[repeat(auto-fit,minmax(min(100%,34rem),1fr))]">
              {meters.map((m) => (
                <div key={m.id} className="space-y-1">
                  <MeterCard meter={m} onOpen={() => setMeterOpen(m.id)} onEdit={() => setMeterEdit(m)} onRegisters={() => setRegs(m)} />
                </div>
              ))}
            </div>
          )}
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between gap-2">
            <SectionTitle>
              Consumos ({consumers.length}){consumers.length > 0 && bus.pv_share !== undefined ? ` — ${fmt(bus.pv_share * 100, 0)} % cubierto por FV` : ''}
            </SectionTitle>
            <Button variant="subtle" onClick={() => setConsEdit('new')}>
              + Consumo
            </Button>
          </div>
          {consumers.length === 0 ? (
            <p className="text-xs text-slate-500">Sin consumos. Agrega una casa, comercio o industria con motores, condensadores y reactiva (sin Modbus).</p>
          ) : (
            <div className="grid gap-3 grid-cols-[repeat(auto-fit,minmax(min(100%,24rem),1fr))]">
              {consumers.map((c) => (
                <ConsumerCard key={c.id} c={c} onEdit={() => setConsEdit(c)} />
              ))}
            </div>
          )}
        </div>

        {mv ? (
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-dashed border-slate-700 p-3 text-xs text-slate-400">
            <span className="flex-1">
              Media tensión: línea → medidor → interruptores → <b className="text-slate-200">transformador</b>. Al agregar el transformador eliges la
              tensión de BT y se crea ese barraje, donde van inversores, baterías y totalizadores.
            </span>
            <Button variant="primary" onClick={() => setTrafoAdd(true)}>+ Transformador</Button>
          </div>
        ) : (
        <>
        <div>
          <div className="mb-2 flex items-center justify-between">
            <SectionTitle>
              Inversores en paralelo ({inverters.length}){totalizer ? ` — tras ${totalizer.name}` : ''}
            </SectionTitle>
            <Button variant="subtle" onClick={() => onAddInverter(bus.id)}>
              + Inversores
            </Button>
          </div>
          {inverters.length === 0 ? (
            <p className="text-xs text-slate-500">Sin inversores en este barraje.</p>
          ) : (
            <div className="grid gap-3 grid-cols-[repeat(auto-fit,minmax(min(100%,16rem),1fr))]">
              {inverters.map((inv) => (
                <InverterCard key={inv.id} inv={inv} onOpen={() => onOpenInverter(inv.id)} onModbus={() => onOpenInverter(inv.id, true)} />
              ))}
            </div>
          )}
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between">
            <SectionTitle>
              Baterías BESS ({batteries.length}){bessFeeder ? ` — tras ${bessFeeder.name}` : ''}
            </SectionTitle>
            <Button variant="subtle" onClick={() => setBatAdd(true)}>
              + Batería
            </Button>
          </div>
          {batteries.length === 0 ? (
            <p className="text-xs text-slate-500">Sin baterías. Agrega un BESS para autoconsumo FV, recorte de picos y pruebas de despacho.</p>
          ) : (
            <div className="grid gap-3 grid-cols-[repeat(auto-fit,minmax(min(100%,24rem),1fr))]">
              {batteries.map((bat) => (
                <BatteryCard key={bat.id} battery={bat} onRegisters={() => setRegs(bat)} />
              ))}
            </div>
          )}
        </div>
        </>
        )}
      </div>

      {trafoAdd && (
        <Modal title={`Transformador debajo de ${bus.name}`} onClose={() => setTrafoAdd(false)} wide>
          <TransformerBelowForm mv={bus} catalog={catalog} onDone={() => setTrafoAdd(false)} />
        </Modal>
      )}
      {consEdit && (
        <Modal title={consEdit === 'new' ? `Nuevo consumo — ${bus.name}` : `Configurar ${consEdit.name}`} onClose={() => setConsEdit(null)} wide>
          <ConsumerForm busId={bus.id} busName={bus.name} phases={n} existing={consEdit === 'new' ? undefined : consEdit} onDone={() => setConsEdit(null)} />
        </Modal>
      )}
      {batAdd && (
        <Modal title={`Nueva batería (BESS) — ${bus.name}`} onClose={() => setBatAdd(false)}>
          <BatteryForm catalog={catalog} busId={bus.id} busVoltage={bus.nominal_v} onDone={() => setBatAdd(false)} />
        </Modal>
      )}
      {meterEdit && (
        <Modal title={meterEdit === 'new' ? `Nuevo medidor — ${bus.name}` : `Configurar ${meterEdit.name}`} onClose={() => setMeterEdit(null)}>
          <MeterForm
            catalog={catalog}
            busId={bus.id}
            busVoltage={bus.nominal_v}
            busSystem={bus.system}
            existing={meterEdit === 'new' ? undefined : meterEdit}
            onDone={() => setMeterEdit(null)}
          />
          {meterEdit !== 'new' && (
            <div className="mt-4 border-t border-slate-800 pt-3">
              <Button
                variant="danger"
                onClick={() => {
                  if (window.confirm('¿Eliminar este medidor?')) void api.deleteMeter(meterEdit.id).then(() => setMeterEdit(null));
                }}
              >
                Eliminar medidor
              </Button>
            </div>
          )}
        </Modal>
      )}
      {openMeter && (
        <MeterDetail meter={openMeter} onClose={() => setMeterOpen(null)} onRegisters={() => setRegs(openMeter)} />
      )}
      {brkEdit && (
        <Modal
          title={brkEdit.existing ? `Configurar ${brkEdit.existing.name}` : `Nuevo interruptor motorizado — ${bus.name}`}
          onClose={() => setBrkEdit(null)}
        >
          <BreakerForm busId={bus.id} mv={bus.nominal_v > 1000} role={brkEdit.role} catalog={catalog} existing={brkEdit.existing} onDone={() => setBrkEdit(null)} />
        </Modal>
      )}
      {regs && <RegisterViewer deviceId={regs.id} title={regs.name} onClose={() => setRegs(null)} />}
      {faultsOpen && <GridFaults bus={bus} onClose={() => setFaultsOpen(false)} />}
    </Card>
  );
}

function BreakerSlot({
  title, breaker, onAdd, onEdit, onRegisters,
}: { title: string; breaker?: Breaker; onAdd: () => void; onEdit: (b: Breaker) => void; onRegisters: (b: Breaker) => void }) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className="text-[11px] text-slate-500">{title}</div>
      {breaker ? (
        <BreakerCard breaker={breaker} onEdit={() => onEdit(breaker)} onRegisters={() => onRegisters(breaker)} />
      ) : (
        <button
          type="button"
          onClick={onAdd}
          className="flex flex-1 flex-col items-center justify-center gap-1 rounded-2xl border border-dashed border-slate-700 p-4 text-xs text-slate-400 transition-colors hover:border-amber-500/60 hover:text-amber-200"
        >
          <span className="text-lg">＋</span>
          Agregar interruptor motorizado
          <span className="text-[11px] text-slate-600">sin interruptor = puenteado</span>
        </button>
      )}
    </div>
  );
}

/** Center of the single-line: grid source → busbar → PV feeder, colored by energization. */
function Busbar({ bus }: { bus: Bus }) {
  const live = bus.live;
  const pv = live && bus.pv_feeder_closed;
  const wire = (on: boolean) => (on ? 'bg-amber-400 shadow-[0_0_10px_#f59e0b88]' : 'bg-slate-700');
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-2 text-center">
      <div className="text-[11px] text-slate-500">Red {bus.energized ? '●' : '○'}</div>
      <div className="flex w-full items-center gap-1">
        <span className={`h-1 flex-1 rounded ${wire(live)}`} />
        <span className="text-[10px] text-slate-500">→</span>
      </div>
      <div className={`w-full rounded-md py-2 text-[11px] font-semibold tracking-wider ${live ? 'bg-amber-500/90 text-slate-950' : 'bg-slate-800 text-slate-500'}`}>
        BARRAJE
        <div className="text-[10px] font-normal opacity-80">{fmtVoltage(bus.nominal_v)}</div>
      </div>
      <div className="flex w-full items-center gap-1">
        <span className={`h-1 flex-1 rounded ${wire(pv)}`} />
        <span className="text-[10px] text-slate-500">→</span>
      </div>
      <div className="text-[11px] tabular-nums text-slate-400">
        FV {fmtPower(bus.gen_kw - bus.bess_kw)}
        {bus.batteries.length > 0 && (
          <>
            <br />
            BESS {bus.bess_kw >= 0 ? '↑' : '↓'} {fmtPower(Math.abs(bus.bess_kw))}
          </>
        )}
        <br />
        Carga {fmtPower(bus.load_kw)}
      </div>
    </div>
  );
}

function GridFaults({ bus, onClose }: { bus: Bus; onClose: () => void }) {
  const [vPct, setVPct] = useState<number>(bus.voltage_override_pct ?? 100);
  const [df, setDf] = useState<number>(bus.frequency_offset_hz);
  const apply = (patch: Record<string, unknown>) => void api.updateBus(bus.id, patch);
  return (
    <Modal title={`Perturbaciones de red — ${bus.name}`} onClose={onClose}>
      <p className="mb-4 text-xs text-slate-400">
        Fuerza condiciones de red para probar las protecciones de los inversores (sobre/subtensión, sobre/subfrecuencia).
        Al quitarlas, los inversores esperan el tiempo de reconexión (~60 s simulados) antes de volver a inyectar.
      </p>
      <div className="grid grid-cols-2 gap-4">
        <div className="space-y-2">
          <div className="text-xs font-medium text-slate-300">Tensión (% de nominal)</div>
          <NumberInput value={vPct} min={0} max={150} step={1} onChange={setVPct} />
          <div className="flex flex-wrap gap-1.5">
            {[0, 80, 88, 110, 115].map((v) => (
              <Button key={v} variant="subtle" onClick={() => { setVPct(v); apply({ voltage_override_pct: v }); }}>
                {v} %
              </Button>
            ))}
          </div>
          <div className="flex gap-2">
            <Button variant="primary" onClick={() => apply({ voltage_override_pct: vPct })}>
              Aplicar
            </Button>
            <Button onClick={() => apply({ voltage_override_pct: null })}>Normal</Button>
          </div>
        </div>
        <div className="space-y-2">
          <div className="text-xs font-medium text-slate-300">Desviación de frecuencia (Hz)</div>
          <NumberInput value={df} min={-5} max={5} step={0.1} onChange={setDf} />
          <div className="flex flex-wrap gap-1.5">
            {[-2, -0.6, 0.6, 2].map((v) => (
              <Button key={v} variant="subtle" onClick={() => { setDf(v); apply({ frequency_offset_hz: v }); }}>
                {v > 0 ? '+' : ''}
                {v} Hz
              </Button>
            ))}
          </div>
          <div className="flex gap-2">
            <Button variant="primary" onClick={() => apply({ frequency_offset_hz: df })}>
              Aplicar
            </Button>
            <Button onClick={() => apply({ frequency_offset_hz: 0 })}>Normal</Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
