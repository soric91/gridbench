import { useState } from 'react';
import { api } from '../../api/client';
import type { PlantState } from '../../api/types';
import { Button, Card, CardHeader, Stat } from '../../ui/kit';
import { fmt } from '../../ui/format';

const MODES = [
  { value: 'auto', label: 'Clima del sitio' },
  { value: 'manual', label: 'Cobertura fija' },
  { value: 'clear', label: 'Despejado' },
] as const;

export function WeatherPanel({ state }: { state: PlantState }) {
  const w = state.weather;
  const [opacity, setOpacity] = useState(0.7);
  const [duration, setDuration] = useState(180);

  const update = (patch: Partial<{ mode: string; manual_cover: number; cloudiness_override: number | null }>) =>
    void api.setWeather({
      mode: w.mode,
      manual_cover: w.manual_cover,
      cloudiness_override: w.cloudiness_override,
      ...patch,
    });

  const cloudiness = w.cloudiness_override ?? state.site.cloudiness;

  return (
    <Card>
      <CardHeader title="Sol y nubes" subtitle={`${state.site.name} · ${fmt(state.site.latitude, 2)}°, ${fmt(state.site.longitude, 2)}°`} />
      <div className="space-y-4 p-4">
        <div className="grid grid-cols-3 gap-3">
          <Stat label="GHI" value={fmt(w.ghi, 0)} unit="W/m²" emphasis />
          <Stat label="Cielo claro" value={fmt(w.ghi_clear, 0)} unit="W/m²" />
          <Stat label="Índice nubes" value={fmt(w.csi, 2)} />
          <Stat label="Temp. ambiente" value={fmt(w.ambient_c, 1)} unit="°C" />
          <Stat label="Elevación solar" value={fmt(w.sun_elevation, 1)} unit="°" />
          <Stat label="Nubes activas" value={w.active_clouds} />
        </div>
        <SunArc elevation={w.sun_elevation} azimuth={w.sun_azimuth} csi={w.csi} />

        <div className="flex overflow-hidden rounded-lg border border-slate-700" role="group" aria-label="Modo de clima">
          {MODES.map((m) => (
            <button
              key={m.value}
              type="button"
              onClick={() => update({ mode: m.value })}
              className={`flex-1 px-2 py-1.5 text-xs ${w.mode === m.value ? 'bg-amber-500 font-semibold text-slate-950' : 'text-slate-300 hover:bg-slate-800'}`}
            >
              {m.label}
            </button>
          ))}
        </div>

        {w.mode === 'auto' && (
          <label className="block text-xs text-slate-300">
            Nubosidad {w.cloudiness_override === null ? '(del sitio)' : '(forzada)'}: {fmt(cloudiness * 100, 0)} %
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={cloudiness}
              onChange={(e) => update({ cloudiness_override: Number(e.target.value) })}
              className="mt-1 w-full accent-amber-500"
            />
            {w.cloudiness_override !== null && (
              <button type="button" className="text-[11px] text-amber-300 underline" onClick={() => update({ cloudiness_override: null })}>
                volver al clima del sitio
              </button>
            )}
          </label>
        )}
        {w.mode === 'manual' && (
          <label className="block text-xs text-slate-300">
            Cobertura de nubes: {fmt(w.manual_cover * 100, 0)} %
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={w.manual_cover}
              onChange={(e) => update({ manual_cover: Number(e.target.value) })}
              className="mt-1 w-full accent-amber-500"
            />
          </label>
        )}

        <div className="rounded-lg border border-slate-700/60 bg-slate-950/40 p-3">
          <div className="mb-2 text-xs font-medium text-slate-300">Pasar una nube ahora</div>
          <div className="grid grid-cols-2 gap-3 text-[11px] text-slate-400">
            <label>
              Opacidad {fmt(opacity * 100, 0)} %
              <input type="range" min={0.1} max={0.95} step={0.05} value={opacity} onChange={(e) => setOpacity(Number(e.target.value))} className="w-full accent-amber-500" />
            </label>
            <label>
              Duración {fmt(duration / 60, 1)} min
              <input type="range" min={15} max={1800} step={15} value={duration} onChange={(e) => setDuration(Number(e.target.value))} className="w-full accent-amber-500" />
            </label>
          </div>
          <Button className="mt-2 w-full" onClick={() => void api.injectCloud(opacity, duration)}>
            ☁ Simular nube (recorre los inversores con desfase)
          </Button>
        </div>
      </div>
    </Card>
  );
}

function SunArc({ elevation, azimuth, csi }: { elevation: number; azimuth: number; csi: number }) {
  // East (90°) → left, West (270°) → right; height by elevation.
  const t = Math.min(1, Math.max(0, (azimuth - 60) / 240));
  const up = Math.max(0, elevation) / 90;
  const cx = 10 + t * 180;
  const cy = 62 - up * 52;
  const visible = elevation > -2;
  return (
    <svg viewBox="0 0 200 70" className="h-16 w-full" aria-label="Posición del sol">
      <path d="M10 62 Q100 -30 190 62" fill="none" stroke="#334155" strokeDasharray="3 3" />
      <line x1="0" x2="200" y1="62" y2="62" stroke="#334155" />
      {visible && <circle cx={cx} cy={cy} r={6} fill="#f59e0b" opacity={0.35 + 0.65 * csi} />}
      {!visible && (
        <text x="100" y="45" textAnchor="middle" fontSize="10" fill="#64748b">
          noche
        </text>
      )}
    </svg>
  );
}
