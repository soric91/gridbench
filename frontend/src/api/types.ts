// Mirrors the backend read models (gridbench.engine.snapshot / api.routes).

export type SystemKey = '1P2W' | '1P3W' | '3P3W' | '3P4W' | 'SWER';
export type TransportMode = 'tcp' | 'rtu';

export interface Transport {
  mode: TransportMode;
  unit_id: number;
  host: string;
  tcp_port: number | null;
  serial_port: string | null;
  baudrate: number;
  parity: 'N' | 'E' | 'O';
  stopbits: number;
}

export interface SerialBus {
  id: string;
  name: string;
  device: string;
  baudrate: number;
  parity: 'N' | 'E' | 'O';
  stopbits: number;
  bytesize: number;
  present: boolean;
  devices: number;
}

export interface HostIp {
  ip: string;
  iface: string;
  prefix: number;
}

export interface CommInfo {
  serial_buses: SerialBus[];
  serial_detected: string[];
  ips: HostIp[];
  bauds: number[];
}

export interface InverterSpec {
  key: string;
  brand: string;
  model: string;
  profile: string;
  rated_kw: number;
  max_kw: number;
  max_kva: number;
  ac_phases: number;
  ac_nominal_v: number;
  mppt_count: number;
  strings_per_mppt: number;
  dc_max_v: number;
  mppt_min_v: number;
  mppt_max_v: number;
  start_v: number;
  max_input_current_a: number;
  eta_max: number;
  transports: TransportMode[];
  default_unit_id: number;
  tcp_via: string;
  notes: string;
}

export interface MeterSpec {
  key: string;
  brand: string;
  model: string;
  profile: string;
  systems: SystemKey[];
  max_direct_v_ln: number;
  max_direct_a: number;
  supports_ct: boolean;
  supports_pt: boolean;
  transports: TransportMode[];
  default_unit_id: number;
  default_baud: number;
  default_parity: 'N' | 'E' | 'O';
  notes: string;
}

export interface PvModule {
  key: string;
  brand: string;
  model: string;
  pmax_w: number;
  vmp_v: number;
  imp_a: number;
  voc_v: number;
  isc_a: number;
  gamma_pmax_pct: number;
  beta_voc_pct: number;
  alpha_isc_pct: number;
  noct_c: number;
}

export interface Site {
  key: string;
  name: string;
  latitude: number;
  longitude: number;
  altitude_m: number;
  utc_offset_h: number;
  temp_min_c: number;
  temp_max_c: number;
  cloudiness: number;
  turbidity: number;
  albedo: number;
  grid_freq_hz: number;
  grid_voltage_band_pct: number;
  grid_freq_sigma_hz: number;
}

export type SensorMeasure = 'poa' | 'ghi' | 'ambient' | 'module' | 'body' | 'rh' | 'wind';

export interface SensorSpec {
  key: string;
  brand: string;
  model: string;
  kind: string;
  profile: string;
  measures: SensorMeasure[];
  transports: TransportMode[];
  default_unit_id: number;
  default_baud: number;
  default_parity: 'N' | 'E' | 'O';
  irradiance_class: string;
  notes: string;
  source: string;
}

export interface Station {
  in_service?: boolean;    // false = out of service (kept, not simulated)
  id: string;
  name: string;
  spec_key: string;
  spec: Pick<SensorSpec, 'brand' | 'model' | 'kind' | 'measures' | 'irradiance_class' | 'transports' | 'notes' | 'source'>;
  tilt_deg: number;
  azimuth_deg: number;
  irradiance_wm2: number | null;
  daily_kwh_m2: number | null;
  ghi_wm2: number | null;
  daily_ghi_kwh_m2: number | null;
  ambient_c: number | null;
  module_c: number | null;
  body_c: number | null;
  rh_pct: number | null;
  wind_ms: number | null;
  wind_dir_deg: number | null;
  modbus: ModbusInfo;
}

