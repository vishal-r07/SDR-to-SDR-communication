import React, { useEffect, useState } from 'react';
import { Play, Square, RotateCcw, Download } from 'lucide-react';
import { api } from '../services/api';
import { StatusBadge } from '../components/StatusBadge';
import type { PacketRecord, ReconstructedFile, RxTelemetry } from '../types/sdr';

interface Props {
  rx: RxTelemetry | null;
}

export function ReceiverPage({ rx }: Props) {
  const [packets, setPackets] = useState<PacketRecord[]>([]);
  const [text, setText] = useState('');
  const [textSha, setTextSha] = useState<string | null>(null);
  const [binHex, setBinHex] = useState('');
  const [files, setFiles] = useState<ReconstructedFile[]>([]);
  const [err, setErr] = useState<string | null>(null);

  const pollPackets = async () => {
    try {
      const res = await api.getPackets();
      setPackets(res.packets);
      setText(res.reconstructed_text);
      setTextSha(res.reconstructed_text_sha256);
      setBinHex(res.reconstructed_binary_hex);
      setFiles(res.files);
    } catch {
      // ignore transient poll error
    }
  };

  useEffect(() => {
    pollPackets();
    const id = window.setInterval(pollPackets, 1500);
    return () => window.clearInterval(id);
  }, []);

  const startRx = async () => {
    setErr(null);
    try {
      await api.startRx();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const downloadFile = (f: ReconstructedFile) => {
    if (!f.data_base64) return;
    const raw = atob(f.data_base64);
    const arr = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) arr[i] = raw.charCodeAt(i);
    const blob = new Blob([arr]);
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = f.filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 bg-graphite-900 border border-graphite-700 rounded-lg p-4">
        <div className="flex items-center gap-3">
          <button
            onClick={startRx}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold"
          >
            <Play className="w-3.5 h-3.5" /> Start Receiver
          </button>
          <button
            onClick={() => api.stopRx()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded bg-rose-800 hover:bg-rose-700 text-white text-xs font-semibold"
          >
            <Square className="w-3.5 h-3.5" /> Stop Receiver
          </button>
          <button
            onClick={() => {
              api.resetRx();
              pollPackets();
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded bg-graphite-800 hover:bg-graphite-700 text-slate-300 text-xs"
          >
            <RotateCcw className="w-3.5 h-3.5" /> Clear Session
          </button>
        </div>
        <div className="flex items-center gap-4 text-xs font-mono">
          <StatusBadge state={rx?.status || 'idle'} />
          <span>Valid: <strong className="text-emerald-400">{rx?.valid_packets ?? 0}</strong></span>
          <span>CRC Fail: <strong className="text-rose-400">{rx?.crc_failures ?? 0}</strong></span>
          <span>RSSI: <strong>{rx?.rssi_dbfs != null ? `${rx.rssi_dbfs} dBFS` : '—'}</strong></span>
          <span>CFO: <strong>{rx?.cfo_hz_est != null ? `${rx.cfo_hz_est} Hz` : '—'}</strong></span>
        </div>
      </div>

      {err && <div className="p-3 rounded bg-rose-950/60 border border-rose-700/60 text-rose-300 text-xs font-mono">{err}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4 space-y-2">
          <div className="flex justify-between items-center">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">Reconstructed Text</h3>
            {textSha && <span className="text-[11px] font-mono text-slate-400">SHA-256: {textSha.slice(0, 16)}…</span>}
          </div>
          <pre className="p-3 rounded bg-graphite-950 border border-graphite-700 font-mono text-xs text-emerald-300 min-h-[120px] whitespace-pre-wrap break-all">
            {text || '(waiting for valid text packets)'}
          </pre>
        </div>

        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4 space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">Reconstructed Binary (Hex)</h3>
          <pre className="p-3 rounded bg-graphite-950 border border-graphite-700 font-mono text-xs text-sky-300 min-h-[120px] whitespace-pre-wrap break-all">
            {binHex || '(waiting for valid binary packets)'}
          </pre>
        </div>
      </div>

      {/* Reconstructed Files */}
      {files.length > 0 && (
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4 space-y-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">Reconstructed Files</h3>
          <div className="space-y-2">
            {files.map((f) => (
              <div key={f.transfer_id} className="flex flex-wrap items-center justify-between gap-3 p-3 rounded bg-graphite-950 border border-graphite-700 text-xs font-mono">
                <div>
                  <span className="text-slate-100 font-semibold">{f.filename}</span> ({f.received_chunks}/{f.total_chunks} chunks · {f.total_size} B)
                  <div className="text-slate-400">Expected SHA: {f.expected_sha256.slice(0, 20)}… | Actual: {f.actual_sha256 ? `${f.actual_sha256.slice(0, 20)}…` : 'pending'}</div>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge state={f.complete ? (f.integrity_ok ? 'PASS' : 'FAIL') : 'RECEIVING'} />
                  {f.complete && f.data_base64 && (
                    <button
                      onClick={() => downloadFile(f)}
                      className="inline-flex items-center gap-1 px-3 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white"
                    >
                      <Download className="w-3.5 h-3.5" /> Save
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Decoded Packets Table */}
      <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300 mb-3">Decoded Packet Stream</h3>
        <div className="overflow-x-auto max-h-72">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-slate-400 border-b border-graphite-700">
              <tr>
                <th className="py-2 pr-3">Seq</th>
                <th className="py-2 pr-3">Type</th>
                <th className="py-2 pr-3">Length</th>
                <th className="py-2 pr-3">CRC</th>
                <th className="py-2">Preview</th>
              </tr>
            </thead>
            <tbody>
              {packets.map((p, i) => (
                <tr key={`${p.seq_id}-${i}`} className="border-b border-graphite-800/60">
                  <td className="py-1.5 pr-3 text-slate-200">{p.seq_id}</td>
                  <td className="py-1.5 pr-3 text-sky-400">{p.payload_type}</td>
                  <td className="py-1.5 pr-3">{p.length} B</td>
                  <td className="py-1.5 pr-3">
                    <StatusBadge state={p.crc_valid ? 'PASS' : 'FAIL'} />
                  </td>
                  <td className="py-1.5 text-slate-300 truncate max-w-md">{p.preview}</td>
                </tr>
              ))}
              {packets.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-4 text-center text-slate-500">
                    No packets decoded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
