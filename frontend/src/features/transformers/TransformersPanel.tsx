import { useState } from 'react';
import { OutOfServiceBadge, outCls, ServiceButton } from '../../ui/ServiceButton';
import type { Bus, Catalog, Transformer } from '../../api/types';
import { Badge, Button, Card, Modal } from '../../ui/kit';
import { fmtPower, fmtVoltage } from '../../ui/format';
import { TransformerForm } from './TransformerForm';
import { ThermalMonitorView } from './ThermalMonitorView';

/** MV/LV transformers: the LV bus takes its voltage from the 13.2 kV bus through the unit. */
export function TransformersPanel({ items, buses, catalog }: { items: Transformer[]; buses: Bus[]; catalog: Catalog }) {
  const [form, setForm] = useState<Transformer | 'new' | null>(null);
  const name = (id: string) => buses.find((b) => b.id === id)?.name ?? id;

  return (
    <Card className="p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">Transformadores MT/BT</h2>
          <p className="text-[11px] text-slate-500">El barraje de BT toma su tensión del de MT: relación, tap e impedancia. Su consumo o exportación aparece en MT.</p>
        </div>
        <Button onClick={() => setForm('new')}>+ Transformador</Button>
      </div>
      {items.length === 0 ? (
        <button
          type="button"
          onClick={() => setForm('new')}
          className="w-full rounded-xl border border-dashed border-slate-700 p-5 text-xs text-slate-500 hover:border-amber-500/50 hover:text-amber-300"
        >
          ＋ Crea un barraje de 13,2 kV y uno de BT, y únelos con un transformador (Siemens NTC 819, Eaton Envirotran Solar)
        </button>
      ) : (
        <div className="grid gap-3 grid-cols-[repeat(auto-fit,minmax(min(100%,22rem),1fr))]">
          {items.map((t) => (
            <div key={t.id} className={`rounded-xl border border-slate-800 bg-slate-900/40 p-3 text-xs ${outCls(t.in_service)}`}>
              <div className="mb-1 flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium text-slate-100">{t.name}</span>
                <Badge tone={t.energized ? 'active' : 'muted'}>{t.energized ? 'Energizado' : 'Sin tensión'}</Badge>
                <Badge tone="neutral">{t.kva} kVA · {t.spec.vector_group}</Badge>
                <span className="ml-auto flex items-center gap-1">
                  <OutOfServiceBadge inService={t.in_service} />
                  <ServiceButton id={t.id} inService={t.in_service !== false} />
                  <Button variant="subtle" onClick={() => setForm(t)}>Configurar</Button>
                </span>
              </div>
              <div className="text-[11px] text-slate-500">{t.spec.brand} — {t.spec.model}</div>
              <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-slate-300">
                <span>AT: {name(t.hv_bus_id)} ({t.hv_v ? fmtVoltage(t.hv_v) : '—'})</span>
                <span>BT: {name(t.lv_bus_id)} ({t.lv_v ? fmtVoltage(t.lv_v) : '—'})</span>
                <span>Tap {t.tap > 0 ? `+${t.tap}` : t.tap} × 2,5 %</span>
                <span title={t.z_from_nameplate ? 'De placa' : 'Mínimo IEC 60076-5 (VERIFICAR con placa)'}>
                  Z {t.z_pct} %{t.z_from_nameplate ? '' : ' (IEC mín.)'}
                </span>
                <span>P {t.p_kw >= 0 ? '→ BT' : '→ MT'} {fmtPower(Math.abs(t.p_kw))}</span>
                <span>V BT {t.lv_v_pu !== null ? `${(t.lv_v_pu * 100).toFixed(1)} %` : '—'}</span>
              </div>
              <div className="mt-2 h-1.5 rounded bg-slate-800">
                <div
                  className={`h-1.5 rounded ${t.loading_pct > 100 ? 'bg-red-500' : t.loading_pct > 80 ? 'bg-amber-400' : 'bg-emerald-500'}`}
                  style={{ width: `${Math.min(100, t.loading_pct)}%` }}
                />
              </div>
              <div className="mt-0.5 text-[10px] text-slate-500">Cargabilidad {t.loading_pct} %</div>
              {t.monitor ? (
                <ThermalMonitorView tid={t.id} name={t.name} m={t.monitor} />
              ) : (
                <p className="mt-2 text-[10px] text-slate-600">Sin monitor térmico. Agrégalo en Configurar (Tecsystem NT935 AD).</p>
              )}
            </div>
          ))}
        </div>
      )}
      {form && (
        <Modal title={form === 'new' ? 'Agregar transformador' : `Configurar ${form.name}`} onClose={() => setForm(null)} wide>
          <TransformerForm catalog={catalog} buses={buses} existing={form === 'new' ? undefined : form} onDone={() => setForm(null)} />
        </Modal>
      )}
    </Card>
  );
}