export interface BessSpec {
  key: string;
  brand: string;
  model: string;
  profile: string;
  chemistry: string;
  energy_kwh: number;
  power_kw: number;
  max_kva: number;
  ac_nominal_v: number;
  cells_series: number;
  eta_roundtrip: number;
  transports: TransportMode[];
  default_unit_id: number;
  tcp_via: string;
  illustrative: boolean;
  notes: string;
}

export type IoKind = 'di' | 'do' | 'ai' | 'ao';

export interface IoModuleSpec {
  key: string;
  kind: IoKind;
  channels: number;
  label: string;
  lo: number;
  hi: number;
  unit: string;
  words: number;
}

export interface RemoteIoSlot {
  slot: number;
  key: string;
  kind: IoKind;
  label: string;
  unit: string;
  lo: number;
  hi: number;
  word: number;
  words: number;
  bit: number | null;
  values: number[];
  raw: number[];
  wired: Record<string, string>;
}

export interface RemoteIo {
  in_service?: boolean;    // false = out of service (kept, not simulated)
  id: string;
  name: string;
  modules: string[];
  slots: RemoteIoSlot[];
  watchdog_10ms: number;
  timeout_s: number;
  fail_action: number;
  tripped: 'watchdog' | 'timeout' | null;
  modbus: ModbusInfo;
}

export interface TransformerSpec {
  key: string;
  brand: string;
  model: string;
  kind: string;
  ratings_kva: number[];
  hv_options_v: number[];
  lv_options_v: number[];
  vector_group: string;
  taps_min: number;
  taps_max: number;
  notes: string;
  source: string;
}

export interface Transformer {
  in_service?: boolean;    // false = out of service (kept, not simulated)
  id: string;
  name: string;
  spec: TransformerSpec;
  kva: number;
  hv_bus_id: string;
  lv_bus_id: string;
  tap: number;
  z_pct: number;
  z_from_nameplate: boolean;
  hv_v: number | null;
  lv_v: number | null;
  energized: boolean;
  p_kw: number;
  q_kvar: number;
  loading_pct: number;
  lv_v_pu: number | null;
  monitor: ThermalMonitor | null;
}

export interface Nt935Settings {
  alarm_c: number;
  trip_c: number;
  ch4_enabled: boolean;
  ch4_alarm_c: number;
  ch4_trip_c: number;
  fan1_enabled: boolean;
  fan2_enabled: boolean;
  fan_int: boolean;
  fan1_on_c: number;
  fan1_off_c: number;
  fan2_on_c: number;
  fan2_off_c: number;
  hfn_h: number;
  fcd: number;
  voting: boolean;
  failsafe_alarm: boolean;
  failsafe_trip: boolean;
  failsafe_fault: boolean;
  out_420: number;
}

export interface ThermalChannel {
  ch: number;
  temp_c: number;
  max_c: number;
  alarm: boolean;
  trip: boolean;
  fault: '' | 'foc' | 'fcc';
  override_c: number | null;
  enabled: boolean;
}

export interface ThermalMonitor {
  model: string;
  mode: 'safe' | 'model';
  modbus: ModbusInfo;
  settings: Nt935Settings;
  channels: ThermalChannel[];
  fan1: boolean;
  fan2: boolean;
  alarm: boolean;
  trip: boolean;
  fault: boolean;
  relays: number;
  out_ma: number;
  wrong_datum: number;
}

export interface Catalog {
  inverters: InverterSpec[];
  batteries: BessSpec[];
  meters: MeterSpec[];
  sensors: SensorSpec[];
  io_modules: IoModuleSpec[];
  switchgear: SwitchgearSpec[];
  transformers: TransformerSpec[];
  modules: PvModule[];
  sites: Site[];
  voltage_presets: { v: number; systems: SystemKey[]; label: string }[];
  systems: { key: SystemKey; label: string }[];
  link_protocol: string;
}

export interface Mppt {
  modules_per_string: number;
  strings: number;
  module_key: string;
  tilt_deg: number;
  azimuth_deg: number;
  loss_pct: number;
}

export interface TrafficDevice {
  id: string;
  name: string;
  kind: string;
  unit_id: number;
  label: string;
  rate: number;      // requests/s, last 10 s
  total: number;
  errors: number;
  last: number;
}

