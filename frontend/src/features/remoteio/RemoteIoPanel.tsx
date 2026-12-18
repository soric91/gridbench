import { useState } from 'react';
import { OutOfServiceBadge, ServiceButton } from '../../ui/ServiceButton';
import { api } from '../../api/client';
import type { Catalog, RemoteIo, RemoteIoSlot } from '../../api/types';
import { Badge, Button, Card, Modal } from '../../ui/kit';
import { ModbusBadge } from '../registers/ModbusBadge';
import { RegisterViewer } from '../registers/RegisterViewer';
import { RemoteIoForm } from './RemoteIoForm';

const KIND_TONE: Record<RemoteIoSlot['kind'], string> = {
  di: 'border-sky-500/40', do: 'border-amber-500/40', ai: 'border-emerald-500/40', ao: 'border-violet-500/40',
};

/** Decowell EX-1130 Modbus TCP coupler + EX I/O modules (remote I/O rail). */
export function RemoteIoPanel({ units, catalog }: { units: RemoteIo[]; catalog: Catalog }) {
  const [form, setForm] = useState<RemoteIo | 'new' | null>(null);
  const [regs, setRegs] = useState<RemoteIo | null>(null);

  return (
    <Card className="p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">E/S remota — Decowell EX-1130</h2>
          <p className="text-[11px] text-slate-500">Acoplador Modbus TCP: direcciones según el orden físico de los módulos, watchdog y salida segura.</p>
        </div>
        <Button onClick={() => setForm('new')}>+ Acoplador</Button>
      </div>

      {units.length === 0 ? (
        <button
          type="button"
          onClick={() => setForm('new')}
          className="w-full rounded-xl border border-dashed border-slate-700 p-5 text-xs text-slate-500 hover:border-amber-500/50 hover:text-amber-300"
        >
          ＋ Agregar EX-1130 con módulos EX-200H / EX-300H / EX-4014 / EX-5014
        </button>
      ) : (
        <div className="space-y-3">
          {units.map((u) => (
            <Unit key={u.id} u={u} onEdit={() => setForm(u)} onRegisters={() => setRegs(u)} />
          ))}
        </div>
      )}

      {form && (
        <Modal title={form === 'new' ? 'Agregar EX-1130' : `Configurar ${form.name}`} onClose={() => setForm(null)} wide>
          <RemoteIoForm catalog={catalog} existing={form === 'new' ? undefined : form} onDone={() => setForm(null)} />
        </Modal>
      )}
      {regs && <RegisterViewer deviceId={regs.id} title={regs.name} onClose={() => setRegs(null)} />}
    </Card>
  );
}

function Unit({ u, onEdit, onRegisters }: { u: RemoteIo; onEdit: () => void; onRegisters: () => void }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-3">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium text-slate-100">{u.name}</span>
        <ModbusBadge info={u.modbus} />
        {u.tripped ? (
          <Badge tone="alarm" title="Sin peticiones Modbus: salidas según 4405">
            {u.tripped === 'watchdog' ? 'Watchdog vencido' : 'Timeout conexión'} — {u.fail_action === 2 ? 'mantiene salidas' : 'salidas apagadas'}
          </Badge>
        ) : (
          <Badge tone="active">Run</Badge>
        )}
        <span className="text-[11px] text-slate-500">
          WD {u.watchdog_10ms ? `${u.watchdog_10ms * 10} ms` : 'off'} · timeout {u.timeout_s} s · 4405 = {u.fail_action}
        </span>
        <div className="ml-auto flex flex-wrap items-center gap-1">
          <OutOfServiceBadge inService={u.in_service} />
          <ServiceButton id={u.id} inService={u.in_service !== false} />
          <Button variant="subtle" onClick={onRegisters}>Mapa Modbus</Button>
          <Button variant="subtle" onClick={onEdit}>Configurar</Button>
        </div>
      </div>
      <div className="flex gap-2 overflow-x-auto pb-1">
        <div className="flex w-20 shrink-0 flex-col justify-between rounded-lg border border-slate-600 bg-slate-800 p-2 text-[10px] text-slate-300">
          <span className="font-semibold">EX-1130</span>
          <span>Modbus TCP</span>
          <span className="text-slate-500">{u.slots.length} mód.</span>
        </div>
        {u.slots.map((s) => <Module key={s.slot} u={u} s={s} />)}
      </div>
    </div>
  );
}

function Module({ u, s }: { u: RemoteIo; s: RemoteIoSlot }) {
  const isIn = s.kind === 'di' || s.kind === 'ai';
  const regs = s.words > 1 ? `${s.word}–${s.word + s.words - 1}` : `${s.word}`;
  const force = (ch: number, v: number) => void api.setRemoteIoInput(u.id, s.slot, ch, v);
  return (
    <div className={`w-44 shrink-0 rounded-lg border bg-slate-900 p-2 ${KIND_TONE[s.kind]}`}>
      <div className="flex items-baseline justify-between text-[11px]">
        <span className="font-semibold text-slate-100">{s.key}</span>
        <span className="text-slate-500">slot {s.slot}</span>
      </div>
      <div className="mb-1.5 text-[10px] text-slate-500">
        {isIn ? 'FC04' : 'FC03'} reg {regs}
        {s.bit !== null && ` · bit ${s.bit}`}
      </div>
      {Object.keys(s.wired).length > 0 && (
        <div className="mb-1 space-y-0.5 text-[9px] text-emerald-300">
          {Object.entries(s.wired).map(([ch, label]) => (
            <div key={ch}>c{Number(ch) + 1}: {label}</div>
          ))}
        </div>
      )}
      {s.kind === 'di' || s.kind === 'do' ? (
        <div className="grid grid-cols-8 gap-1">
          {s.values.map((v, ch) => (
            <button
              key={ch}
              type="button"
              disabled={!isIn || s.wired[ch] !== undefined}
              title={`Canal ${ch + 1}${s.wired[ch] ? ` — ${s.wired[ch]}` : isIn ? ' — clic para forzar' : ''}`}
              onClick={() => force(ch, v ? 0 : 1)}
              className={`h-4 rounded-sm text-[8px] ${v ? (isIn ? 'bg-sky-400 text-slate-950' : 'bg-amber-400 text-slate-950') : 'bg-slate-700 text-slate-400'} ${s.wired[ch] ? 'outline outline-1 outline-emerald-400' : isIn ? 'hover:ring-1 hover:ring-slate-300' : 'cursor-default'}`}
            >
              {ch + 1}
            </button>
          ))}
        </div>
      ) : (
        <div className="space-y-1">
          {s.values.map((v, ch) => (
            <div key={ch} className="flex items-center gap-1 text-[10px] text-slate-300">
              <span className="w-4 text-slate-500">{ch + 1}</span>
              {isIn ? (
                <input
                  key={v}
                  type="number"
                  step={0.1}
                  min={0}
                  max={s.hi * 1.1}
                  defaultValue={v}
                  onBlur={(e) => force(ch, Number(e.target.value))}
                  onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
                  className="w-14 rounded border border-slate-700 bg-slate-800 px-1 text-right"
                />
              ) : (
                <span className="w-14 text-right font-mono">{v.toFixed(2)}</span>
              )}
              <span className="text-slate-500">{s.unit}</span>
              <span className="ml-auto font-mono text-slate-500">{s.raw[ch]}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
