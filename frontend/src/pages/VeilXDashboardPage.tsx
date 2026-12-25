import React, { useEffect, useState } from 'react';
import { AlertTriangle, Play, Pause, RotateCcw, ShieldAlert, ShieldCheck, Radio } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';

interface Props {
  liveSnap: Record<string, any> | null;
}

const SCENARIOS = [
  { id: 'normal_driving', label: '1. Normal Driving' },
  { id: 'emergency_braking', label: '2. Emergency Braking' },
  { id: 'opposing_overtaking', label: '3. Opposing / Overtaking' },
  { id: 'intersection_collision', label: '4. Intersection Collision' },
  { id: 'replayed_emergency', label: '5. Replayed Emergency' },
  { id: 'invalid_signature', label: '6. Invalid Signature' },
  { id: 'signed_false_telemetry', label: '7. Signed False Telemetry' },
  { id: 'link_interruption', label: '8. Link Interruption' },
];

const ATTACKS = [
  { id: 'valid_signed_cam', label: 'Valid Signed CAM' },
  { id: 'modified_payload', label: 'Modified Payload' },
  { id: 'invalid_signature', label: 'Invalid Signature' },
  { id: 'unknown_certificate', label: 'Unknown Cert' },
  { id: 'expired_certificate', label: 'Expired Cert' },
  { id: 'revoked_certificate', label: 'Revoked Cert' },
  { id: 'replay_message', label: 'Replay Message' },
  { id: 'stale_packet', label: 'Stale Packet' },
  { id: 'malformed_asn1', label: 'Malformed ASN.1' },
  { id: 'ecdh_pubkey_substitution', label: 'ECDH Key Sub' },
  { id: 'mitm_handshake', label: 'MITM Handshake' },
  { id: 'encrypted_tampering', label: 'Ciphertext Tamper' },
  { id: 'invalid_auth_tag', label: 'Invalid GCM Tag' },
  { id: 'invalid_can_frame', label: 'Invalid CAN ID' },
  { id: 'can_rate_abuse', label: 'CAN Rate Abuse' },
  { id: 'out_of_range_speed', label: 'Out-of-Range Speed' },
  { id: 'permission_denied', label: 'Wrong ITS-AID' },
  { id: 'passive_eavesdrop_public', label: 'Eavesdrop Public' },
  { id: 'passive_eavesdrop_private', label: 'Eavesdrop Private' },
];