export interface TrafficEntry {
  seq: number;
  t: number;
  sim_time: string;
  device_id: string;
  unit_id: number;
  label: string;
  fc: number;
  address: number;
  count: number;
  values: number[];
  exception: number | null;
  pdu: string;
}

export interface ModbusInfo {
  transport: Transport;
  label: string;
  status: 'listening' | 'stopped' | 'error' | 'detached';
  error: string | null;
  reads: number;
  writes: number;
  errors: number;
  last_access: string | null;
  recent: string[];
  profile: string;
}

export interface GridMessage {
  energized: boolean;
  system: SystemKey;
  nominal_v: number;
  v_ln: number[];
  v_ll: number[];
  frequency_hz: number;
  v_pu: number;
}

export interface LoadConfig {
  peak_kw: number;
  power_factor: number;
  profile: 'residencial' | 'comercial' | 'industrial' | 'constante';
  imbalance_pct: number;
}

export interface Bus {
  in_service?: boolean;    // false = out of service (kept, not simulated)
  id: string;
  fed_by: string | null;   // transformer feeding this LV bus (no utility of its own)
  trafo_kw: number;
  name: string;
  nominal_v: number;
  system: SystemKey;
  frequency_hz: number | null;
  short_circuit_mva: number | null;
  load: LoadConfig;
  energized: boolean;
  voltage_override_pct: number | null;
  frequency_offset_hz: number;
  grid: GridMessage | null;
  load_kw: number;
  load_kvar: number;
  gen_kw: number;
  gen_kvar: number;
  net_kw: number;
  meters: string[];
  inverters: string[];
  breakers: string[];
  batteries: string[];
  bess_kw: number;
  bess_feeder_closed: boolean;
  live: boolean;
  pv_share?: number;       // fraction of this bus's demand met by plant generation
  consumers?: string[];
  pv_feeder_closed: boolean;
}

export type BreakerRole = 'incoming' | 'pv_totalizer' | 'bess_feeder' | 'trafo_feeder';

export interface Breaker {
  in_service?: boolean;    // false = out of service (kept, not simulated)
  id: string;
  name: string;
  bus_id: string;
  role: BreakerRole;
  role_label: string;
  rated_a: number;
  closed: boolean;
  tripped: boolean;
  spring_charged: boolean;
  operations: number;
  current_a: number;
  load_pct: number;
  downstream_live: boolean;
  contacts: { '52a': number; '52b': number; trip: number };
  io: BreakerIoLink | null;
  spec: SwitchgearSpec;
  moving: boolean;
  trip_cause: string;   // '' | 'manual' | 'overcurrent'
  modbus: ModbusInfo | null;   // null: hard-wired reference, no Modbus of its own
}

/** Switching device by datasheet: exactly one control method. */
export interface SwitchgearSpec {
  key: string;
  voltage_class: 'lv' | 'mv';
  brand: string;
  model: string;
  kind: string;
  control: 'hardwired' | 'modbus';
  transports: TransportMode[];
  default_unit_id: number;
  default_baud: number;
  default_parity: 'N' | 'E' | 'O';
  rated_a: number[];
  close_s: number;
  open_s: number;
  min_cycle_s: number;
  maintained_only: boolean;
  can_trip: boolean;
  order_close: string;
  order_open: string;
  contact_closed: string;
  contact_tripped: string;
  legacy: boolean;
  notes: string;
  source: string;
}

/** Hard-wired orders/contacts through a remote I/O coupler; channels are "slot:ch" (ch 0-based). */
export interface BreakerIoLink {
  rio_id: string;
  close_do: string;
  open_do: string | null;
  closed_di: string | null;
  tripped_di: string | null;
}

export interface Connection {
  mode: 'direct' | 'transformer';
  terminal: string;
  terminal_nominal_v: number;
  ratio: number;
  trafo_kva: number;
  phase_index: number | null;
  problem: string | null;
}

