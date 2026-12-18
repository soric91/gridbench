import { useEffect, useState } from 'react';
import { OutagesPanel } from './features/plant/OutagesPanel';
import { recordTrends } from './api/trends';
import { useCatalog, useLiveState } from './api/hooks';
import { BusCard } from './features/buses/BusCard';
import { BusWizard } from './features/buses/BusWizard';
import { InverterDetail } from './features/inverters/InverterDetail';
import { InverterForm } from './features/inverters/InverterForm';
import { StationsPanel } from './features/stations/StationsPanel';
import { RemoteIoPanel } from './features/remoteio/RemoteIoPanel';
import { TransformersPanel } from './features/transformers/TransformersPanel';
import { LinkMonitor } from './features/link/LinkMonitor';
import { EnergyStrip } from './features/plant/EnergyStrip';
import { TopBar } from './features/plant/TopBar';
import { WeatherPanel } from './features/plant/WeatherPanel';
import { Button, Card } from './ui/kit';

const App = () => {
  const { state, connected } = useLiveState();
  const catalog = useCatalog();
  const [wizard, setWizard] = useState(false);
  const [addInvBus, setAddInvBus] = useState<string | null | undefined>(undefined);
  const [openInv, setOpenInv] = useState<string | null>(null);
  const [invModbus, setInvModbus] = useState(false);

  useEffect(() => {
    if (state) recordTrends(state);
  }, [state]);

  const inverter = state?.inverters.find((i) => i.id === openInv) ?? null;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-200">
      <TopBar state={state} catalog={catalog} connected={connected} />

      <main className="mx-auto grid max-w-[4000px] gap-5 px-4 py-4 sm:px-5 xl:grid-cols-[minmax(0,1fr)_340px] 2xl:grid-cols-[minmax(0,1fr)_380px] min-[2400px]:grid-cols-[minmax(0,1fr)_440px] min-[2400px]:gap-6 min-[2400px]:px-8">
        <div className="min-w-0 space-y-5">
          {state && state.buses.length > 0 && <EnergyStrip state={state} />}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-lg font-semibold text-slate-50">Torres de energía</h1>
              <p className="text-xs text-slate-500">
                Red → interruptor de entrada → barraje + medidor → totalizador FV → inversores en paralelo. Cada equipo expone su propio servidor Modbus.
              </p>
            </div>
            <div className="flex gap-2">
              <Button onClick={() => setAddInvBus(null)} disabled={!catalog || !state?.buses.length}>
                + Inversores
              </Button>
              <Button variant="primary" onClick={() => setWizard(true)} disabled={!catalog}>
                + Barraje
              </Button>
            </div>
          </div>

          {!state && (
            <Card className="p-8 text-center text-sm text-slate-400">
              {connected ? 'Cargando planta…' : 'Conectando con el backend (uv run gridbench, puerto 8095)…'}
            </Card>
          )}
          {state && state.buses.length === 0 && (
            <Card className="p-10 text-center">
              <p className="text-sm text-slate-300">No hay barrajes todavía.</p>
              <p className="mt-1 text-xs text-slate-500">
                Crea uno (13,2 kV · 800 · 480 · 240 · 120 V), configura su medidor y agrega inversores.
              </p>
              <Button variant="primary" className="mt-4" onClick={() => setWizard(true)} disabled={!catalog}>
                Crear primer barraje
              </Button>
            </Card>
          )}
          {state && <OutagesPanel items={state.outages ?? []} />}
          {state && catalog && state.buses.length > 0 && (
          <div className={`grid items-start gap-5 ${state.buses.length > 1 ? 'min-[2600px]:grid-cols-2' : ''}`}>
          {state.buses.map((bus) => (
              <BusCard
                key={bus.id}
                bus={bus}
                catalog={catalog}
                meters={state.meters.filter((m) => m.bus_id === bus.id)}
                inverters={state.inverters.filter((i) => i.bus_id === bus.id)}
                breakers={state.breakers.filter((b) => b.bus_id === bus.id)}
                batteries={(state.batteries ?? []).filter((b) => b.bus_id === bus.id)}
                consumers={(state.consumers ?? []).filter((c) => c.bus_id === bus.id)}
                onAddInverter={(id) => setAddInvBus(id)}
                onOpenInverter={(id, modbus) => {
                  setInvModbus(Boolean(modbus));
                  setOpenInv(id);
                }}
              />
            ))}
          </div>
          )}
          <div className="grid items-start gap-5 min-[1900px]:grid-cols-2 min-[2800px]:grid-cols-3">
          {state && catalog && <StationsPanel stations={state.stations ?? []} catalog={catalog} />}
          {state && catalog && <TransformersPanel items={state.transformers ?? []} buses={state.buses} catalog={catalog} />}
          {state && catalog && <RemoteIoPanel units={state.remote_io ?? []} catalog={catalog} />}
          </div>
        </div>

        <aside className="grid min-w-0 content-start gap-5 md:grid-cols-2 xl:grid-cols-1">
          {state && <WeatherPanel state={state} />}
          {catalog && <LinkMonitor protocol={catalog.link_protocol} />}
        </aside>
      </main>

      {wizard && catalog && <BusWizard catalog={catalog} onClose={() => setWizard(false)} />}
      {addInvBus !== undefined && catalog && state && (
        <InverterForm
          catalog={catalog}
          buses={state.buses}
          site={state.site}
          defaultBusId={addInvBus ?? undefined}
          onClose={() => setAddInvBus(undefined)}
        />
      )}
      {inverter && catalog && state && (
        <InverterDetail key={inverter.id} inv={inverter} catalog={catalog} site={state.site} startOnModbus={invModbus} onClose={() => setOpenInv(null)} />
      )}
    </div>
  );
};

export default App;
