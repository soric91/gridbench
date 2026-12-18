import { useMemo, useState } from 'react';
import { api } from '../../api/client';
import { usePolling } from '../../api/hooks';
import { Badge, Modal, TextInput } from '../../ui/kit';

const hex = (w: number) => w.toString(16).toUpperCase().padStart(4, '0');

/** Live register map: address, function code, type, scale, raw words and decoded value. */
export function RegisterViewer({ deviceId, title, onClose }: { deviceId: string; title: string; onClose: () => void }) {
  const data = usePolling(() => api.registers(deviceId), 1500, [deviceId]);
  const [filter, setFilter] = useState('');
  const [showReserved, setShowReserved] = useState(false);
  const blocked = (data?.rows ?? []).some((r) => r.block !== null);

  const rows = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return (data?.rows ?? []).filter(
      (r) =>
        (showReserved || !r.name.startsWith('reserved_')) &&
        (!q || r.name.toLowerCase().includes(q) || r.description.toLowerCase().includes(q) || String(r.address).includes(q) || r.address_hex.toLowerCase().includes(q)),
    );
  }, [data, filter, showReserved]);

  return (
    <Modal title={`Mapa Modbus — ${title}`} onClose={onClose} wide>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <div className="w-72">
          <TextInput value={filter} onChange={setFilter} placeholder="Filtrar por nombre, descripción o dirección" />
        </div>
        <label className="flex items-center gap-2 text-xs text-slate-400">
          <input type="checkbox" checked={showReserved} onChange={(e) => setShowReserved(e.target.checked)} className="accent-amber-500" />
          Mostrar reservados
        </label>
        {data && (
          <span className="text-xs text-slate-400">
            {data.profile} · unit id {data.unit_id} · direcciones de protocolo (base 0)
          </span>
        )}
      </div>
      <div className="max-h-[65vh] overflow-auto rounded-lg border border-slate-700/60">
        <table className="w-full text-xs tabular-nums">
          <thead className="sticky top-0 bg-slate-900 text-left text-[11px] uppercase tracking-wide text-slate-500">
            <tr>
              {['Dirección', 'Hex', 'FC', 'Nombre', 'Tipo', 'Ganancia', 'Orden', 'Acceso', ...(blocked ? ['Bloque'] : []), 'Crudo', 'Valor', 'Descripción'].map((h) => (
                <th key={h} className="px-2 py-2 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="text-slate-200">
            {rows.map((r) => (
              <tr key={`${r.table}-${r.address}`} className="border-t border-slate-800/80 hover:bg-slate-800/40">
                <td className="px-2 py-1 font-mono">{r.address}</td>
                <td className="px-2 py-1 font-mono text-slate-400">{r.address_hex}</td>
                <td className="px-2 py-1">{r.fc}</td>
                <td className="px-2 py-1 font-mono">{r.name}</td>
                <td className="px-2 py-1">
                  {r.dtype}
                  {r.size > 1 ? `×${r.size}` : ''}
                </td>
                <td className="px-2 py-1">{r.gain === 1 ? '1' : `÷${r.gain}`}</td>
                <td className="px-2 py-1 text-slate-400">{r.size > 1 && r.dtype !== 'str' ? r.word_order : ''}</td>
                <td className="px-2 py-1">{r.access === 'r' ? 'R' : 'R/W'}</td>
                {blocked && <td className="px-2 py-1 font-mono text-slate-400">{r.block}</td>}
                <td className="px-2 py-1 font-mono text-slate-400">{r.raw.slice(0, 4).map(hex).join(' ')}{r.raw.length > 4 ? ' …' : ''}</td>
                <td className="px-2 py-1 font-semibold">
                  {r.value} {r.unit && <span className="font-normal text-slate-400">{r.unit}</span>}
                </td>
                <td className="px-2 py-1 text-slate-400">
                  {r.description} {r.verify && <Badge tone="warning">VERIFICAR</Badge>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {blocked && (
        <p className="mt-2 rounded-lg border border-yellow-400/40 bg-yellow-400/5 px-3 py-2 text-[11px] text-yellow-100">
          Este equipo lee por bloques de memoria: cada lectura debe quedar dentro de un solo bloque (máximo su
          tamaño). Una lectura que cruza de un bloque a otro responde excepción 02 (dirección ilegal).
        </p>
      )}
      <p className="mt-2 text-[11px] text-slate-500">
        “VERIFICAR”: dirección o escala tomada de documentación comunitaria; confirmar con el manual del fabricante y el
        firmware del equipo real antes de usar la plantilla en campo.
      </p>
    </Modal>
  );
}
