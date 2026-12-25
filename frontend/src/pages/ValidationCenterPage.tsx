import React, { useState } from 'react';
import { PlayCircle, Download } from 'lucide-react';
import { api } from '../services/api';
import { StatusBadge } from '../components/StatusBadge';
import type { ValidationReport } from '../types/sdr';

interface Props {
  latestReport: ValidationReport | null;
  onReport: (r: ValidationReport) => void;
}

export function ValidationCenterPage({ latestReport, onReport }: Props) {
  const [stressPackets, setStressPackets] = useState(20);
  const [stressBytes, setStressBytes] = useState(256);
  const [running, setRunning] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = async () => {
    setRunning(true);
    setErr(null);
    try {
      const rep = await api.runValidation(stressPackets, stressBytes);
      onReport(rep);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 bg-graphite-900 border border-graphite-700 rounded-lg p-4">
        <div className="flex flex-wrap items-center gap-4 text-xs">
          <label className="flex items-center gap-2 text-slate-300">
            Stress Packets:
            <input
              type="number"
              value={stressPackets}
              onChange={(e) => setStressPackets(Number(e.target.value))}
              className="w-20 px-2 py-1 rounded bg-graphite-800 border border-graphite-700 font-mono"
            />
          </label>
          <label className="flex items-center gap-2 text-slate-300">
            Payload Size (B):
            <input
              type="number"
              value={stressBytes}
              onChange={(e) => setStressBytes(Number(e.target.value))}
              className="w-20 px-2 py-1 rounded bg-graphite-800 border border-graphite-700 font-mono"
            />
          </label>
        </div>
        <button
          onClick={run}
          disabled={running}
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-semibold disabled:opacity-50"
        >
          <PlayCircle className="w-4 h-4" />
          {running ? 'RUNNING VALIDATION...' : 'RUN COMPLETE VALIDATION'}
        </button>
      </div>

      {err && <div className="p-3 rounded bg-rose-950/60 border border-rose-700/60 text-rose-300 text-xs font-mono">{err}</div>}

      {latestReport && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-4 bg-graphite-900 border border-graphite-700 rounded-lg p-4">
            <div className="space-y-1 text-xs font-mono">
              <div className="flex items-center gap-3">
                <span className="text-slate-100 font-semibold text-sm">{latestReport.test_id}</span>
                <StatusBadge state={latestReport.final_result} />
              </div>
              <div className="text-slate-400">
                PER: {latestReport.metrics.per ?? 'N/A'} | BER: {latestReport.metrics.ber ?? 'N/A'} | CRC Fail:{' '}
                {latestReport.metrics.crc_failures} | Throughput:{' '}
                {latestReport.metrics.throughput_bps ? `${(latestReport.metrics.throughput_bps / 1000).toFixed(1)} kbps` : 'N/A'}
              </div>
            </div>
            <div className="flex gap-2">
              {(['json', 'csv', 'html', 'pdf'] as const).map((fmt) => (
                <a
                  key={fmt}
                  href={`/api/validation/${encodeURIComponent(latestReport.test_id)}/export/${fmt}`}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded bg-graphite-800 hover:bg-graphite-700 border border-graphite-700 text-xs font-mono uppercase text-slate-200"
                >
                  <Download className="w-3.5 h-3.5" /> {fmt}
                </a>
              ))}
            </div>
          </div>

          <div className="bg-graphite-900 border border-graphite-700 rounded-lg overflow-hidden">
            <table className="w-full text-xs font-mono text-left">
              <thead className="bg-graphite-800 text-slate-300 border-b border-graphite-700">
                <tr>
                  <th className="p-3">Test</th>
                  <th className="p-3">Scope</th>
                  <th className="p-3">State</th>
                  <th className="p-3">Duration</th>
                  <th className="p-3">Summary / Diagnostic</th>
                </tr>
              </thead>
              <tbody>
                {latestReport.tests.map((t) => (
                  <tr key={t.id} className="border-b border-graphite-800/70">
                    <td className="p-3 text-slate-100 font-semibold">{t.name}</td>
                    <td className="p-3 uppercase text-slate-400">{t.category}</td>
                    <td className="p-3"><StatusBadge state={t.state} /></td>
                    <td className="p-3 text-slate-400">{t.duration_ms} ms</td>
                    <td className="p-3 text-slate-300">
                      <div>{t.summary}</div>
                      {t.diagnostic && <div className="text-amber-400 mt-0.5">{t.diagnostic}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
