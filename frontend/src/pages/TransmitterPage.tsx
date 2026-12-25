import React, { useState } from 'react';
import { Send, Shield, Square } from 'lucide-react';
import { api } from '../services/api';
import { StatusBadge } from '../components/StatusBadge';
import type { HardwareSnapshot, RadioConfigPayload, TxTelemetry } from '../types/sdr';

interface Props {
  config: RadioConfigPayload;
  onConfigChange: (c: RadioConfigPayload) => void;
  hardware: HardwareSnapshot | null;
  tx: TxTelemetry | null;
  supportedModulations: string[];
}

export function TransmitterPage({ config, onConfigChange, hardware, tx, supportedModulations }: Props) {
  const [mode, setMode] = useState<'text' | 'file' | 'binary' | 'iq'>('text');
  const [textInput, setTextInput] = useState('HELLO SDR COMMUNICATION SYSTEM');
  const [binMode, setBinMode] = useState<'hex' | 'base64' | 'byte_array'>('hex');
  const [binInput, setBinInput] = useState('48 45 4C 4C 4F 20 53 44 52');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [iqRate, setIqRate] = useState(1_000_000);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const applyConfig = async () => {
    setErr(null);
    setStatusMsg(null);
    try {
      await api.configure(config);
      setStatusMsg('RF & Modem configuration applied to TX and RX SDRs.');
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const toggleArm = async () => {
    setErr(null);
    try {
      const next = !(hardware?.safety.armed ?? false);
      await api.armTx(next);
      setStatusMsg(next ? 'Transmitter ARMED.' : 'Transmitter disarmed.');
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const handleTransmit = async () => {
    setErr(null);
    setStatusMsg(null);
    try {
      if (mode === 'text') {
        const res = await api.transmitText(textInput, config.use_fec);
        setStatusMsg(`Transmitting ${res.bytes} bytes in ${res.packets} packet(s). SHA-256: ${res.sha256}`);
      } else if (mode === 'binary') {
        const res = await api.transmitBinary(binMode, binInput, config.use_fec);
        setStatusMsg(`Transmitting ${res.bytes} binary bytes (${res.packets} pkt). SHA-256: ${res.sha256}`);
      } else if (mode === 'file') {
        if (!selectedFile) throw new Error('Select a file to transmit.');
        const res = await api.transmitFile(selectedFile, config.use_fec);
        setStatusMsg(`Transmitting '${res.filename}' (${res.bytes} B, ${res.packets} chunks). SHA-256: ${res.sha256}`);
      } else if (mode === 'iq') {
        if (!selectedFile) throw new Error('Select a .cfile IQ file.');
        const res = await api.transmitIqFile(selectedFile, iqRate);
        setStatusMsg(`Sent ${res.samples_sent} complex64 IQ samples @ ${res.sample_rate_hz} Hz.`);
      }
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      {/* RF & Modem Configuration */}
      <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-5 space-y-4">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-200">RF & Modem Configuration</h2>
        <div className="space-y-3 text-xs">
          <div>
            <label className="block text-slate-400 mb-1">Center Frequency (MHz)</label>
            <input
              type="number"
              step="0.1"
              value={config.center_freq_hz / 1e6}
              onChange={(e) => onConfigChange({ ...config, center_freq_hz: Number(e.target.value) * 1e6 })}
              className="w-full px-3 py-1.5 rounded bg-graphite-800 border border-graphite-700 font-mono"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-slate-400 mb-1">Sample Rate (MSps)</label>
              <input
                type="number"
                step="0.1"
                value={config.sample_rate_hz / 1e6}
                onChange={(e) => onConfigChange({ ...config, sample_rate_hz: Number(e.target.value) * 1e6, bandwidth_hz: Number(e.target.value) * 1e6 })}
                className="w-full px-3 py-1.5 rounded bg-graphite-800 border border-graphite-700 font-mono"
              />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Modulation</label>
              <select
                value={config.modulation}
                onChange={(e) => onConfigChange({ ...config, modulation: e.target.value })}
                className="w-full px-3 py-1.5 rounded bg-graphite-800 border border-graphite-700 font-mono"
              >
                {supportedModulations.map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-slate-400 mb-1">TX Gain (dB)</label>
              <input
                type="number"
                value={config.tx_gain_db}
                onChange={(e) => onConfigChange({ ...config, tx_gain_db: Number(e.target.value) })}
                className="w-full px-3 py-1.5 rounded bg-graphite-800 border border-graphite-700 font-mono"
              />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">RX Gain (dB)</label>
              <input
                type="number"
                value={config.rx_gain_db}
                onChange={(e) => onConfigChange({ ...config, rx_gain_db: Number(e.target.value) })}
                className="w-full px-3 py-1.5 rounded bg-graphite-800 border border-graphite-700 font-mono"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-slate-400 mb-1">Samples / Symbol</label>
              <input
                type="number"
                value={config.samples_per_symbol}
                onChange={(e) => onConfigChange({ ...config, samples_per_symbol: Number(e.target.value) })}
                className="w-full px-3 py-1.5 rounded bg-graphite-800 border border-graphite-700 font-mono"
              />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Packet Gap (ms)</label>
              <input
                type="number"
                value={config.inter_packet_ms}
                onChange={(e) => onConfigChange({ ...config, inter_packet_ms: Number(e.target.value) })}
                className="w-full px-3 py-1.5 rounded bg-graphite-800 border border-graphite-700 font-mono"
              />
            </div>
          </div>
          <label className="flex items-center gap-2 text-slate-300 pt-1">
            <input
              type="checkbox"
              checked={config.use_fec}
              onChange={(e) => onConfigChange({ ...config, use_fec: e.target.checked })}
            />
            Enable Hamming(7,4) FEC
          </label>
          <button
            onClick={applyConfig}
            className="w-full py-2 rounded bg-sky-600 hover:bg-sky-500 text-white font-semibold"
          >
            Apply Configuration to SDRs
          </button>
        </div>
      </div>

      {/* Payload Input & Transmit Controls */}
      <div className="lg:col-span-2 bg-graphite-900 border border-graphite-700 rounded-lg p-5 space-y-4">
        <div className="flex items-center justify-between border-b border-graphite-700 pb-3">
          <div className="flex gap-2">
            {(['text', 'file', 'binary', 'iq'] as const).map((m) => (
              <button
                key={m}
                onClick={() => setMode(m)}
                className={`px-3 py-1.5 rounded text-xs font-mono uppercase ${
                  mode === m ? 'bg-sky-600 text-white' : 'bg-graphite-800 text-slate-400 hover:text-slate-200'
                }`}
              >
                {m === 'iq' ? 'Raw IQ (.cfile)' : m}
              </button>
            ))}
          </div>
          <StatusBadge state={tx?.status || 'idle'} />
        </div>

        {mode === 'text' && (
          <textarea
            rows={6}
            value={textInput}
            onChange={(e) => setTextInput(e.target.value)}
            placeholder="Enter UTF-8 text to packetize, modulate, and transmit..."
            className="w-full p-3 rounded bg-graphite-950 border border-graphite-700 font-mono text-sm text-slate-100"
          />
        )}

        {mode === 'binary' && (
          <div className="space-y-3">
            <select
              value={binMode}
              onChange={(e) => setBinMode(e.target.value as 'hex' | 'base64' | 'byte_array')}
              className="px-3 py-1.5 rounded bg-graphite-800 border border-graphite-700 text-xs font-mono"
            >
              <option value="hex">Hexadecimal</option>
              <option value="base64">Base64</option>
              <option value="byte_array">Byte Array (e.g. 0x48, 0x49)</option>
            </select>
            <textarea
              rows={5}
              value={binInput}
              onChange={(e) => setBinInput(e.target.value)}
              className="w-full p-3 rounded bg-graphite-950 border border-graphite-700 font-mono text-sm text-slate-100"
            />
          </div>
        )}

        {(mode === 'file' || mode === 'iq') && (
          <div className="space-y-3 p-4 border border-dashed border-graphite-700 rounded bg-graphite-950">
            <input
              type="file"
              onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
              className="text-xs text-slate-300"
            />
            {mode === 'iq' && (
              <div className="text-xs">
                <label className="text-slate-400 mr-2">IQ Sample Rate (Hz):</label>
                <input
                  type="number"
                  value={iqRate}
                  onChange={(e) => setIqRate(Number(e.target.value))}
                  className="px-2 py-1 rounded bg-graphite-800 border border-graphite-700 font-mono"
                />
              </div>
            )}
          </div>
        )}

        {statusMsg && <div className="p-2.5 rounded bg-emerald-950/50 border border-emerald-700/60 text-emerald-300 text-xs font-mono">{statusMsg}</div>}
        {err && <div className="p-2.5 rounded bg-rose-950/60 border border-rose-700/60 text-rose-300 text-xs font-mono">{err}</div>}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
          <div className="flex gap-2">
            <button
              onClick={toggleArm}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded text-xs font-semibold ${
                hardware?.safety.armed
                  ? 'bg-amber-600 hover:bg-amber-500 text-white'
                  : 'bg-graphite-800 hover:bg-graphite-700 text-slate-200 border border-graphite-700'
              }`}
            >
              <Shield className="w-4 h-4" />
              {hardware?.safety.armed ? 'ARMED (Click to Disarm)' : 'ARM TRANSMITTER'}
            </button>
            <button
              onClick={() => api.stopTx()}
              className="inline-flex items-center gap-1 px-3 py-2 rounded bg-rose-800 hover:bg-rose-700 text-white text-xs font-semibold"
            >
              <Square className="w-3.5 h-3.5" /> STOP
            </button>
          </div>
          <button
            onClick={handleTransmit}
            className="inline-flex items-center gap-2 px-6 py-2 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-semibold"
          >
            <Send className="w-4 h-4" /> TRANSMIT
          </button>
        </div>

        {/* Progress Bar */}
        {tx && (
          <div className="space-y-1 pt-2">
            <div className="flex justify-between text-xs font-mono text-slate-400">
              <span>Progress: {tx.progress_pct}% ({tx.packets_transmitted} pkts)</span>
              <span>{(tx.data_rate_bps / 1000).toFixed(1)} kbps</span>
            </div>
            <div className="w-full h-2 bg-graphite-800 rounded overflow-hidden">
              <div className="h-full bg-emerald-500 transition-all" style={{ width: `${tx.progress_pct}%` }} />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
