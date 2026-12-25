import React from 'react';

export function StatusBadge({ state }: { state: string }) {
  const s = state.toUpperCase();
  let cls = 'bg-slate-800 text-slate-300 border-slate-700';
  if (s === 'PASS' || s === 'OK' || s === 'CONNECTED' || s === 'RECEIVING' || s === 'COMPLETED' || s === 'TRANSMITTING') {
    cls = 'bg-emerald-950/70 text-emerald-400 border-emerald-700/60';
  } else if (s === 'WARNING' || s === 'ARMED' || s === 'NOT RUN') {
    cls = 'bg-amber-950/70 text-amber-400 border-amber-700/60';
  } else if (s === 'FAIL' || s === 'ERROR' || s === 'HARDWARE UNAVAILABLE' || s === 'DISCONNECTED') {
    cls = 'bg-rose-950/70 text-rose-400 border-rose-700/60';
  }
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-mono font-semibold border ${cls}`}>
      {state}
    </span>
  );
}
