import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { api } from '../services/api';

export function LogsDiagnosticsPage() {
  const [diag, setDiag] = useState<{ host: Record<string, unknown>; drivers: Record<string, unknown> } | null>(null);
  const [logs, setLogs] = useState<Array<{ timestamp: string; level: string; category: string; message: string }>>([]);

  const refresh = async () => {
    try {
      const [d, l] = await Promise.all([api.diagnostics(), api.getLogs(150)]);
      setDiag(d);
      setLogs(l.recent);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    refresh();
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-200">Host & Driver Diagnostics</h2>
        <button
          onClick={refresh}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-graphite-800 hover:bg-graphite-700 text-xs text-slate-200"
        >
          <RefreshCw className="w-3.5 h-3.5" /> Refresh
        </button>
      </div>

      {diag && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs font-mono">
          <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4 space-y-1">
            <div className="text-slate-400 uppercase mb-2">Host Environment</div>
            <div>OS: {String(diag.host.os)}</div>
            <div>CPU: {String(diag.host.processor)}</div>
            <div>Python: {String(diag.host.python_version)}</div>
          </div>
          <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4 space-y-1">
            <div className="text-slate-400 uppercase mb-2">SDR Drivers</div>
            {Object.entries(diag.drivers).map(([k, v]) => {
              const info = v as { available: boolean; status: string };
              return (
                <div key={k}>
                  {k.toUpperCase()}: <span className={info.available ? 'text-emerald-400' : 'text-amber-400'}>{info.status}</span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300 mb-3">System & DSP Logs</h3>
        <div className="max-h-96 overflow-y-auto space-y-1 font-mono text-xs">
          {logs.map((l, idx) => (
            <div key={idx} className="flex gap-3 border-b border-graphite-800/50 py-1">
              <span className="text-slate-500 shrink-0">{l.timestamp.slice(11, 19)}</span>
              <span className={l.level === 'ERROR' ? 'text-rose-400' : l.level === 'WARNING' ? 'text-amber-400' : 'text-sky-400'}>
                [{l.level}]
              </span>
              <span className="text-slate-400">[{l.category}]</span>
              <span className="text-slate-200">{l.message}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
