import React, { useState } from 'react';
import { RefreshCw, Plug, Unplug, ShieldCheck } from 'lucide-react';
import { api } from '../services/api';
import { StatusBadge } from '../components/StatusBadge';
import type { DeviceCapabilities, HardwareSnapshot } from '../types/sdr';

interface Props {
  hardware: HardwareSnapshot | null;
  onRefresh: () => void;
}

export function HardwareManagerPage({ hardware, onRefresh }: Props) {
  const [includeSim, setIncludeSim] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [capsMap, setCapsMap] = useState<Record<string, DeviceCapabilities>>({});

  // Safety form
  const [cabled, setCabled] = useState(hardware?.safety.cabled_attenuated_confirmed ?? false);
  const [attenDb, setAttenDb] = useState(hardware?.safety.attenuation_db ?? 30);
  const [authFreq, setAuthFreq] = useState(hardware?.safety.authorized_frequency_confirmed ?? false);

  const discover = async () => {
    setBusy(true);
    setErr(null);
    try {
      const res = await api.discoverDevices(includeSim);
      setMsg(`Discovered ${res.devices.length} device(s).`);
      onRefresh();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const connect = async (serial: string, role?: 'tx' | 'rx') => {
    setErr(null);
    try {
      const res = await api.connectDevice(serial, role);
      setCapsMap((m) => ({ ...m, [serial]: res.capabilities }));
      setMsg(`Connected ${serial}${role ? ` as ${role.toUpperCase()}` : ''}.`);
      onRefresh();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const disconnect = async (serial: string) => {
    setErr(null);
    try {
      await api.disconnectDevice(serial);
      setMsg(`Disconnected ${serial}.`);
      onRefresh();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const fetchCaps = async (serial: string) => {
    try {
      const res = await api.getCapabilities(serial);
      setCapsMap((m) => ({ ...m, [serial]: res.capabilities }));
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const saveSafety = async () => {
    setErr(null);
    try {
      const res = await api.confirmSafety({
        cabled_attenuated_confirmed: cabled,
        attenuation_db: attenDb,
        tx_max_power_dbm: 10,
        rx_max_input_dbm: -15,
        authorized_frequency_confirmed: authFreq,
      });
      setMsg(res.message);
      onRefresh();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 bg-graphite-900 border border-graphite-700 rounded-lg p-4">
        <div className="flex items-center gap-4">
          <button
            onClick={discover}
            disabled={busy}
            className="inline-flex items-center gap-2 px-4 py-2 rounded bg-sky-600 hover:bg-sky-500 text-white text-sm font-medium disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 ${busy ? 'animate-spin' : ''}`} />
            Detect SDR Devices
          </button>
          <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={includeSim}
              onChange={(e) => setIncludeSim(e.target.checked)}
              className="rounded border-slate-600 bg-graphite-800"
            />
            Include Software-Simulated SDR Pair (Non-Hardware)
          </label>
        </div>
        <div className="flex gap-2 text-xs font-mono">
          {hardware &&
            Object.entries(hardware.drivers).map(([drv, info]) => (
              <span key={drv} className="px-2 py-1 rounded bg-graphite-800 border border-graphite-700">
                {drv.toUpperCase()}: <span className={info.available ? 'text-emerald-400' : 'text-amber-400'}>{info.available ? 'OK' : 'MISSING'}</span>
              </span>
            ))}
        </div>
      </div>

      {msg && <div className="p-3 rounded bg-emerald-950/50 border border-emerald-700/60 text-emerald-300 text-xs font-mono">{msg}</div>}
      {err && <div className="p-3 rounded bg-rose-950/60 border border-rose-700/60 text-rose-300 text-xs font-mono">{err}</div>}

      {/* Discovered Devices */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {hardware?.discovered.length === 0 && (
          <div className="col-span-2 bg-graphite-900 border border-graphite-700 rounded-lg p-6 text-center text-sm text-slate-400">
            No physical SDR devices detected on USB. Connect your SDRs via USB 3.0 and click <strong>Detect SDR Devices</strong>, or enable the software-simulated SDR pair for offline DSP testing.
          </div>
        )}
        {hardware?.discovered.map((dev) => {
          const isConnected = hardware.connected.includes(dev.serial);
          const role = hardware.tx_serial === dev.serial ? 'TX' : hardware.rx_serial === dev.serial ? 'RX' : null;
          const caps = capsMap[dev.serial];
          return (
            <div key={dev.serial} className="bg-graphite-900 border border-graphite-700 rounded-lg p-4 space-y-3">
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="font-semibold text-slate-100">{dev.name}</h3>
                    {dev.is_simulated && <StatusBadge state="SIMULATED" />}
                    {role && <StatusBadge state={`ASSIGNED ${role}`} />}
                  </div>
                  <p className="text-xs font-mono text-slate-400">
                    {dev.manufacturer} · {dev.model} · S/N: {dev.serial}
                  </p>
                </div>
                <StatusBadge state={isConnected ? 'CONNECTED' : 'DISCONNECTED'} />
              </div>

              <div className="text-xs font-mono text-slate-400 space-y-1">
                <div>Driver: {dev.driver.toUpperCase()} ({dev.driver_status})</div>
                <div>USB: {dev.usb_status}</div>
                {caps && (
                  <div className="pt-1 text-slate-300">
                    TX: {caps.tx_supported ? 'Yes' : 'No (RX-only)'} | RX: {caps.rx_supported ? 'Yes' : 'No'} | Freq:{' '}
                    {(caps.freq_range_hz.min / 1e6).toFixed(0)}–{(caps.freq_range_hz.max / 1e6).toFixed(0)} MHz | Max Rate:{' '}
                    {(caps.sample_rate_range_hz.max / 1e6).toFixed(1)} MSps
                  </div>
                )}
              </div>

              <div className="flex flex-wrap gap-2 pt-2 border-t border-graphite-700">
                <button
                  onClick={() => connect(dev.serial, 'tx')}
                  disabled={caps ? !caps.tx_supported : false}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 text-white text-xs font-medium disabled:opacity-40"
                >
                  <Plug className="w-3.5 h-3.5" /> Assign TX
                </button>
                <button
                  onClick={() => connect(dev.serial, 'rx')}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded bg-sky-700 hover:bg-sky-600 text-white text-xs font-medium"
                >
                  <Plug className="w-3.5 h-3.5" /> Assign RX
                </button>
                <button
                  onClick={() => fetchCaps(dev.serial)}
                  className="px-3 py-1.5 rounded bg-graphite-800 hover:bg-graphite-700 text-slate-200 text-xs"
                >
                  Capabilities
                </button>
                {isConnected && (
                  <button
                    onClick={() => disconnect(dev.serial)}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded bg-rose-800 hover:bg-rose-700 text-white text-xs"
                  >
                    <Unplug className="w-3.5 h-3.5" /> Disconnect
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* RF Safety Verification Panel */}
      <div className="bg-graphite-900 border border-graphite-700 rounded-lg p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-200 flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-amber-400" /> Laboratory RF Safety Gate (Mandatory Before Physical TX)
          </h3>
          <StatusBadge state={hardware?.safety.rf_path_safe ? 'PASS' : 'UNVERIFIED'} />
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
          <label className="flex items-center gap-2 text-slate-300">
            <input type="checkbox" checked={cabled} onChange={(e) => setCabled(e.target.checked)} />
            Cabled (≥30 dB atten.) OR Over-the-Air ISM (≥0.5m separation) verified
          </label>
          <label className="flex items-center gap-2 text-slate-300">
            <span>Attenuation (dB, min {hardware?.safety.required_min_attenuation_db ?? 30} dB):</span>
            <input
              type="number"
              value={attenDb}
              onChange={(e) => setAttenDb(Number(e.target.value))}
              className="w-20 px-2 py-1 rounded bg-graphite-800 border border-graphite-700 font-mono text-slate-100"
            />
          </label>
          <label className="flex items-center gap-2 text-slate-300">
            <input type="checkbox" checked={authFreq} onChange={(e) => setAuthFreq(e.target.checked)} />
            Authorized laboratory frequency confirmed
          </label>
        </div>
        <div className="flex items-center justify-between pt-2">
          <span className="text-xs font-mono text-slate-400">{hardware?.safety.rf_path_message}</span>
          <button onClick={saveSafety} className="px-4 py-1.5 rounded bg-amber-600 hover:bg-amber-500 text-white text-xs font-semibold">
            Verify & Save RF Safety
          </button>
        </div>
      </div>
    </div>
  );
}
