import type { InverterSpec, Mppt, PvModule, Site } from '../../api/types';
import { Badge, Button } from '../../ui/kit';
import { fmt } from '../../ui/format';

const HOT_CELL_C = 65;

interface Check {
  vocCold: number;
  vmpHot: number;
  current: number;
  kwp: number;
  issues: { tone: 'alarm' | 'warning'; text: string }[];
}

export function checkMppt(m: Mppt, mod: PvModule | undefined, spec: InverterSpec, site: Site): Check {
  if (!mod || m.strings === 0) return { vocCold: 0, vmpHot: 0, current: 0, kwp: 0, issues: [] };
  const cold = site.temp_min_c - 3;
  const vocCold = mod.voc_v * (1 + (mod.beta_voc_pct / 100) * (cold - 25)) * m.modules_per_string;
  const vmpHot = mod.vmp_v * (1 + (mod.beta_voc_pct / 100) * (HOT_CELL_C - 25)) * m.modules_per_string;
  const current = mod.imp_a * m.strings;
  const issues: Check['issues'] = [];
  if (vocCold > spec.dc_max_v) issues.push({ tone: 'alarm', text: `Voc frío ${fmt(vocCold, 0)} V > ${spec.dc_max_v} V: falla de sobretensión DC` });
  if (vmpHot < spec.mppt_min_v) issues.push({ tone: 'warning', text: `Vmp caliente ${fmt(vmpHot, 0)} V < ${spec.mppt_min_v} V: pérdida de MPPT` });
  if (current > spec.max_input_current_a * 1.1)
    issues.push({ tone: 'warning', text: `${fmt(current, 1)} A > ${spec.max_input_current_a} A: recorte de corriente` });
  if (m.strings > spec.strings_per_mppt) issues.push({ tone: 'alarm', text: `Máx. ${spec.strings_per_mppt} strings por MPPT` });
  return { vocCold, vmpHot, current, kwp: (mod.pmax_w * m.modules_per_string * m.strings) / 1000, issues };
}

interface Props {
  spec: InverterSpec;
  site: Site;
  modules: PvModule[];
  value: Mppt[];
  onChange: (v: Mppt[]) => void;
  onSuggest: (moduleKey: string) => void;
}

const cell =
  'w-full rounded border border-slate-700 bg-slate-950/60 px-1.5 py-1 text-xs tabular-nums text-slate-100 focus:border-amber-400 focus:outline-none';

export function MpptEditor({ spec, site, modules, value, onChange, onSuggest }: Props) {
  const set = (i: number, patch: Partial<Mppt>) => onChange(value.map((m, k) => (k === i ? { ...m, ...patch } : m)));
  const applyAll = (patch: Partial<Mppt>) => onChange(value.map((m) => ({ ...m, ...patch })));
  const totalKwp = value.reduce((acc, m) => {
    const mod = modules.find((x) => x.key === m.module_key);
    return acc + (mod ? (mod.pmax_w * m.modules_per_string * m.strings) / 1000 : 0);
  }, 0);
  const num = (i: number, key: keyof Mppt, min: number, max: number, step = 1) => (
    <input
      type="number"
      min={min}
      max={max}
      step={step}
      aria-label={`MPPT ${i + 1} ${key}`}
      className={cell}
      value={value[i][key] as number}
      onChange={(e) => set(i, { [key]: Number(e.target.value) } as Partial<Mppt>)}
    />
  );

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs text-slate-400">
          Campo FV: <span className="font-semibold text-slate-100">{fmt(totalKwp, 2)} kWp</span> · DC/AC{' '}
          <span className="font-semibold text-slate-100">{fmt(totalKwp / spec.rated_kw, 2)}</span> · MPPT {spec.mppt_min_v}–{spec.mppt_max_v} V · máx.{' '}
          {spec.dc_max_v} V · {spec.max_input_current_a} A/MPPT
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="Módulo FV para todos los MPPT"
            className={`${cell} w-64`}
            value={value[0]?.module_key ?? ''}
            onChange={(e) => applyAll({ module_key: e.target.value })}
          >
            {modules.map((m) => (
              <option key={m.key} value={m.key}>
                {m.brand} {m.model} ({m.pmax_w} W)
              </option>
            ))}
          </select>
          <Button variant="subtle" onClick={() => onSuggest(value[0]?.module_key ?? modules[0].key)}>
            ✦ Sugerir strings
          </Button>
        </div>
      </div>
      <div className="max-h-72 overflow-auto rounded-lg border border-slate-700/60">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-slate-900 text-left text-[11px] text-slate-500">
            <tr>
              {['MPPT', 'Módulos/string', 'Strings', 'Inclinación °', 'Azimut °', 'Pérdidas %', 'kWp', 'Voc frío', 'Vmp 65 °C', 'Imp', 'Revisión'].map((h) => (
                <th key={h} className="px-2 py-1.5 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {value.map((m, i) => {
              const c = checkMppt(m, modules.find((x) => x.key === m.module_key), spec, site);
              return (
                <tr key={i} className="border-t border-slate-800">
                  <td className="px-2 py-1 text-slate-400">{i + 1}</td>
                  <td className="px-1 py-1">{num(i, 'modules_per_string', 1, 40)}</td>
                  <td className="px-1 py-1">{num(i, 'strings', 0, spec.strings_per_mppt)}</td>
                  <td className="px-1 py-1">{num(i, 'tilt_deg', 0, 90)}</td>
                  <td className="px-1 py-1">{num(i, 'azimuth_deg', 0, 359)}</td>
                  <td className="px-1 py-1">{num(i, 'loss_pct', 0, 30, 0.5)}</td>
                  <td className="px-2 py-1 tabular-nums text-slate-200">{fmt(c.kwp, 2)}</td>
                  <td className="px-2 py-1 tabular-nums text-slate-300">{fmt(c.vocCold, 0)} V</td>
                  <td className="px-2 py-1 tabular-nums text-slate-300">{fmt(c.vmpHot, 0)} V</td>
                  <td className="px-2 py-1 tabular-nums text-slate-300">{fmt(c.current, 1)} A</td>
                  <td className="px-2 py-1">
                    {c.issues.length === 0 ? (
                      <span className="text-slate-500">{m.strings === 0 ? 'sin strings' : 'OK'}</span>
                    ) : (
                      <div className="flex flex-col gap-0.5">
                        {c.issues.map((x) => (
                          <Badge key={x.text} tone={x.tone}>
                            {x.text}
                          </Badge>
                        ))}
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-slate-500">
        Voc frío con la mínima del sitio ({site.temp_min_c} °C − 3 °C). Azimut 180° = sur (hemisferio norte), 0° = norte (hemisferio sur).
      </p>
    </div>
  );
}