export interface Inverter {
  in_service?: boolean;    // false = out of service (kept, not simulated)
  id: string;
  name: string;
  bus_id: string;
  spec: InverterSpec;
  mppts: Mppt[];
  spatial_offset_s: number;
  dc_ac_ratio: number;
  connection: Connection | null;
  state: string;
  state_label: string;
  faults: { code: string; label: string }[];
  grid_check_remaining_s: number;
  ac_power_kw: number;
  dc_power_kw: number;
  reactive_kvar: number;
  power_factor: number;
  v_ac: number[];
  i_ac: number[];
  frequency_hz: number;
  efficiency_pct: number;
  temperature_c: number;
  insulation_mohm: number;
  daily_kwh: number;
  total_kwh: number;
  limit_pct: number;
  on: boolean;
  pf_setpoint: number;
  poa: number[];
  mppt: { v: number; i: number; p_kw: number; voc: number }[];
  modbus: ModbusInfo;
}

export interface Meter {
  in_service?: boolean;    // false = out of service (kept, not simulated)
  id: string;
  name: string;
  bus_id: string;
  spec: MeterSpec;
  ct: string;
  pt: string;
  config: {
    ct_primary_a: number;
    ct_secondary_a: number;
    pt_primary_v: number;
    pt_secondary_v: number;
    transport: Transport;
  };
  v_ln: number[];
  v_ll: number[];
  i: number[];
  i_n: number;
  p_kw: number[];
  q_kvar: number[];
  pf: number[];
  p_total_kw: number;
  q_total_kvar: number;
  s_total_kva: number;
  pf_total: number;
  frequency_hz: number;
  import_kwh: number;
  export_kwh: number;
  import_kvarh: number;
  export_kvarh: number;
  phases: number;
  warnings: string[];
  modbus: ModbusInfo;
}

export type BessStateKey = 'off' | 'standby' | 'charging' | 'discharging' | 'fault' | 'maintenance';
export type BessFaultKey = 'soc_high' | 'soc_low' | 'over_temp' | 'low_insulation' | 'pcs_fault' | 'grid_fault';

export interface BatteryConfigView {
  soc_min_pct: number;
  soc_max_pct: number;
  ramp_pct_per_s: number;
  export_limit_kw: number;
  import_limit_kw: number;
  peak_start_h: number;
  peak_end_h: number;
  reserve_soc_pct: number;
}

/** Battery (BESS). Sign: p_kw > 0 discharges (feeds the bus), p_kw < 0 charges. */
export interface Battery {
  in_service?: boolean;    // false = out of service (kept, not simulated)
  id: string;
  name: string;
  bus_id: string;
  spec: BessSpec;
  config: BatteryConfigView;
  state: BessStateKey;
  state_label: string;
  mode: 'manual' | 'auto';
  on: boolean;
  maintenance: boolean;
  setpoint_kw: number;
  target_kw: number;
  p_kw: number;
  p_dc_kw: number;
  direction: 'charging' | 'discharging' | 'idle';
  soc_pct: number;
  soh_pct: number;
  energy_kwh: number;
  power_kw: number;
  usable_kwh: number;
  cycles: number;
  v_dc: number;
  i_dc: number;
  t_max_c: number;
  t_min_c: number;
  t_avg_c: number;
  max_charge_kw: number;
  max_discharge_kw: number;
  charged_kwh: number;
  discharged_kwh: number;
  daily_charged_kwh: number;
  daily_discharged_kwh: number;
  reconnect_remaining_s: number;
  alarms: { code: BessFaultKey; label: string }[];
  faults: BessFaultKey[];
  injected: BessFaultKey[];
  note: string | null;
  modbus: ModbusInfo;
}

export interface Weather {
  mode: 'auto' | 'manual' | 'clear';
  manual_cover: number;
  cloudiness_override: number | null;
  csi: number;
  ghi: number;
  ghi_clear: number;
  ambient_c: number;
  sun_elevation: number;
  sun_azimuth: number;
  active_clouds: number;
}