export function VeilXDashboardPage({ liveSnap }: Props) {
  const [snap, setSnap] = useState<Record<string, any> | null>(liveSnap);
  const [subTab, setSubTab] = useState<'packets' | 'security' | 'pc5'>('packets');
  const [err, setErr] = useState<string | null>(null);
  const [sdrFreqMhz, setSdrFreqMhz] = useState<number>(866.0);
  const [sdrIncludeSim, setSdrIncludeSim] = useState<boolean>(false);
  const [privInput, setPrivInput] = useState<string>('DIAG:BATTERY_SOH=94%;TEMP=38C');

  useEffect(() => {
    if (liveSnap) setSnap(liveSnap);
  }, [liveSnap]);

  const fetchSnap = async () => {
    const r = await fetch('/api/veilx/state');
    if (r.ok) setSnap(await r.json());
  };

  useEffect(() => {
    fetchSnap();
  }, []);

  const post = async (url: string, body?: unknown) => {
    setErr(null);
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!r.ok) {
      const b = await r.json().catch(() => ({}));
      setErr(b.detail || `HTTP ${r.status}`);
    } else {
      await fetchSnap();
    }
  };

  const vehA = snap?.vehicle_a;
  const vehB = snap?.vehicle_b;
  const rxA = snap?.received_vehicle_a;
  const safety = snap?.safety;
  const plaus = snap?.plausibility;
  const pc5 = snap?.pc5;
  const analytics = snap?.analytics;
  const sdrLink = snap?.sdr_link;
  const lastPc5 = sdrLink?.last_pc5_frame;

  const warningColor =
    safety?.warning_level === 'EMERGENCY WARNING' || safety?.warning_level === 'COLLISION RISK'
      ? 'bg-rose-950/90 border-rose-500 text-rose-300'
      : safety?.warning_level === 'MESSAGE UNTRUSTED' || safety?.warning_level === 'CAUTION'
      ? 'bg-amber-950/90 border-amber-500 text-amber-300'
      : 'bg-emerald-950/70 border-emerald-600/60 text-emerald-300';

  return (
    <div className="space-y-5">
      {/* Top Control Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-graphite-900 border border-graphite-700 rounded-lg p-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="px-2.5 py-1 rounded bg-sky-950 border border-sky-700 text-sky-300 text-xs font-mono font-bold">
            MODE: {pc5?.mode || 'SIMULATION_ONLY'}
          </span>
          <select
            value={snap?.active_scenario || 'normal_driving'}
            onChange={(e) => post('/api/veilx/scenario', { scenario_id: e.target.value })}
            className="px-3 py-1.5 rounded bg-graphite-800 border border-graphite-700 text-xs font-mono text-slate-200"
          >
            {SCENARIOS.map((s) => (
              <option key={s.id} value={s.id}>{s.label}</option>
            ))}
          </select>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => post('/api/veilx/sim/start')}
            disabled={snap?.running}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold disabled:opacity-40"
          >
            <Play className="w-3.5 h-3.5" /> Start
          </button>
          <button
            onClick={() => post('/api/veilx/sim/pause')}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded bg-amber-600 hover:bg-amber-500 text-white text-xs font-semibold"
          >
            <Pause className="w-3.5 h-3.5" /> Pause
          </button>
          <button
            onClick={() => post('/api/veilx/sim/reset')}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded bg-graphite-800 hover:bg-graphite-700 text-slate-200 text-xs"
          >
            <RotateCcw className="w-3.5 h-3.5" /> Reset
          </button>
        </div>
      </div>

      {err && <div className="p-2.5 rounded bg-rose-950/70 border border-rose-700 text-rose-300 text-xs font-mono">{err}</div>}

      {/* 2-SDR V2V (3GPP Rel-14 LTE-V2X PC5) Bridge Bar */}
      <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-3.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-sky-300">
            <Radio className="w-4 h-4" />
            2-SDR V2V (3GPP Rel-14 PC5):
          </div>
          <span
            className={`px-2 py-0.5 rounded text-[11px] font-mono font-semibold border ${
              sdrLink?.active
                ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/40'
                : 'bg-slate-800 text-slate-400 border-slate-700'
            }`}
          >
            {sdrLink?.active
              ? `LIVE OTA (${sdrLink.tdd_single ? '1-USRP TDD' : `${sdrLink.tx_serial} → ${sdrLink.rx_serial}`})`
              : 'SIMULATION ONLY'}
          </span>
          <select
            value={sdrFreqMhz}
            disabled={Boolean(sdrLink?.active)}
            onChange={(e) => setSdrFreqMhz(Number(e.target.value))}
            className="bg-graphite-950 border border-graphite-700 rounded px-2 py-1 text-xs text-slate-200 font-mono"
          >
            <option value={5890}>5890 MHz (C-V2X Band 47)</option>
            <option value={866}>866 MHz (ISM)</option>
          </select>
          <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-400 cursor-pointer">
            <input
              type="checkbox"
              checked={sdrIncludeSim}
              disabled={Boolean(sdrLink?.active)}
              onChange={(e) => setSdrIncludeSim(e.target.checked)}
              className="rounded border-slate-600 bg-graphite-800"
            />
            Sim SDR Fallback
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {sdrLink?.active && (
            <div className="text-[11px] font-mono text-slate-300 flex flex-wrap gap-3">
              <span>PC5 TX/RX: {sdrLink.pc5_tx_frames}/{sdrLink.pc5_rx_frames}</span>
              <span>SNR: {sdrLink.last_snr_db ?? '--'} dB</span>
              <span>CFO: {sdrLink.last_cfo_hz ?? '--'} Hz</span>
              {lastPc5 && (
                <span className="text-emerald-400">
                  DFN {lastPc5.dfn}/SF {lastPc5.subframe} · PPPP {lastPc5.priority_pppp} · MCS {lastPc5.mcs} · {lastPc5.src_l2_id}→{lastPc5.dst_l2_id} · CRC24A OK
                </span>
              )}
            </div>
          )}
          {!sdrLink?.active ? (
            <button
              onClick={() => post('/api/veilx/sdr/start', { freq_mhz: sdrFreqMhz, tx_gain: 30, rx_gain: 30, include_simulated: sdrIncludeSim })}
              className="px-3 py-1.5 rounded bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold"
            >
              Connect 2-SDR V2V
            </button>
          ) : (
            <button
              onClick={() => post('/api/veilx/sdr/stop')}
              className="px-3 py-1.5 rounded bg-rose-700 hover:bg-rose-600 text-white text-xs font-semibold"
            >
              Disconnect SDRs
            </button>
          )}
        </div>
      </div>

      {/* Main 3-Column Digital Twin */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
        {/* Vehicle A Panel */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4 space-y-3 text-xs font-mono">
          <div className="flex justify-between items-center border-b border-graphite-700 pb-2">
            <span className="font-bold text-sky-400">VEHICLE A (TX)</span>
            <StatusBadge state="SIMULATED" />
          </div>
          <div className="text-2xl font-bold text-slate-100">{vehA ? `${vehA.speed_kmh} km/h` : '—'}</div>
          <div className="space-y-1 text-slate-400">
            <div>Pos: ({vehA?.x_m ?? 0} m, {vehA?.y_m ?? 0} m)</div>
            <div>Accel: {vehA?.accel_mps2 ?? 0} m/s² | Hdg: {vehA?.heading_deg ?? 0}°</div>
            <div>Gas: {vehA?.accelerator_pct ?? 0}% | Brake: {vehA?.brake_pct ?? 0}%</div>
            <div>CAN Gateway: {snap?.can_gateway?.passed ?? 0} ok / {snap?.can_gateway?.blocked ?? 0} blk</div>
          </div>
          <div className="pt-2 space-y-2 border-t border-graphite-700">
            <label className="block text-slate-400">
              Target Speed ({vehA?.target_speed_mps ?? 18} m/s)
              <input
                type="range"
                min={0}
                max={35}
                value={vehA?.target_speed_mps ?? 18}
                onChange={(e) => post('/api/veilx/vehicle/control', { vehicle: 'a', target_speed_mps: Number(e.target.value) })}
                className="w-full"
              />
            </label>
            <button
              onClick={() => post('/api/veilx/vehicle/control', { vehicle: 'a', emergency_brake: !(vehA?.emergency_brake ?? false) })}
              className={`w-full py-1.5 rounded font-semibold ${
                vehA?.emergency_brake ? 'bg-rose-600 text-white' : 'bg-rose-950 border border-rose-700 text-rose-300'
              }`}
            >
              {vehA?.emergency_brake ? 'RELEASE E-BRAKE' : 'APPLY EMERGENCY BRAKE'}
            </button>
          </div>
        </div>

        {/* Center Top-Down Road & RF Animation */}
        <div className="lg:col-span-2 bg-graphite-900 border border-graphite-700 rounded-lg p-4 flex flex-col justify-between space-y-3">
          <div className={`px-3 py-2 rounded border text-xs font-mono flex items-center justify-between ${warningColor}`}>
            <span className="flex items-center gap-2 font-bold">
              <AlertTriangle className="w-4 h-4" /> {safety?.warning_level || 'NORMAL'}
            </span>
            <span>{safety?.reason}</span>
          </div>

          <svg viewBox="0 0 420 150" className="w-full h-44 bg-graphite-950 rounded border border-graphite-800">
            {/* Road */}
            <rect x="0" y="35" width="420" height="80" fill="#18202c" />
            <line x1="0" y1="75" x2="420" y2="75" stroke="#eab308" strokeDasharray="10 8" strokeWidth="1.5" />
            {/* Intersection crossroad */}
            <rect x="195" y="0" width="40" height="150" fill="#18202c" opacity="0.65" />

            {/* Vehicle B (Green/Emerald) */}
            {vehB && (
              <g transform={`translate(${Math.max(15, Math.min(400, vehB.x_m))}, ${75 - vehB.y_m * 6}) rotate(${-vehB.heading_deg})`}>
                <rect x="-12" y="-7" width="24" height="14" rx="3" fill="#10b981" />
                <text x="-10" y="-11" fill="#6ee7b7" fontSize="9" fontFamily="monospace">B</text>
              </g>
            )}

            {/* Vehicle A (Blue/Sky) */}
            {vehA && (
              <g transform={`translate(${Math.max(15, Math.min(400, vehA.x_m))}, ${75 - vehA.y_m * 6}) rotate(${-vehA.heading_deg})`}>
                <rect x="-12" y="-7" width="24" height="14" rx="3" fill={vehA.emergency_brake ? '#f43f5e' : '#38bdf8'} />
                <circle cx="0" cy="0" r="20" fill="none" stroke="#38bdf8" strokeOpacity="0.35" strokeDasharray="3 3" />
                <text x="-10" y="-11" fill="#7dd3fc" fontSize="9" fontFamily="monospace">A</text>
              </g>
            )}
          </svg>

          <div className="grid grid-cols-4 gap-2 text-center text-[11px] font-mono">
            <div className="p-2 rounded bg-graphite-950 border border-graphite-800">
              <div className="text-slate-400">TX / RX</div>
              <div className="text-slate-100">{analytics?.tx_count ?? 0} / {analytics?.rx_count ?? 0}</div>
            </div>
            <div className="p-2 rounded bg-graphite-950 border border-graphite-800">
              <div className="text-slate-400">Distance</div>
              <div className="text-slate-100">{safety?.relative_distance_m != null ? `${safety.relative_distance_m} m` : '—'}</div>
            </div>
            <div className="p-2 rounded bg-graphite-950 border border-graphite-800">
              <div className="text-slate-400">TTC</div>
              <div className="text-amber-300">{safety?.ttc_s != null ? `${safety.ttc_s} s` : 'N/A'}</div>
            </div>
            <div className="p-2 rounded bg-graphite-950 border border-graphite-800">
              <div className="text-slate-400">Msg Age</div>
              <div className="text-sky-300">{safety?.message_age_ms != null ? `${safety.message_age_ms} ms` : '—'}</div>
            </div>
          </div>
        </div>

        {/* Vehicle B Panel */}
        <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4 space-y-3 text-xs font-mono">
          <div className="flex justify-between items-center border-b border-graphite-700 pb-2">
            <span className="font-bold text-emerald-400">VEHICLE B (RX)</span>
            <StatusBadge state={plaus?.classification || 'IDLE'} />
          </div>
          <div className="text-2xl font-bold text-slate-100">{vehB ? `${vehB.speed_kmh} km/h` : '—'}</div>
          <div className="space-y-1 text-slate-400">
            <div>Local Pos: ({vehB?.x_m ?? 0} m, {vehB?.y_m ?? 0} m)</div>
            <div className="pt-1 text-slate-300 font-semibold">Decoded Veh A (from V2X):</div>
            <div>Claimed Speed: {rxA ? `${(rxA.speed_mps * 3.6).toFixed(1)} km/h` : '—'}</div>
            <div>E-Brake: {rxA ? (rxA.emergency_brake_engaged ? 'ENGAGED' : 'OFF') : '—'}</div>
            <div>Sec Fails: {analytics?.sec_fail_count ?? 0} | Replays: {analytics?.replay_reject_count ?? 0}</div>
          </div>
          <div className="pt-2 border-t border-graphite-700">
            <label className="block text-slate-400">
              Vehicle B Speed ({vehB?.target_speed_mps ?? 20} m/s)
              <input
                type="range"
                min={0}
                max={35}
                value={vehB?.target_speed_mps ?? 20}
                onChange={(e) => post('/api/veilx/vehicle/control', { vehicle: 'b', target_speed_mps: Number(e.target.value) })}
                className="w-full"
              />
            </label>
          </div>
        </div>
      </div>

      {/* Bottom Tabs: Packet Inspector | Security & Attack Console | PC5 Radio */}
      <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-4 space-y-4">
        <div className="flex gap-2 border-b border-graphite-700 pb-2">
          <button onClick={() => setSubTab('packets')} className={`px-3 py-1 rounded text-xs font-mono ${subTab === 'packets' ? 'bg-sky-600 text-white' : 'bg-graphite-800 text-slate-400'}`}>
            ETSI CAM/DENM Packet Inspector
          </button>
          <button onClick={() => setSubTab('security')} className={`px-3 py-1 rounded text-xs font-mono ${subTab === 'security' ? 'bg-sky-600 text-white' : 'bg-graphite-800 text-slate-400'}`}>
            Security & Adversarial Console
          </button>
          <button onClick={() => setSubTab('pc5')} className={`px-3 py-1 rounded text-xs font-mono ${subTab === 'pc5' ? 'bg-sky-600 text-white' : 'bg-graphite-800 text-slate-400'}`}>
            LTE-V2X PC5 Status
          </button>
        </div>

        {subTab === 'packets' && (
          <div className="overflow-x-auto max-h-64">
            <table className="w-full text-xs font-mono text-left">
              <thead className="text-slate-400 border-b border-graphite-700">
                <tr>
                  <th className="py-1.5 pr-3">Type</th>
                  <th className="py-1.5 pr-3">Signer</th>
                  <th className="py-1.5 pr-3">Security</th>
                  <th className="py-1.5 pr-3">Plausibility</th>
                  <th className="py-1.5">UPER Hex / Detail</th>
                </tr>
              </thead>
              <tbody>
                {(snap?.recent_packets || []).slice(0, 15).map((p: any) => (
                  <tr key={p.id} className="border-b border-graphite-800/60">
                    <td className="py-1.5 pr-3 text-sky-400">{p.message_type}</td>
                    <td className="py-1.5 pr-3">{p.signer_name || p.signer_id8}</td>
                    <td className="py-1.5 pr-3"><StatusBadge state={p.security_status} /></td>
                    <td className="py-1.5 pr-3"><StatusBadge state={p.plausibility?.classification || '—'} /></td>
                    <td className="py-1.5 text-slate-400 truncate max-w-md">{p.error || p.payload_hex}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {subTab === 'security' && (
          <div className="space-y-4">
            {/* Authenticated ECDH + AES-256-GCM Private Session & Report Export */}
            <div className="bg-graphite-950 border border-graphite-800 rounded p-3 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
                <span className="text-sky-400 font-semibold">ECDH + AES-256-GCM:</span>
                <button
                  onClick={() => post('/api/veilx/private/handshake')}
                  className="px-2.5 py-1 rounded bg-sky-700 hover:bg-sky-600 text-white"
                >
                  Establish ECDH Session
                </button>
                <input
                  type="text"
                  value={privInput}
                  onChange={(e) => setPrivInput(e.target.value)}
                  className="bg-graphite-900 border border-graphite-700 rounded px-2 py-1 text-slate-200 w-64"
                />
                <button
                  onClick={() => post('/api/veilx/private/send', { plaintext: privInput })}
                  className="px-2.5 py-1 rounded bg-emerald-700 hover:bg-emerald-600 text-white"
                >
                  Send Encrypted Diag
                </button>
              </div>
              <div className="flex gap-2 text-xs font-mono">
                <a
                  href="/api/veilx/report/export?fmt=json"
                  target="_blank"
                  rel="noreferrer"
                  className="px-2.5 py-1 rounded bg-graphite-800 hover:bg-graphite-700 border border-graphite-700 text-slate-200"
                >
                  Export JSON
                </a>
                <a
                  href="/api/veilx/report/export?fmt=csv"
                  target="_blank"
                  rel="noreferrer"
                  className="px-2.5 py-1 rounded bg-graphite-800 hover:bg-graphite-700 border border-graphite-700 text-slate-200"
                >
                  Export CSV
                </a>
              </div>
            </div>

            <div className="flex flex-wrap gap-2">
              {ATTACKS.map((a) => (
                <button
                  key={a.id}
                  onClick={() => post('/api/veilx/security/attack', { attack_type: a.id })}
                  className="px-2.5 py-1.5 rounded bg-graphite-800 hover:bg-graphite-700 border border-graphite-700 text-xs font-mono text-slate-200"
                >
                  {a.label}
                </button>
              ))}
            </div>
            <div className="overflow-x-auto max-h-48">
              <table className="w-full text-xs font-mono text-left">
                <thead className="text-slate-400 border-b border-graphite-700">
                  <tr>
                    <th className="py-1.5 pr-3">ID</th>
                    <th className="py-1.5 pr-3">Attack</th>
                    <th className="py-1.5 pr-3">Expected</th>
                    <th className="py-1.5 pr-3">Actual</th>
                    <th className="py-1.5">Result</th>
                  </tr>
                </thead>
                <tbody>
                  {(snap?.attack_results || []).map((r: any) => (
                    <tr key={r.attack_id} className="border-b border-graphite-800/60">
                      <td className="py-1.5 pr-3">{r.attack_id}</td>
                      <td className="py-1.5 pr-3 text-sky-300">{r.attack_type}</td>
                      <td className="py-1.5 pr-3">{r.expected}</td>
                      <td className="py-1.5 pr-3">{r.actual}</td>
                      <td className="py-1.5"><StatusBadge state={r.passed ? 'PASS' : 'FAIL'} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {subTab === 'pc5' && (
          <div className="space-y-3 text-xs font-mono">
            <div className="p-3 rounded bg-amber-950/50 border border-amber-700/60 text-amber-300">
              {pc5?.unavailability_reason || 'LTE_V2X_PC5_MODE4 status nominal.'}
            </div>
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
              {[
                ['SDR Detected', pc5?.sdr_detected],
                ['RF Configured', pc5?.rf_frontend_configured],
                ['Sync Acquired', pc5?.synchronization_acquired],
                ['PSCCH Decoded', pc5?.pscch_decoded],
                ['SCI Decoded', pc5?.sci_decoded],
                ['PSSCH Decoded', pc5?.pssch_tb_decoded],
                ['App Decoded', pc5?.app_packet_decoded],
                ['CAM/DENM Decoded', pc5?.cam_denm_decoded],
                ['Security Verified', pc5?.security_verified],
                ['REAL_PC5_RX', pc5?.real_pc5_message_received],
              ].map(([label, ok]) => (
                <div key={String(label)} className="p-2 rounded bg-graphite-950 border border-graphite-800 flex justify-between">
                  <span className="text-slate-400">{String(label)}</span>
                  <span className={ok ? 'text-emerald-400' : 'text-rose-400'}>{ok ? 'TRUE' : 'FALSE'}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
