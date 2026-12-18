import type { BessFaultKey, CommInfo, ConsumerConfig, ConsumerPreset, BreakerIoLink, Catalog, HistoryPoint, Mppt, Nt935Settings, PlantState, RegisterRow, TrafficDevice, TrafficEntry, Transport } from './types';

export class ApiError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* body without JSON */
    }
    throw new ApiError(detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

const send = <T>(method: string, path: string, body?: unknown) =>
  request<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export interface BusCreate {
  name: string;
  nominal_v: number;
  system: string;
  load: { peak_kw: number; power_factor: number; profile: string; imbalance_pct: number };
}

export interface MeterCreate {
  name: string;
  spec_key: string;
  transport: Partial<Transport> | null;
  ct_primary_a: number;
  ct_secondary_a: number;
  pt_primary_v: number;
  pt_secondary_v: number;
}

export interface InverterCreate {
  spec_key: string;
  bus_id: string;
  count: number;
  name: string | null;
  mppts: Mppt[] | null;
  transport: Partial<Transport> | null;
  /** count > 1: same TCP port for all (gateway) with consecutive unit ids */
  share_port?: boolean;
}

export interface BreakerCreate {
  name: string | null;
  spec_key: string;
  role: 'incoming' | 'pv_totalizer' | 'bess_feeder' | 'trafo_feeder';
  rated_a: number;
  transport: Partial<Transport> | null;
  io?: BreakerIoLink | null;
}

export interface StationCreate {
  spec_key: string;
  name: string | null;
  tilt_deg: number | null;
  azimuth_deg: number | null;
  transport: Partial<Transport> | null;
}

export interface RemoteIoCreate {
  name: string | null;
  modules: string[];
  watchdog_10ms: number;
  timeout_s: number;
  fail_action: number;
  transport: Partial<Transport>;
}

export interface SerialBusBody {
  name: string;
  device: string;
  baudrate: number;
  parity: 'N' | 'E' | 'O';
  stopbits: number;
  bytesize: number;
}

export interface TransformerCreate {
  spec_key: string;
  name: string | null;
  kva: number;
  hv_bus_id: string;
  lv_bus_id: string;
  tap: number;
  z_pct: number | null;
  monitor_transport?: Partial<Transport> | null;
  monitor_settings?: Nt935Settings | null;
  monitor_mode?: 'safe' | 'model';
}

export interface BatteryCreate {
  spec_key: string;
  bus_id: string;
  name: string | null;
  energy_kwh: number | null;
  power_kw: number | null;
  soc_pct: number;
  soh_pct: number;
  transport: Partial<Transport> | null;
}

export interface BatteryCommand {
  mode?: 'manual' | 'auto';
  /** + discharge / − charge; switches to manual */
  setpoint_kw?: number;
  on?: boolean;
  maintenance?: boolean;
  inject_fault?: BessFaultKey;
  clear_fault?: BessFaultKey;
  clear_all_faults?: boolean;
}

export type BreakerAction = 'close' | 'open' | 'reset' | 'trip';

export const api = {
  catalog: () => request<Catalog>('/catalog'),
  state: () => request<PlantState>('/state'),
  history: (scope: 'recent' | 'day' = 'recent') => request<HistoryPoint[]>(`/history?scope=${scope}`),
  traffic: (devices: string[], since: number, errorsOnly: boolean) =>
    request<{ last_seq: number; devices: TrafficDevice[]; entries: TrafficEntry[] }>(
      `/modbus/traffic?devices=${encodeURIComponent(devices.join(','))}&since=${since}&limit=500&errors_only=${errorsOnly}`),
  clearTraffic: () => send('DELETE', '/modbus/traffic'),
  serialPorts: () => request<{ device: string; description: string }[]>('/serial-ports'),
  comm: () => request<CommInfo>('/comm'),
  addSerialBus: (body: SerialBusBody) => send('POST', '/comm/serial-buses', body),
  updateSerialBus: (id: string, body: SerialBusBody) => send('PUT', `/comm/serial-buses/${id}`, body),
  deleteSerialBus: (id: string) => send('DELETE', `/comm/serial-buses/${id}`),
  registers: (id: string) =>
    request<{ profile: string; unit_id: number; rows: RegisterRow[] }>(`/devices/${id}/registers`),
  design: (specKey: string, moduleKey?: string) =>
    request<Mppt[]>(`/design/${specKey}${moduleKey ? `?module_key=${moduleKey}` : ''}`),

  setClock: (body: { time?: string; speed?: number; paused?: boolean }) => send('PUT', '/clock', body),
  setSite: (site: unknown) => send('PUT', '/site', site),
  setWeather: (body: { mode: string; manual_cover: number; cloudiness_override: number | null }) =>
    send('PUT', '/weather', body),
  injectCloud: (opacity: number, duration_s: number) =>
    send('POST', '/weather/cloud', { opacity, duration_s }),

  createBus: (body: BusCreate) => send<{ id: string }>('POST', '/buses', body),
  updateBus: (id: string, patch: Record<string, unknown>) => send('PATCH', `/buses/${id}`, patch),
  energize: (id: string, on: boolean) => send('POST', `/buses/${id}/energize`, { on }),
  deleteBus: (id: string) => send('DELETE', `/buses/${id}`),

  addMeter: (busId: string, body: MeterCreate) => send('POST', `/buses/${busId}/meters`, body),
  updateMeter: (id: string, body: MeterCreate) => send('PUT', `/meters/${id}`, body),
  deleteMeter: (id: string) => send('DELETE', `/meters/${id}`),

  addInverters: (body: InverterCreate) => send('POST', '/inverters', body),
  updateInverter: (id: string, patch: Record<string, unknown>) =>
    send('PATCH', `/inverters/${id}`, patch),
  command: (id: string, body: { on?: boolean; limit_pct?: number; pf_setpoint?: number }) =>
    send('POST', `/inverters/${id}/command`, body),
  deleteInverter: (id: string) => send('DELETE', `/inverters/${id}`),

  addBreaker: (busId: string, body: BreakerCreate) => send('POST', `/buses/${busId}/breakers`, body),
  updateBreaker: (id: string, body: BreakerCreate) => send('PUT', `/breakers/${id}`, body),
  commandBreaker: (id: string, action: BreakerAction) => send('POST', `/breakers/${id}/command`, { action }),
  deleteBreaker: (id: string) => send('DELETE', `/breakers/${id}`),
  addBattery: (body: BatteryCreate) => send('POST', '/batteries', body),
  updateBattery: (id: string, patch: Record<string, unknown>) => send('PATCH', `/batteries/${id}`, patch),
  commandBattery: (id: string, body: BatteryCommand) => send('POST', `/batteries/${id}/command`, body),
  deleteBattery: (id: string) => send('DELETE', `/batteries/${id}`),
  consumerPresets: () => send<Record<string, ConsumerPreset>>('GET', '/consumers/presets'),
  addConsumer: (body: Partial<ConsumerConfig> & { preset?: string; power_kw?: number }) => send('POST', '/consumers', body),
  updateConsumer: (id: string, patch: Partial<ConsumerConfig>) => send('PATCH', `/consumers/${id}`, patch),
  deleteConsumer: (id: string) => send('DELETE', `/consumers/${id}`),
  setService: (id: string, in_service: boolean) => send<Record<string, unknown>>('POST', `/devices/${id}/service`, { in_service }),
  resetPlant: (keep_site: boolean) => send<{ summary: Record<string, number> }>('POST', '/scenario/reset', { keep_site }),
  importPlant: (password: string, data: string) =>
    send<{ name: string; saved_at: string; summary: Record<string, number> }>('POST', '/scenario/import', { password, data }),
  addStation: (body: StationCreate) => send('POST', '/stations', body),
  updateStation: (id: string, body: StationCreate) => send('PUT', `/stations/${id}`, body),
  deleteStation: (id: string) => send('DELETE', `/stations/${id}`),
  addTransformer: (body: TransformerCreate) => send('POST', '/transformers', body),
  updateTransformer: (id: string, body: TransformerCreate) => send('PUT', `/transformers/${id}`, body),
  deleteTransformer: (id: string) => send('DELETE', `/transformers/${id}`),
  addTransformerBelow: (mvBusId: string, body: {
    spec_key: string; name: string | null; kva: number; lv_v: number; lv_system: string; lv_name: string | null;
    tap: number; z_pct: number | null; monitor_transport: Partial<Transport> | null; monitor_mode: 'safe' | 'model';
  }) => send('POST', `/buses/${mvBusId}/transformers`, body),
  setMonitorChannel: (id: string, body: { channel: number; fault: string; override_c: number | null }) =>
    send('PUT', `/transformers/${id}/monitor/channel`, body),
  setMonitorMode: (id: string, mode: 'safe' | 'model', clearOverrides = false) =>
    send('PUT', `/transformers/${id}/monitor/mode`, { mode, clear_overrides: clearOverrides }),
  addRemoteIo: (body: RemoteIoCreate) => send('POST', '/remote-io', body),
  updateRemoteIo: (id: string, body: RemoteIoCreate) => send('PUT', `/remote-io/${id}`, body),
  deleteRemoteIo: (id: string) => send('DELETE', `/remote-io/${id}`),
  setRemoteIoInput: (id: string, slot: number, channel: number, value: number) =>
    send('PUT', `/remote-io/${id}/input`, { slot, channel, value }),
};

export function wsUrl(path: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${proto}://${window.location.host}${path}`;
}

/** Encrypted plant file (.gbsim): returns the bytes and the server-suggested file name. */
export async function exportPlant(body: { password: string; name: string; include_clock: boolean }): Promise<{ blob: Blob; filename: string }> {
  const res = await fetch('/api/scenario/export', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === 'string' ? j.detail : 'Datos inválidos (contraseña de al menos 8 caracteres)';
    } catch {
      /* body without JSON */
    }
    throw new ApiError(detail);
  }
  const cd = res.headers.get('content-disposition') ?? '';
  const filename = /filename="([^"]+)"/.exec(cd)?.[1] ?? 'gridbench.gbsim';
  return { blob: await res.blob(), filename };
}
