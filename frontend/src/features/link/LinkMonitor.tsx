import { useState } from 'react';
import { useLinkFeed } from '../../api/hooks';
import { Button, Card, CardHeader } from '../../ui/kit';

/** Live tap on the internal energy link (gridbench.link.v1 over /ws/link). */
export function LinkMonitor({ protocol }: { protocol: string }) {
  const [on, setOn] = useState(false);
  const [filter, setFilter] = useState<'all' | 'grid.state' | 'inverter.output'>('all');
  const messages = useLinkFeed(on, 60).filter((m) => filter === 'all' || m.type === filter);

  return (
    <Card>
      <CardHeader
        title="Enlace interno de energía"
        subtitle={`${protocol} · ws://<host>:8095/ws/link`}
        actions={
          <Button variant={on ? 'primary' : 'ghost'} onClick={() => setOn(!on)}>
            {on ? '■ Detener' : '▶ Escuchar'}
          </Button>
        }
      />
      <div className="space-y-2 p-4">
        <p className="text-[11px] leading-relaxed text-slate-400">
          Cada barraje publica <code className="text-slate-200">grid.state</code> (tensiones por fase, frecuencia, energizado) y
          cada inversor lo lee para decidir si inyecta; luego publica <code className="text-slate-200">inverter.output</code>{' '}
          (P, Q, fase) que el barraje suma y el medidor registra. Un simulador externo puede enviar{' '}
          <code className="text-slate-200">{'{"type":"inverter.output","inverter":"x","bus":"<id>","p_kw":5}'}</code> por el mismo WebSocket.
        </p>
        <div className="flex gap-1.5">
          {(['all', 'grid.state', 'inverter.output'] as const).map((f) => (
            <Button key={f} variant={filter === f ? 'ghost' : 'subtle'} onClick={() => setFilter(f)}>
              {f === 'all' ? 'Todos' : f}
            </Button>
          ))}
        </div>
        <pre className="h-64 overflow-auto rounded-lg bg-slate-950 p-2 font-mono text-[11px] leading-snug text-slate-300">
          {on ? messages.map((m) => JSON.stringify(m)).join('\n') || 'Esperando mensajes…' : 'Pulsa “Escuchar” para ver el tráfico.'}
        </pre>
      </div>
    </Card>
  );
}
