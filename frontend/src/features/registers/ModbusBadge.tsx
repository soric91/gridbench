import type { ModbusInfo } from '../../api/types';
import { Badge } from '../../ui/kit';

export function ModbusBadge({ info }: { info: ModbusInfo }) {
  const tone = info.status === 'error' ? 'alarm' : info.status === 'listening' ? 'neutral' : 'muted';
  const title = info.error ?? `${info.profile}\nLecturas: ${info.reads} · Escrituras: ${info.writes}`;
  const dot = info.status === 'listening' ? 'bg-slate-300' : info.status === 'error' ? 'bg-red-400' : 'bg-slate-600';
  return (
    <Badge tone={tone} title={title}>
      <span className={`inline-block h-1.5 w-1.5 shrink-0 rounded-full ${dot}`} />
      <span className="truncate font-mono">{info.label}</span>
    </Badge>
  );
}
