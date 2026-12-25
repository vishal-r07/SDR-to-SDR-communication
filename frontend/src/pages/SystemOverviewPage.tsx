import React from 'react';
import { Activity, Cpu, Radio, ShieldCheck, ShieldAlert } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import type { HardwareSnapshot, RadioConfigPayload, RxTelemetry, TxTelemetry, ValidationReport } from '../types/sdr';

interface Props {
  hardware: HardwareSnapshot | null;
  tx: TxTelemetry | null;
  rx: RxTelemetry | null;
  config: RadioConfigPayload | null;
  latestValidation: ValidationReport | null;
  wsConnected: boolean;
}

export function SystemOverviewPage({ hardware, tx, rx, config, latestValidation, wsConnected }: Props) {
  const txDev = hardware?.discovered.find((d) => d.serial === hardware.tx_serial) || null;
  const rxDev = hardware?.discovered.find((d) => d.serial === hardware.rx_serial) || null;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
          <div className="flex items-center justify-between text-xs text-slate-400 mb-2">
            <span>TELEMETRY LINK</span>
            <Activity className="w-4 h-4 text-sky-400" />
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge state={wsConnected ? 'CONNECTED' : 'DISCONNECTED'} />
            <span className="text-xs font-mono text-slate-400">WebSocket</span>
          </div>
        </div>

        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
          <div className="flex items-center justify-between text-xs text-slate-400 mb-2">
            <span>RF SAFETY GATE</span>
            {hardware?.safety.rf_path_safe ? (
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
            ) : (
              <ShieldAlert className="w-4 h-4 text-amber-400" />
            )}
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge state={hardware?.safety.rf_path_safe ? 'VERIFIED' : 'UNVERIFIED'} />
            <span className="text-xs font-mono text-slate-400">
              {hardware?.safety.armed ? 'TX ARMED' : 'TX SAFE'}
            </span>
          </div>
        </div>

        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
          <div className="flex items-center justify-between text-xs text-slate-400 mb-2">
            <span>ACTIVE MODEM / RF</span>
            <Radio className="w-4 h-4 text-sky-400" />
          </div>
          <div className="font-mono text-sm text-slate-100">
            {config ? `${(config.center_freq_hz / 1e6).toFixed(3)} MHz · ${config.modulation}` : '—'}
          </div>
          <div className="text-xs font-mono text-slate-400">
            {config ? `${(config.sample_rate_hz / 1e6).toFixed(2)} MSps · ${config.samples_per_symbol} sps` : ''}
          </div>
        </div>

        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
          <div className="flex items-center justify-between text-xs text-slate-400 mb-2">
            <span>LATEST VALIDATION</span>
            <Cpu className="w-4 h-4 text-sky-400" />
          </div>
          {latestValidation ? (
            <div className="flex items-center gap-2">
              <StatusBadge state={latestValidation.final_result} />
              <span className="text-xs font-mono text-slate-400 truncate">{latestValidation.test_id}</span>
            </div>
          ) : (
            <span className="text-xs font-mono text-slate-500">NO VALIDATION RUN YET</span>
          )}
        </div>
      </div>

      {/* Dual Device Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-5">
          <div className="flex items-center justify-between border-b border-graphite-700 pb-3 mb-4">
            <div>
              <h2 className="text-sm font-semibold tracking-wider text-slate-200 uppercase">Transmitter SDR (TX)</h2>
              <p className="text-xs font-mono text-slate-400">{txDev ? `${txDev.model} · S/N ${txDev.serial}` : 'Not Assigned'}</p>
            </div>
            <StatusBadge state={tx?.status || 'idle'} />
          </div>
          <dl className="grid grid-cols-2 gap-y-2 text-xs font-mono">
            <dt className="text-slate-400">Driver</dt>
            <dd className="text-slate-200">{txDev ? `${txDev.driver.toUpperCase()} (${txDev.driver_status})` : '—'}</dd>
            <dt className="text-slate-400">TX Frequency</dt>
            <dd className="text-slate-200">{hardware?.tx_status ? `${(hardware.tx_status.center_freq_hz / 1e6).toFixed(3)} MHz` : '—'}</dd>
            <dt className="text-slate-400">Sample Rate</dt>
            <dd className="text-slate-200">{hardware?.tx_status ? `${(hardware.tx_status.sample_rate_hz / 1e6).toFixed(3)} MSps` : '—'}</dd>
            <dt className="text-slate-400">Packets / Bytes</dt>
            <dd className="text-slate-200">{tx ? `${tx.packets_transmitted} pkts / ${tx.bytes_transmitted} B` : '0'}</dd>
            <dt className="text-slate-400">Underruns</dt>
            <dd className={tx && tx.underruns > 0 ? 'text-rose-400' : 'text-emerald-400'}>{tx?.underruns ?? 0}</dd>
          </dl>
        </div>

        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-5">
          <div className="flex items-center justify-between border-b border-graphite-700 pb-3 mb-4">
            <div>
              <h2 className="text-sm font-semibold tracking-wider text-slate-200 uppercase">Receiver SDR (RX)</h2>
              <p className="text-xs font-mono text-slate-400">{rxDev ? `${rxDev.model} · S/N ${rxDev.serial}` : 'Not Assigned'}</p>
            </div>
            <StatusBadge state={rx?.status || 'idle'} />
          </div>
          <dl className="grid grid-cols-2 gap-y-2 text-xs font-mono">
            <dt className="text-slate-400">Driver</dt>
            <dd className="text-slate-200">{rxDev ? `${rxDev.driver.toUpperCase()} (${rxDev.driver_status})` : '—'}</dd>
            <dt className="text-slate-400">Signal Detected</dt>
            <dd className={rx?.signal_detected ? 'text-emerald-400' : 'text-slate-400'}>{rx?.signal_detected ? 'YES' : 'NO'}</dd>
            <dt className="text-slate-400">RSSI / SNR</dt>
            <dd className="text-slate-200">{rx?.rssi_dbfs != null ? `${rx.rssi_dbfs} dBFS / ${rx.snr_db} dB` : '—'}</dd>
            <dt className="text-slate-400">Valid / CRC Fail</dt>
            <dd className="text-slate-200">{rx ? `${rx.valid_packets} valid / ${rx.crc_failures} CRC fail` : '0'}</dd>
            <dt className="text-slate-400">Overflows</dt>
            <dd className={rx && rx.overflows > 0 ? 'text-rose-400' : 'text-emerald-400'}>{rx?.overflows ?? 0}</dd>
          </dl>
        </div>
      </div>
    </div>
  );
}
