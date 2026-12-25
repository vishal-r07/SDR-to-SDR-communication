import React, { useEffect, useState } from 'react';
import { Radio, Send, Trash2, Power, PowerOff, Sliders } from 'lucide-react';
import { api } from '../services/api';

interface SentEntry {
  seq: number;
  time: string;
  msg: string;
  bytes: number;
  freq_mhz: number;
  tx_gain: number;
  repeats: number;
}

interface RxEntry {
  seq: number;
  time: string;
  msg: string;
  bytes: number;
  snr_db: number;
  cfo_hz: number;
  sync_corr: number;
  freq_mhz: number;
}

interface UsrpLinkState {
  role: 'both' | 'tx' | 'rx';
  tdd_single: boolean;
  status: string;
  error: string | null;
  tx_serial: string | null;
  rx_serial: string | null;
  sample_rate_ksps: number;
  freq_mhz: number;
  tx_gain: number;
  rx_gain: number;
  overruns: number;
  sent_count: number;
  rx_count: number;
  last_snr_db: number | null;
  last_cfo_hz: number | null;
  last_sync: number | null;
  sent: SentEntry[];
  received: RxEntry[];
}

export function USRPWirelessLinkPage() {
  const [linkState, setLinkState] = useState<UsrpLinkState | null>(null);
  const [role, setRole] = useState<'both' | 'tx' | 'rx'>('both');
  const [freqMhz, setFreqMhz] = useState<number>(866.0);
  const [txGain, setTxGain] = useState<number>(30);
  const [rxGain, setRxGain] = useState<number>(30);
  const [repeats, setRepeats] = useState<number>(3);
  const [includeSim, setIncludeSim] = useState<boolean>(false);
  const [message, setMessage] = useState<string>('');
  const [busy, setBusy] = useState<boolean>(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const pollState = async () => {
    try {
      const s = (await api.usrpLinkState()) as unknown as UsrpLinkState;
      setLinkState(s);
    } catch {
      // ignore transient polling error
    }
  };

  useEffect(() => {
    pollState();
    const id = setInterval(pollState, 650);
    return () => clearInterval(id);
  }, []);

  const isOnline = linkState?.status === 'online';

  const handleStart = async () => {
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const res = await api.usrpLinkStart({
        role,
        freq_mhz: freqMhz,
        tx_gain: txGain,
        rx_gain: rxGain,
        include_simulated: includeSim,
      });
      setLinkState(res.state as unknown as UsrpLinkState);
      setStatusMsg('USRP-2900 Wireless Link is ONLINE.');
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleStop = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await api.usrpLinkStop();
      setLinkState(res.state as unknown as UsrpLinkState);
      setStatusMsg('USRP-2900 Wireless Link stopped.');
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleApplyConfig = async (overrideFreq?: number) => {
    const f = overrideFreq ?? freqMhz;
    if (overrideFreq !== undefined) setFreqMhz(overrideFreq);
    setErrorMsg(null);
    try {
      const res = await api.usrpLinkConfig({ freq_mhz: f, tx_gain: txGain, rx_gain: rxGain });
      setLinkState(res.state as unknown as UsrpLinkState);
      setStatusMsg(`Applied ${f} MHz | TX ${txGain} dB | RX ${rxGain} dB`);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const handleSend = async () => {
    if (!message.trim()) return;
    setErrorMsg(null);
    try {
      await api.usrpLinkSend(message, repeats);
      setMessage('');
      pollState();
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const handleClear = async () => {
    await api.usrpLinkClear();
    pollState();
  };

  const modeLabel = !linkState
    ? '--'
    : linkState.role === 'tx'
      ? 'TX-Only'
      : linkState.role === 'rx'
        ? 'RX-Only'
        : linkState.tdd_single
          ? '1-USRP TDD (TX/RX)'
          : '2-USRP (TX + RX)';

  return (
    <div className="space-y-5">
      {/* Header / Connection Bar */}
      <div className="bg-graphite-900 border border-graphite-700 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-base font-semibold text-slate-100">
            <Radio className="w-5 h-5 text-sky-400" />
            NI USRP-2900 Wireless Link Dashboard
          </div>
          <p className="text-xs text-slate-400 mt-0.5">
            Pilot + SYNC64 + DBPSK + RRC + CFO Recovery (500 kSps, TX/RX Antenna) — wire-compatible with 1_both_tx_rx / 2_transmit_only / 3_receive_only
          </p>
        </div>
        <div className="flex items-center gap-3">
          <span
            className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-semibold border ${
              isOnline
                ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/40'
                : 'bg-rose-500/15 text-rose-400 border-rose-500/40'
            }`}
          >
            <span className="w-2 h-2 rounded-full bg-current" />
            {isOnline ? 'ONLINE' : (linkState?.status ?? 'OFFLINE').toUpperCase()}
          </span>
          {!isOnline ? (
            <button
              onClick={handleStart}
              disabled={busy}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold text-xs disabled:opacity-50"
            >
              <Power className="w-4 h-4" />
              {busy ? 'Starting...' : 'Start Link'}
            </button>
          ) : (
            <button
              onClick={handleStop}
              disabled={busy}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 text-white font-semibold text-xs disabled:opacity-50"
            >
              <PowerOff className="w-4 h-4" />
              Stop Link
            </button>
          )}
        </div>
      </div>

      {statusMsg && (
        <div className="p-3 rounded-lg bg-emerald-950/50 border border-emerald-700/60 text-emerald-300 text-xs font-mono">
          {statusMsg}
        </div>
      )}
      {(errorMsg || linkState?.error) && (
        <div className="p-3 rounded-lg bg-rose-950/60 border border-rose-700/60 text-rose-300 text-xs font-mono">
          {errorMsg || linkState?.error}
        </div>
      )}

      {/* Live Metrics */}
      <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-3">
        {[
          { label: 'Mode', value: modeLabel },
          { label: 'TX Serial', value: linkState?.tx_serial ?? '--' },
          { label: 'RX Serial', value: linkState?.rx_serial ?? '--' },
          { label: 'Freq (MHz)', value: linkState ? `${linkState.freq_mhz}` : `${freqMhz}` },
          { label: 'Last SNR', value: linkState?.last_snr_db != null ? `${linkState.last_snr_db} dB` : '--' },
          { label: 'Last CFO', value: linkState?.last_cfo_hz != null ? `${linkState.last_cfo_hz} Hz` : '--' },
          { label: 'SYNC / Overruns', value: `${linkState?.last_sync ?? '--'} / ${linkState?.overruns ?? 0}` },
        ].map((m) => (
          <div key={m.label} className="bg-graphite-900 border border-graphite-700 rounded-lg p-3">
            <div className="text-[10px] uppercase tracking-wider text-slate-400">{m.label}</div>
            <div className="text-sm font-semibold text-slate-100 mt-1 font-mono truncate">{m.value}</div>
          </div>
        ))}
      </div>

      {/* Radio Controls */}
      <div className="bg-graphite-900 border border-graphite-700 rounded-xl p-4 space-y-3">
        <div className="flex flex-wrap items-end gap-4">
          <div className="flex flex-col gap-1">
            <label className="text-[11px] uppercase tracking-wider text-slate-400">Role</label>
            <select
              value={role}
              disabled={isOnline}
              onChange={(e) => setRole(e.target.value as 'both' | 'tx' | 'rx')}
              className="bg-graphite-950 border border-graphite-700 rounded-lg px-3 py-2 text-xs text-slate-100 disabled:opacity-60"
            >
              <option value="both">Both TX + RX (1-USRP TDD or 2-USRP)</option>
              <option value="tx">TX Only</option>
              <option value="rx">RX Only</option>
            </select>
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-[11px] uppercase tracking-wider text-slate-400">Center Freq (MHz)</label>
            <input
              type="number"
              step="0.5"
              value={freqMhz}
              onChange={(e) => setFreqMhz(Number(e.target.value))}
              className="w-28 bg-graphite-950 border border-graphite-700 rounded-lg px-3 py-2 text-xs text-slate-100 font-mono"
            />
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-[11px] uppercase tracking-wider text-slate-400">Presets</label>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => handleApplyConfig(866.0)}
                className="px-3 py-2 rounded-lg bg-graphite-800 hover:bg-graphite-700 border border-graphite-600 text-xs font-medium text-sky-300"
              >
                866 MHz (ISM)
              </button>
              <button
                type="button"
                onClick={() => handleApplyConfig(5890.0)}
                className="px-3 py-2 rounded-lg bg-graphite-800 hover:bg-graphite-700 border border-graphite-600 text-xs font-medium text-amber-300"
              >
                5890 MHz (C-V2X)
              </button>
            </div>
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-[11px] uppercase tracking-wider text-slate-400">TX Gain (dB)</label>
            <input
              type="number"
              min={0}
              max={75}
              value={txGain}
              onChange={(e) => setTxGain(Number(e.target.value))}
              className="w-20 bg-graphite-950 border border-graphite-700 rounded-lg px-3 py-2 text-xs text-slate-100 font-mono"
            />
          </div>

          <div className="flex flex-col gap-1">
            <label className="text-[11px] uppercase tracking-wider text-slate-400">RX Gain (dB)</label>
            <input
              type="number"
              min={0}
              max={70}
              value={rxGain}
              onChange={(e) => setRxGain(Number(e.target.value))}
              className="w-20 bg-graphite-950 border border-graphite-700 rounded-lg px-3 py-2 text-xs text-slate-100 font-mono"
            />
          </div>

          <button
            type="button"
            onClick={() => handleApplyConfig()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold"
          >
            <Sliders className="w-3.5 h-3.5" />
            Apply RF
          </button>

          <label className="inline-flex items-center gap-2 text-xs text-slate-400 cursor-pointer ml-auto">
            <input
              type="checkbox"
              checked={includeSim}
              disabled={isOnline}
              onChange={(e) => setIncludeSim(e.target.checked)}
              className="rounded border-slate-600 bg-graphite-800"
            />
            Allow Simulated Fallback
          </label>
        </div>
      </div>

      {/* Send + Receive Panels */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* TX Panel */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-xl p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">
              Transmit Messages <span className="text-xs font-mono text-sky-400 ml-1">({linkState?.sent_count ?? 0})</span>
            </h2>
            <div className="flex items-center gap-2 text-xs text-slate-400">
              <span>Repeats:</span>
              <select
                value={repeats}
                onChange={(e) => setRepeats(Number(e.target.value))}
                className="bg-graphite-950 border border-graphite-700 rounded px-2 py-1 text-xs text-slate-200"
              >
                <option value={1}>1x</option>
                <option value={3}>3x (Recommended)</option>
                <option value={5}>5x</option>
              </select>
            </div>
          </div>

          <div className="flex gap-2">
            <input
              type="text"
              value={message}
              disabled={!isOnline || linkState?.role === 'rx'}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleSend();
              }}
              placeholder={linkState?.role === 'rx' ? 'TX disabled in RX-Only mode' : 'Type message and press Enter...'}
              className="flex-1 bg-graphite-950 border border-graphite-700 rounded-lg px-3 py-2 text-sm text-slate-100 disabled:opacity-50"
            />
            <button
              type="button"
              disabled={!isOnline || linkState?.role === 'rx' || !message.trim()}
              onClick={handleSend}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold disabled:opacity-40"
            >
              <Send className="w-3.5 h-3.5" />
              Send
            </button>
          </div>

          <div className="h-72 overflow-y-auto space-y-2 pr-1">
            {(linkState?.sent ?? [])
              .slice()
              .reverse()
              .map((item, idx) => (
                <div key={`${item.seq}-${idx}`} className="bg-graphite-950 border border-graphite-800 rounded-lg p-2.5 text-xs">
                  <div className="flex justify-between text-[11px] font-mono text-slate-400 mb-1">
                    <span>
                      SEQ #{item.seq} · {item.freq_mhz} MHz · {item.repeats}x
                    </span>
                    <span>{item.time}</span>
                  </div>
                  <div className="text-slate-100 break-words">{item.msg}</div>
                </div>
              ))}
            {(!linkState?.sent || linkState.sent.length === 0) && (
              <div className="text-xs text-slate-500 text-center py-10">No transmitted messages yet.</div>
            )}
          </div>
        </div>

        {/* RX Panel */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-xl p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">
              Received Messages <span className="text-xs font-mono text-emerald-400 ml-1">({linkState?.rx_count ?? 0})</span>
            </h2>
            <button
              type="button"
              onClick={handleClear}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-graphite-800 hover:bg-graphite-700 border border-graphite-700 text-xs text-slate-300"
            >
              <Trash2 className="w-3.5 h-3.5" />
              Clear Logs
            </button>
          </div>

          <div className="h-[332px] overflow-y-auto space-y-2 pr-1">
            {(linkState?.received ?? [])
              .slice()
              .reverse()
              .map((item, idx) => (
                <div key={`${item.seq}-${idx}`} className="bg-graphite-950 border border-emerald-900/50 rounded-lg p-2.5 text-xs">
                  <div className="flex justify-between text-[11px] font-mono text-emerald-400/90 mb-1">
                    <span>
                      SEQ #{item.seq} · SNR {item.snr_db} dB · CFO {item.cfo_hz} Hz · SYNC {item.sync_corr}
                    </span>
                    <span className="text-slate-400">{item.time}</span>
                  </div>
                  <div className="text-slate-100 break-words">{item.msg}</div>
                </div>
              ))}
            {(!linkState?.received || linkState.received.length === 0) && (
              <div className="text-xs text-slate-500 text-center py-10">
                Listening on {linkState?.freq_mhz ?? freqMhz} MHz (TX/RX antenna)...
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
