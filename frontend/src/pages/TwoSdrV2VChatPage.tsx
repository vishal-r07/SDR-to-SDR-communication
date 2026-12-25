import React, { useEffect, useState } from 'react';
import { Activity, AlertTriangle, Info, Power, PowerOff, Radio, ShieldCheck, Sliders } from 'lucide-react';

interface Props {
  liveSnap: Record<string, any> | null;
}

const SCENARIOS = [
  { id: 'normal_driving', label: '1. Normal Driving' },
  { id: 'emergency_braking', label: '2. Emergency Braking' },
  { id: 'opposing_overtaking', label: '3. Opposing / Overtaking' },
  { id: 'intersection_collision', label: '4. Intersection Collision' },
  { id: 'signed_false_telemetry', label: '5. Signed False Telemetry' },
  { id: 'link_interruption', label: '6. Link Interruption' },
];

export function TwoSdrV2VChatPage({ liveSnap }: Props) {
  const [snap, setSnap] = useState<Record<string, any> | null>(liveSnap);
  const [freqMhz, setFreqMhz] = useState<number>(5890.0);
  const [txGain, setTxGain] = useState<number>(30);
  const [rxGain, setRxGain] = useState<number>(30);
  const [includeSim, setIncludeSim] = useState<boolean>(false);
  const [busy, setBusy] = useState<boolean>(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (liveSnap) setSnap(liveSnap);
  }, [liveSnap]);

  const fetchState = async () => {
    try {
      const r = await fetch('/api/veilx/state');
      if (r.ok) setSnap(await r.json());
    } catch {
      // ignore transient poll error
    }
  };

  useEffect(() => {
    fetchState();
    const id = setInterval(fetchState, 400);
    return () => clearInterval(id);
  }, []);

  const sdr = snap?.sdr_link;
  const lastPc5 = sdr?.last_pc5_frame;
  const txLog = (sdr?.tx_log ?? []) as Array<Record<string, any>>;
  const rxPackets = (snap?.recent_packets ?? []) as Array<Record<string, any>>;
  const vehA = snap?.vehicle_a;
  const vehB = snap?.vehicle_b;
  const safety = snap?.safety;
  const isOnline = Boolean(sdr?.active);

  const post = async (url: string, body?: unknown) => {
    setErrorMsg(null);
    setStatusMsg(null);
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      throw new Error(data.detail || `HTTP ${r.status}`);
    }
    await fetchState();
    return data;
  };

  const handleStart = async () => {
    setBusy(true);
    try {
      await post('/api/veilx/sdr/start', {
        freq_mhz: freqMhz,
        tx_gain: txGain,
        rx_gain: rxGain,
        include_simulated: includeSim,
      });
      await post('/api/veilx/sim/start');
      setStatusMsg('2-SDR V2V (3GPP Rel-14 LTE-V2X PC5) & VEIL-X C-V2X Simulation are LIVE.');
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleStop = async () => {
    setBusy(true);
    try {
      await post('/api/veilx/sim/pause');
      await post('/api/veilx/sdr/stop');
      setStatusMsg('2-SDR V2V Link stopped.');
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleApplyRf = async (overrideFreq?: number) => {
    const f = overrideFreq ?? freqMhz;
    if (overrideFreq !== undefined) setFreqMhz(overrideFreq);
    try {
      await post('/api/veilx/sdr/config', { freq_mhz: f, tx_gain: txGain, rx_gain: rxGain });
      setStatusMsg(`RF updated: ${f} MHz | TX ${txGain} dB | RX ${rxGain} dB`);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const handleScenario = async (scenarioId: string) => {
    try {
      await post('/api/veilx/scenario', { scenario_id: scenarioId });
      setStatusMsg(`Loaded scenario: ${scenarioId}`);
    } catch (e: unknown) {
      setErrorMsg(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="bg-graphite-900 border border-graphite-700 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-base font-semibold text-slate-100">
            <Radio className="w-5 h-5 text-sky-400" />
            2-SDR V2V (C-V2X / VTV) Live Protocol Exchange
          </div>
          <p className="text-xs text-slate-400 mt-0.5">
            Live CAM &amp; DENM messages exchanged between SDR 1 (Vehicle A) and SDR 2 (Vehicle B) in 3GPP Release 14 LTE-V2X PC5 Mode 4 frames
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
            {isOnline ? 'PC5 V2V LIVE' : 'OFFLINE'}
          </span>
          {!isOnline ? (
            <button
              onClick={handleStart}
              disabled={busy}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold text-xs disabled:opacity-50"
            >
              <Power className="w-4 h-4" />
              {busy ? 'Starting...' : 'Start 2-SDR V2V'}
            </button>
          ) : (
            <button
              onClick={handleStop}
              disabled={busy}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 text-white font-semibold text-xs disabled:opacity-50"
            >
              <PowerOff className="w-4 h-4" />
              Stop 2-SDR V2V
            </button>
          )}
        </div>
      </div>

      {statusMsg && (
        <div className="p-3 rounded-lg bg-emerald-950/50 border border-emerald-700/60 text-emerald-300 text-xs font-mono">
          {statusMsg}
        </div>
      )}
      {(errorMsg || sdr?.error) && (
        <div className="p-3 rounded-lg bg-rose-950/60 border border-rose-700/60 text-rose-300 text-xs font-mono">
          {errorMsg || sdr?.error}
        </div>
      )}

      {/* Brief Summary Metrics */}
      <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3">
        {[
          { label: 'SDR 1 (Veh A TX)', value: sdr?.tx_serial ?? '--' },
          { label: 'SDR 2 (Veh B RX)', value: sdr?.rx_serial ?? '--' },
          { label: 'Link Mode', value: sdr?.tdd_single ? '1-USRP TDD' : isOnline ? '2-USRP V2V' : '--' },
          { label: 'PC5 TX / RX', value: `${sdr?.pc5_tx_frames ?? 0} / ${sdr?.pc5_rx_frames ?? 0}` },
          { label: 'SNR / CFO', value: `${sdr?.last_snr_db ?? '--'} dB / ${sdr?.last_cfo_hz ?? '--'} Hz` },
          { label: 'Veh-B Safety', value: safety?.warning_level ?? '--' },
        ].map((m) => (
          <div key={m.label} className="bg-graphite-900 border border-graphite-700 rounded-lg p-3">
            <div className="text-[10px] uppercase tracking-wider text-slate-400">{m.label}</div>
            <div className="text-sm font-semibold text-slate-100 mt-1 font-mono truncate">{m.value}</div>
          </div>
        ))}
      </div>

      {/* Scenario & RF Controls */}
      <div className="bg-graphite-900 border border-graphite-700 rounded-xl p-4 flex flex-wrap items-end gap-4">
        <div className="flex flex-col gap-1">
          <label className="text-[11px] uppercase tracking-wider text-slate-400">V2V Scenario</label>
          <select
            value={snap?.active_scenario ?? 'normal_driving'}
            onChange={(e) => handleScenario(e.target.value)}
            className="bg-graphite-950 border border-graphite-700 rounded-lg px-3 py-2 text-xs text-slate-100"
          >
            {SCENARIOS.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1">
          <label className="text-[11px] uppercase tracking-wider text-slate-400">Freq (MHz)</label>
          <input
            type="number"
            step="0.5"
            value={freqMhz}
            onChange={(e) => setFreqMhz(Number(e.target.value))}
            className="w-24 bg-graphite-950 border border-graphite-700 rounded-lg px-3 py-2 text-xs text-slate-100 font-mono"
          />
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => handleApplyRf(5890.0)}
            className="px-3 py-2 rounded-lg bg-graphite-800 hover:bg-graphite-700 border border-graphite-600 text-xs font-medium text-amber-300"
          >
            5890 MHz (C-V2X)
          </button>
          <button
            type="button"
            onClick={() => handleApplyRf(866.0)}
            className="px-3 py-2 rounded-lg bg-graphite-800 hover:bg-graphite-700 border border-graphite-600 text-xs font-medium text-sky-300"
          >
            866 MHz (ISM)
          </button>
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[11px] uppercase tracking-wider text-slate-400">TX Gain</label>
          <input
            type="number"
            min={0}
            max={75}
            value={txGain}
            onChange={(e) => setTxGain(Number(e.target.value))}
            className="w-16 bg-graphite-950 border border-graphite-700 rounded-lg px-2 py-2 text-xs text-slate-100 font-mono"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[11px] uppercase tracking-wider text-slate-400">RX Gain</label>
          <input
            type="number"
            min={0}
            max={70}
            value={rxGain}
            onChange={(e) => setRxGain(Number(e.target.value))}
            className="w-16 bg-graphite-950 border border-graphite-700 rounded-lg px-2 py-2 text-xs text-slate-100 font-mono"
          />
        </div>
        <button
          type="button"
          onClick={() => handleApplyRf()}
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
          Sim SDR Fallback
        </label>
      </div>

      {/* Main 3-Column VTV Live Stream + Brief Technical Details */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* SDR 1 (Vehicle A) TX Stream */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-xl p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between border-b border-graphite-700 pb-2">
            <h2 className="text-sm font-semibold text-sky-300 flex items-center gap-2">
              <Activity className="w-4 h-4" />
              SDR 1 (Vehicle A → TX)
            </h2>
            <span className="text-[11px] font-mono text-slate-400">{sdr?.pc5_tx_frames ?? 0} frames</span>
          </div>

          <div className="h-[370px] overflow-y-auto space-y-2 pr-1">
            {txLog.map((item, idx) => (
              <div
                key={`${item.seq}-${idx}`}
                className={`bg-graphite-950 border rounded-lg p-2.5 text-xs ${
                  item.msg_type === 'DENM' ? 'border-rose-600/70' : 'border-sky-900/50'
                }`}
              >
                <div className="flex justify-between text-[10px] font-mono mb-1">
                  <span className={item.msg_type === 'DENM' ? 'text-rose-400 font-bold' : 'text-sky-400 font-semibold'}>
                    [{item.msg_type}] DFN {item.pc5?.dfn}/SF {item.pc5?.subframe} · PPPP {item.pc5?.priority_pppp} · MCS {item.pc5?.mcs}
                  </span>
                  <span className="text-slate-500">{item.time}</span>
                </div>
                <div className="text-slate-100 text-xs">{item.summary}</div>
                <div className="text-[10px] font-mono text-slate-400 mt-1">
                  SCI Format 1 · {item.pc5?.src_l2_id} → {item.pc5?.dst_l2_id} · TB {item.pc5?.tb_bytes}B + CRC24A
                </div>
              </div>
            ))}
            {txLog.length === 0 && (
              <div className="text-xs text-slate-500 text-center py-12">
                Click <strong>Start 2-SDR V2V</strong> to see Vehicle A broadcasting live CAM/DENM frames on SDR 1.
              </div>
            )}
          </div>
        </div>

        {/* SDR 2 (Vehicle B) RX & Safety Reaction Stream */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-xl p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between border-b border-graphite-700 pb-2">
            <h2 className="text-sm font-semibold text-emerald-300 flex items-center gap-2">
              <ShieldCheck className="w-4 h-4" />
              SDR 2 (Vehicle B ← RX)
            </h2>
            <span className="text-[11px] font-mono text-slate-400">{rxPackets.length} decoded</span>
          </div>

          <div className="h-[370px] overflow-y-auto space-y-2 pr-1">
            {rxPackets.map((pkt, idx) => {
              const dec = pkt.decoded;
              const isDenm = pkt.message_type === 'DENM';
              const summary = isDenm
                ? `EMERGENCY DENM (Cause ${dec?.cause_code}/${dec?.sub_cause_code}) · Seq #${dec?.sequence_number}`
                : dec
                  ? `Veh-A ${Number(dec.speed_mps * 3.6).toFixed(1)} km/h · Hdg ${Number(dec.heading_deg).toFixed(0)}° · Brake ${dec.emergency_brake_engaged ? 'ON' : 'OFF'}`
                  : pkt.error || 'Malformed / Unverified payload';

              return (
                <div
                  key={`${pkt.id}-${idx}`}
                  className={`bg-graphite-950 border rounded-lg p-2.5 text-xs ${
                    !pkt.security_valid
                      ? 'border-amber-600/70'
                      : isDenm
                        ? 'border-rose-600/70'
                        : 'border-emerald-900/50'
                  }`}
                >
                  <div className="flex justify-between text-[10px] font-mono mb-1">
                    <span className={pkt.security_valid ? 'text-emerald-400 font-semibold' : 'text-amber-400 font-semibold'}>
                      [{pkt.message_type}] {pkt.provenance} · {pkt.security_status}
                    </span>
                    <span className="text-slate-500">
                      {pkt.message_age_ms != null ? `${Number(pkt.message_age_ms).toFixed(1)} ms` : ''}
                    </span>
                  </div>
                  <div className="text-slate-100 text-xs flex items-center gap-1.5">
                    {isDenm && <AlertTriangle className="w-3.5 h-3.5 text-rose-400 shrink-0" />}
                    <span>{summary}</span>
                  </div>
                  <div className="text-[10px] font-mono text-slate-400 mt-1">
                    Plausibility: {pkt.plausibility?.classification ?? '--'} · Signer: {pkt.signer_name ?? pkt.signer_id8}
                  </div>
                </div>
              );
            })}
            {rxPackets.length === 0 && (
              <div className="text-xs text-slate-500 text-center py-12">
                Waiting for SDR 2 to receive &amp; verify 3GPP Rel-14 PC5 frames from SDR 1...
              </div>
            )}
          </div>
        </div>

        {/* Brief Technical & V2V Details */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-xl p-4 space-y-3 text-xs">
          <div className="flex items-center gap-2 font-semibold text-slate-100 border-b border-graphite-700 pb-2">
            <Info className="w-4 h-4 text-sky-400" />
            Brief V2V &amp; PC5 Details
          </div>

          <div className="space-y-2.5 text-slate-300">
            <div className="bg-graphite-950 border border-graphite-800 rounded p-2.5 space-y-1">
              <div className="text-[11px] font-semibold text-sky-400 uppercase">3GPP Rel-14 LTE-V2X PC5</div>
              <div className="font-mono text-[11px] text-slate-300 space-y-0.5">
                <div>• Standard: TS 36.212 / TS 36.321 Mode 4</div>
                <div>• PSCCH: SCI Format 1 (PPPP, Resv, MCS 7)</div>
                <div>• MAC SL-SCH: 24-bit L2 IDs (0x03E9 → 0xFFFFFF)</div>
                <div>• PSSCH TB: ECDSA P-256 CAM/DENM + CRC-24A</div>
                <div>• Last Frame: {lastPc5 ? `DFN ${lastPc5.dfn} SF ${lastPc5.subframe} (CRC24A OK)` : 'Waiting...'}</div>
              </div>
            </div>

            <div className="bg-graphite-950 border border-graphite-800 rounded p-2.5 space-y-1">
              <div className="text-[11px] font-semibold text-amber-400 uppercase">USRP-2900 RF &amp; PHY</div>
              <div className="font-mono text-[11px] text-slate-300 space-y-0.5">
                <div>• Freq: {sdr?.freq_mhz ?? freqMhz} MHz · Rate: 500 kSps</div>
                <div>• Antenna: TX1 RX1 (TX/RX) · SPS: 8</div>
                <div>• PHY: 16x Pilot + SYNC64 + RRC DBPSK + CFO</div>
                <div>• CRC-24A Fails: {sdr?.pc5_crc24_failures ?? 0} · Overruns: {sdr?.overruns ?? 0}</div>
              </div>
            </div>

            <div className="bg-graphite-950 border border-graphite-800 rounded p-2.5 space-y-1">
              <div className="text-[11px] font-semibold text-emerald-400 uppercase">Vehicle B Safety Decision</div>
              <div className="font-mono text-[11px] text-slate-300 space-y-0.5">
                <div>• Veh A: {vehA ? `${vehA.speed_kmh} km/h @ (${vehA.x_m}m, ${vehA.y_m}m)` : '--'}</div>
                <div>• Veh B: {vehB ? `${vehB.speed_kmh} km/h @ (${vehB.x_m}m, ${vehB.y_m}m)` : '--'}</div>
                <div>• Distance: {safety?.distance_m ?? '--'} m · TTC: {safety?.ttc_s ?? '--'} s</div>
                <div className="text-slate-100 font-semibold">• Status: {safety?.warning_level ?? '--'}</div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
