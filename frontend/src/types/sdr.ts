export interface DeviceInfo {
  serial: string;
  name: string;
  manufacturer: string;
  model: string;
  driver: string;
  driver_status: string;
  usb_status: string;
  is_simulated: boolean;
}

export interface RangeSpec {
  min: number;
  max: number;
  step: number;
}

export interface DeviceCapabilities {
  tx_supported: boolean;
  rx_supported: boolean;
  tx_channels: number;
  rx_channels: number;
  freq_range_hz: RangeSpec;
  sample_rate_range_hz: RangeSpec;
  bandwidth_range_hz: RangeSpec;
  tx_gain_range_db: RangeSpec | null;
  rx_gain_range_db: RangeSpec | null;
  max_analog_bandwidth_hz: number;
  tx_antennas: string[];
  rx_antennas: string[];
  max_usb_rate_hz: number;
  notes: string[];
}

export interface StreamStatus {
  active: boolean;
  direction: 'tx' | 'rx' | null;
  sample_rate_hz: number;
  center_freq_hz: number;
  bandwidth_hz: number;
  gain_db: number;
  underruns: number;
  overflows: number;
  samples_transferred: number;
  last_error: string | null;
}

export interface SafetyState {
  cabled_attenuated_confirmed: boolean;
  attenuation_db: number;
  required_min_attenuation_db: number;
  authorized_frequency_confirmed: boolean;
  armed: boolean;
  rf_path_safe: boolean;
  rf_path_message: string;
}

export interface HardwareSnapshot {
  discovered: DeviceInfo[];
  connected: string[];
  tx_serial: string | null;
  rx_serial: string | null;
  tx_status: StreamStatus | null;
  rx_status: StreamStatus | null;
  safety: SafetyState;
  drivers: Record<string, { available: boolean; status: string }>;
}

export interface TxTelemetry {
  status: string;
  progress_pct: number;
  packets_transmitted: number;
  bytes_transmitted: number;
  data_rate_bps: number;
  elapsed_s: number;
  underruns: number;
  last_error: string | null;
  waveform_preview_i: number[];
  waveform_preview_q: number[];
  last_sha256: string | null;
}

export interface RxTelemetry {
  status: string;
  signal_detected: boolean;
  received_packets: number;
  valid_packets: number;
  invalid_packets: number;
  crc_failures: number;
  duplicate_packets: number;
  missing_sequences: number[];
  rssi_dbfs: number | null;
  noise_floor_dbfs: number | null;
  snr_db: number | null;
  cfo_hz_est: number | null;
  overflows: number;
  reconstructed_bytes: number;
  last_error: string | null;
  spectrum_freqs_hz: number[];
  spectrum_db: number[];
  waveform_i: number[];
  waveform_q: number[];
  constellation: Array<{ i: number; q: number }>;
}

export interface PacketRecord {
  timestamp: number;
  seq_id: number;
  payload_type: string;
  length: number;
  crc_valid: boolean;
  duplicate: boolean;
  preview: string;
}

export interface ReconstructedFile {
  transfer_id: string;
  filename: string;
  total_chunks: number;
  received_chunks: number;
  total_size: number;
  expected_sha256: string;
  actual_sha256: string | null;
  integrity_ok: boolean;
  complete: boolean;
  data_base64: string | null;
}

export interface ValidationTestResult {
  id: string;
  name: string;
  category: string;
  state: 'PASS' | 'FAIL' | 'WARNING' | 'NOT RUN' | 'HARDWARE UNAVAILABLE';
  duration_ms: number;
  summary: string;
  details: Record<string, unknown>;
  diagnostic: string | null;
}

export interface ValidationReport {
  test_id: string;
  timestamp: string;
  final_result: string;
  original_file_hash: string | null;
  received_file_hash: string | null;
  metrics: {
    tx_packet_count: number;
    rx_packet_count: number;
    valid_packet_count: number;
    crc_failures: number;
    lost_packets: number;
    per: number | null;
    ber: number | null;
    throughput_bps: number | null;
    latency_ms: number | null;
    underruns: number;
    overflows: number;
  };
  tests: ValidationTestResult[];
  failure_diagnostics: Array<{ test: string; state: string; diagnostic: string }>;
}

export interface RadioConfigPayload {
  center_freq_hz: number;
  sample_rate_hz: number;
  bandwidth_hz: number;
  tx_gain_db: number;
  rx_gain_db: number;
  modulation: string;
  samples_per_symbol: number;
  bt: number;
  rolloff: number;
  packet_size: number;
  inter_packet_ms: number;
  use_fec: boolean;
}
