import React from 'react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { RxTelemetry, TxTelemetry } from '../types/sdr';

interface Props {
  tx: TxTelemetry | null;
  rx: RxTelemetry | null;
}

export function SignalAnalyzerPage({ tx, rx }: Props) {
  const spectrumData =
    rx?.spectrum_freqs_hz.map((f, idx) => ({
      freq_khz: Number((f / 1e3).toFixed(1)),
      db: rx.spectrum_db[idx] ?? -120,
    })) || [];

  const rxWaveData =
    rx?.waveform_i.map((val, idx) => ({
      n: idx,
      i: val,
      q: rx.waveform_q[idx] ?? 0,
    })) || [];

  const txWaveData =
    tx?.waveform_preview_i.map((val, idx) => ({
      n: idx,
      i: val,
      q: tx.waveform_preview_q[idx] ?? 0,
    })) || [];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-5 gap-4 text-xs font-mono">
        <div className="bg-graphite-900 border border-graphite-700 rounded p-3">
          <div className="text-slate-400">RSSI (Measured)</div>
          <div className="text-base text-slate-100">{rx?.rssi_dbfs != null ? `${rx.rssi_dbfs} dBFS` : 'N/A'}</div>
        </div>
        <div className="bg-graphite-900 border border-graphite-700 rounded p-3">
          <div className="text-slate-400">Noise Floor (Est.)</div>
          <div className="text-base text-slate-100">{rx?.noise_floor_dbfs != null ? `${rx.noise_floor_dbfs} dBFS` : 'N/A'}</div>
        </div>
        <div className="bg-graphite-900 border border-graphite-700 rounded p-3">
          <div className="text-slate-400">SNR (Est.)</div>
          <div className="text-base text-emerald-400">{rx?.snr_db != null ? `${rx.snr_db} dB` : 'N/A'}</div>
        </div>
        <div className="bg-graphite-900 border border-graphite-700 rounded p-3">
          <div className="text-slate-400">CFO (Est.)</div>
          <div className="text-base text-sky-400">{rx?.cfo_hz_est != null ? `${rx.cfo_hz_est} Hz` : 'N/A'}</div>
        </div>
        <div className="bg-graphite-900 border border-graphite-700 rounded p-3">
          <div className="text-slate-400">Signal Detect</div>
          <div className={`text-base ${rx?.signal_detected ? 'text-emerald-400' : 'text-slate-500'}`}>
            {rx?.signal_detected ? 'LOCKED / ACTIVE' : 'IDLE'}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* RX Frequency Spectrum */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300 mb-3">RX Baseband Spectrum (FFT)</h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={spectrumData}>
                <CartesianGrid stroke="#242e3f" strokeDasharray="3 3" />
                <XAxis dataKey="freq_khz" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} domain={[-120, 0]} />
                <Tooltip contentStyle={{ backgroundColor: '#11161f', borderColor: '#242e3f', fontSize: 12 }} />
                <Line type="monotone" dataKey="db" stroke="#38bdf8" dot={false} strokeWidth={1.5} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* IQ Constellation */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300 mb-3">RX IQ Constellation</h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart>
                <CartesianGrid stroke="#242e3f" strokeDasharray="3 3" />
                <XAxis type="number" dataKey="i" name="I" domain={[-1.2, 1.2]} stroke="#94a3b8" fontSize={11} />
                <YAxis type="number" dataKey="q" name="Q" domain={[-1.2, 1.2]} stroke="#94a3b8" fontSize={11} />
                <Scatter data={rx?.constellation || []} fill="#10b981" isAnimationActive={false} />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* RX Time-Domain Waveform */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300 mb-3">RX Captured IQ Waveform</h3>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={rxWaveData}>
                <CartesianGrid stroke="#242e3f" strokeDasharray="3 3" />
                <XAxis dataKey="n" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} domain={[-1, 1]} />
                <Line type="monotone" dataKey="i" stroke="#10b981" dot={false} strokeWidth={1.3} isAnimationActive={false} />
                <Line type="monotone" dataKey="q" stroke="#f59e0b" dot={false} strokeWidth={1.3} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* TX Time-Domain Waveform */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300 mb-3">TX Generated IQ Waveform</h3>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={txWaveData}>
                <CartesianGrid stroke="#242e3f" strokeDasharray="3 3" />
                <XAxis dataKey="n" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} domain={[-1, 1]} />
                <Line type="monotone" dataKey="i" stroke="#38bdf8" dot={false} strokeWidth={1.3} isAnimationActive={false} />
                <Line type="monotone" dataKey="q" stroke="#a855f7" dot={false} strokeWidth={1.3} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </div>
  );
}