export interface PlantState {
  clock: { time: string; speed: number; paused: boolean };
  site: Site;
  weather: Weather;
  buses: Bus[];
  inverters: Inverter[];
  meters: Meter[];
  breakers: Breaker[];
  stations: Station[];
  remote_io?: RemoteIo[];
  transformers?: Transformer[];
  batteries: Battery[];
  consumers?: Consumer[];
  outages?: Outage[];
  balance?: Balance;
  totals: { gen_kw: number; load_kw: number; daily_kwh: number; bess_kw: number; bess_soc_pct: number | null };
}

export interface HistoryPoint {
  t: string;
  gen_kw: number;
  load_kw: number;
  net_kw: number;
  bess_kw?: number;
  ghi: number;
  csi: number;
}

export interface RegisterRow {
  name: string;
  table: 'hr' | 'ir' | 'co' | 'di';
  fc: string;
  address: number;
  address_hex: string;
  dtype: string;
  size: number;
  gain: number;
  unit: string;
  access: 'r' | 'rw' | 'w';
  description: string;
  word_order: string;
  verify: boolean;
  raw: number[];
  value: number | string;
  block: string | null;
}

// ------------------------------------------------------------------ consumers (no Modbus)
export type Starter = 'dol' | 'soft' | 'vfd';

export interface MotorGroup {
  name: string;
  count: number;
  kw: number;
  pf_full: number;
  efficiency: number;
  load_min_pct: number;
  load_max_pct: number;
  starter: Starter;
  on_s: number;
  off_s: number;
  start: string;
  end: string;
}

export interface CapacitorBank {
  mode: 'off' | 'fixed' | 'auto';
  kvar: number;
  steps: number;
  target_pf: number;
  step_delay_s: number;
}

export interface ReactiveWindow {
  kind: 'inductive' | 'capacitive';
  start: string;
  end: string;
  kvar_min: number;
  kvar_max: number;
  change_s: number;
}

export type ConsumerKind = 'residencial' | 'comercial' | 'industrial' | 'constante';
export type ConsumerPhase = '3P' | 'A' | 'B' | 'C';

export interface ConsumerConfig {
  name: string;
  bus_id: string;
  kind: ConsumerKind;
  phase: ConsumerPhase;
  min_kw: number;
  max_kw: number;
  peak_kw: number;
  pf_general: number;
  variation_s: number;
  variability_pct: number;
  motors: MotorGroup[];
  capacitors: CapacitorBank;
  windows: ReactiveWindow[];
  enabled: boolean;
}

/** Load (P > 0 imported). Q > 0 inductive (quadrant I), Q < 0 capacitive (quadrant IV). */
export interface Consumer extends ConsumerConfig {
  id: string;
  p_kw: number;
  q_kvar: number;
  s_kva: number;
  pf: number;
  quadrant: 0 | 1 | 2 | 3 | 4;
  character: 'inductivo' | 'capacitivo' | 'resistivo';
  parts: Record<'general' | 'motors' | 'windows' | 'capacitors', { p_kw: number; q_kvar: number }>;
  motors_running: number;
  caps_on: number;
  limited: boolean;
  pv_kw: number;     // served by plant generation (nearest source first)
  grid_kw: number;   // served by the utility
}

export interface ConsumerPreset {
  group: string;
  label: string;
  desc: string;
  ref_kw: number;
  cfg: Partial<ConsumerConfig>;
}

/** An item out of service and what it does to the rest of the plant. */
export interface Outage {
  id: string;
  kind: 'bus' | 'inverter' | 'meter' | 'breaker' | 'transformer' | 'battery' | 'station' | 'remote_io' | 'consumer';
  kind_label: string;
  name: string;
  level: 'alarm' | 'warning' | 'ok';
  effects: string[];
}

/** Plant energy balance at the utility boundary. grid_kw: + import / − export. */
export interface Balance {
  gen_kw: number;
  load_kw: number;
  grid_kw: number;
  bess_kw: number;
  self_kw: number;
  self_pct_load: number | null;   // share of the load met on site
  self_pct_gen: number | null;    // share of on-site generation used on site
  day: {
    gen_kwh: number; load_kwh: number; import_kwh: number; export_kwh: number; self_kwh: number;
    bess_charge_kwh: number; bess_discharge_kwh: number;
  };
}
