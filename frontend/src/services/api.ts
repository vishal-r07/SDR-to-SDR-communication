import type {
  DeviceCapabilities,
  DeviceInfo,
  HardwareSnapshot,
  PacketRecord,
  RadioConfigPayload,
  ReconstructedFile,
  RxTelemetry,
  TxTelemetry,
  ValidationReport,
} from '../types/sdr';

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, options);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      // ignore parse error
    }
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  health: () =>
    request<{
      status: string;
      supported_modulations: string[];
      hardware: HardwareSnapshot;
      tx: TxTelemetry;
      rx: RxTelemetry;
      active_config: RadioConfigPayload;
    }>('/api/health'),

  diagnostics: () => request<{ host: Record<string, unknown>; drivers: Record<string, unknown>; hardware: HardwareSnapshot }>('/api/diagnostics'),

  discoverDevices: (includeSimulated = false) =>
    request<{ devices: DeviceInfo[]; snapshot: HardwareSnapshot }>(
      `/api/devices?include_simulated=${includeSimulated}`
    ),

  getCapabilities: (serial: string) =>
    request<{ serial: string; capabilities: DeviceCapabilities }>(`/api/devices/${encodeURIComponent(serial)}/capabilities`),

  connectDevice: (serial: string, role?: 'tx' | 'rx') =>
    request<{ device: DeviceInfo; capabilities: DeviceCapabilities; snapshot: HardwareSnapshot }>('/api/devices/connect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ serial, role }),
    }),

  disconnectDevice: (serial: string) =>
    request<{ disconnected: string; snapshot: HardwareSnapshot }>('/api/devices/disconnect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ serial }),
    }),

  confirmSafety: (payload: {
    cabled_attenuated_confirmed: boolean;
    attenuation_db: number;
    tx_max_power_dbm: number;
    rx_max_input_dbm: number;
    authorized_frequency_confirmed: boolean;
  }) =>
    request<{ rf_path_safe: boolean; message: string; snapshot: HardwareSnapshot }>('/api/safety/confirm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  configure: (payload: RadioConfigPayload) =>
    request<{ status: string; hardware_result: Record<string, unknown>; config: RadioConfigPayload }>('/api/configure', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  armTx: (armed: boolean) =>
    request<{ armed: boolean; status: string }>('/api/transmitter/arm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ armed }),
    }),

  stopTx: () => request<{ status: string }>('/api/transmitter/stop', { method: 'POST' }),
  startRx: () => request<{ status: string }>('/api/receiver/start', { method: 'POST' }),
  stopRx: () => request<{ status: string }>('/api/receiver/stop', { method: 'POST' }),
  resetRx: () => request<{ status: string }>('/api/receiver/reset', { method: 'POST' }),

  transmitText: (text: string, useFec?: boolean) =>
    request<{ packets: number; bytes: number; sha256: string }>('/api/transmit/text', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, use_fec: useFec }),
    }),

  transmitBinary: (mode: 'hex' | 'base64' | 'byte_array', data: string, useFec?: boolean) =>
    request<{ packets: number; bytes: number; sha256: string }>('/api/transmit/binary', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode, data, use_fec: useFec }),
    }),

  transmitFile: (file: File, useFec = false) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('use_fec', String(useFec));
    return request<{ packets: number; bytes: number; sha256: string; filename: string }>('/api/transmit/file', {
      method: 'POST',
      body: fd,
    });
  },

  transmitIqFile: (file: File, sampleRateHz: number) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('sample_rate_hz', String(sampleRateHz));
    return request<{ samples_sent: number; sample_rate_hz: number }>('/api/transmit/iq', {
      method: 'POST',
      body: fd,
    });
  },

  getPackets: () =>
    request<{
      packets: PacketRecord[];
      reconstructed_text: string;
      reconstructed_text_sha256: string | null;
      reconstructed_binary_hex: string;
      reconstructed_binary_sha256: string | null;
      files: ReconstructedFile[];
    }>('/api/receiver/packets'),

  runValidation: (stressPackets = 20, stressPayloadBytes = 256) =>
    request<ValidationReport>('/api/validation/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ stress_packets: stressPackets, stress_payload_bytes: stressPayloadBytes }),
    }),

  listValidations: () =>
    request<{ reports: Array<{ test_id: string; created_at: string; mode: string; final_result: string }> }>('/api/validation'),

  getValidation: (testId: string) => request<ValidationReport>(`/api/validation/${encodeURIComponent(testId)}`),

  getLogs: (limit = 200) =>
    request<{
      recent: Array<{ timestamp: string; level: string; category: string; message: string }>;
      persisted: Array<{ id: number; created_at: string; level: string; category: string; message: string }>;
    }>(`/api/logs?limit=${limit}`),

  usrpLinkState: () => request<Record<string, unknown>>('/api/usrp-link/state'),

  usrpLinkStart: (payload: {
    role: 'both' | 'tx' | 'rx';
    freq_mhz: number;
    tx_gain: number;
    rx_gain: number;
    include_simulated?: boolean;
  }) =>
    request<{ ok: boolean; state: Record<string, unknown> }>('/api/usrp-link/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  usrpLinkStop: () => request<{ ok: boolean; state: Record<string, unknown> }>('/api/usrp-link/stop', { method: 'POST' }),

  usrpLinkConfig: (payload: { freq_mhz: number; tx_gain: number; rx_gain: number }) =>
    request<{ ok: boolean; state: Record<string, unknown> }>('/api/usrp-link/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  usrpLinkSend: (message: string, repeats = 3) =>
    request<{ ok: boolean; entry: Record<string, unknown> }>('/api/usrp-link/send', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, repeats }),
    }),

  usrpLinkClear: () => request<{ ok: boolean }>('/api/usrp-link/clear', { method: 'POST' }),
};
