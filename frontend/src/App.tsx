import React, { useEffect, useState } from 'react';
import {
  Activity,
  CheckCircle2,
  Cpu,
  FileText,
  LayoutDashboard,
  Radio,
  Send,
  Waves,
} from 'lucide-react';
import { api } from './services/api';
import { useTelemetry } from './hooks/useTelemetry';
import { SystemOverviewPage } from './pages/SystemOverviewPage';
import { HardwareManagerPage } from './pages/HardwareManagerPage';
import { TransmitterPage } from './pages/TransmitterPage';
import { ReceiverPage } from './pages/ReceiverPage';
import { SignalAnalyzerPage } from './pages/SignalAnalyzerPage';
import { ValidationCenterPage } from './pages/ValidationCenterPage';
import { LogsDiagnosticsPage } from './pages/LogsDiagnosticsPage';
import { VeilXDashboardPage } from './pages/VeilXDashboardPage';
import { USRPWirelessLinkPage } from './pages/USRPWirelessLinkPage';
import { TwoSdrV2VChatPage } from './pages/TwoSdrV2VChatPage';
import type { RadioConfigPayload, ValidationReport } from './types/sdr';

type PageId = 'usrp-link' | 'v2v-chat' | 'veilx' | 'overview' | 'hardware' | 'transmitter' | 'receiver' | 'analyzer' | 'validation' | 'logs';

const NAV_ITEMS: Array<{ id: PageId; label: string; icon: React.FC<{ className?: string }> }> = [
  { id: 'usrp-link', label: 'USRP-2900 Link', icon: Radio },
  { id: 'v2v-chat', label: '2-SDR V2V Live', icon: Send },
  { id: 'veilx', label: 'VEIL-X Digital Twin', icon: Activity },
  { id: 'overview', label: 'Raw SDR Overview', icon: LayoutDashboard },
  { id: 'hardware', label: 'Hardware Manager', icon: Cpu },
  { id: 'transmitter', label: 'Transmitter', icon: Send },
  { id: 'receiver', label: 'Receiver', icon: Radio },
  { id: 'analyzer', label: 'Signal Analyzer', icon: Waves },
  { id: 'validation', label: 'Validation Center', icon: CheckCircle2 },
  { id: 'logs', label: 'Logs & Diagnostics', icon: FileText },
];

export default function App() {
  const [page, setPage] = useState<PageId>('usrp-link');
  const { state, setState } = useTelemetry();
  const [supportedMods, setSupportedMods] = useState<string[]>(['GFSK', '2-FSK', 'BPSK', 'QPSK']);
  const [config, setConfig] = useState<RadioConfigPayload>({
    center_freq_hz: 915_000_000,
    sample_rate_hz: 1_000_000,
    bandwidth_hz: 1_000_000,
    tx_gain_db: 30,
    rx_gain_db: 30,
    modulation: 'GFSK',
    samples_per_symbol: 8,
    bt: 0.5,
    rolloff: 0.35,
    packet_size: 512,
    inter_packet_ms: 20,
    use_fec: false,
  });
  const [latestValidation, setLatestValidation] = useState<ValidationReport | null>(null);

  const refreshHealth = async () => {
    try {
      const h = await api.health();
      setSupportedMods(h.supported_modulations);
      setConfig(h.active_config);
      setState((s) => ({ ...s, hardware: h.hardware, tx: h.tx, rx: h.rx }));
    } catch {
      // backend might be starting
    }
  };

  useEffect(() => {
    refreshHealth();
  }, []);

  return (
    <div className="min-h-screen flex bg-graphite-950 text-slate-200">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 bg-graphite-900 border-r border-graphite-700 flex flex-col">
        <div className="p-4 border-b border-graphite-700">
          <div className="flex items-center gap-2 text-sky-400 font-bold tracking-wide text-sm">
            <Activity className="w-5 h-5" />
            DUAL-SDR LAB
          </div>
          <div className="text-[11px] font-mono text-slate-400 mt-1">RF Transceiver & Validation</div>
        </div>
        <nav className="flex-1 p-2 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = page === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setPage(item.id)}
                className={`w-full flex items-center gap-2.5 px-3 py-2 rounded text-xs font-medium transition-colors ${
                  active
                    ? 'bg-sky-600/20 text-sky-300 border border-sky-500/40'
                    : 'text-slate-400 hover:bg-graphite-800 hover:text-slate-200'
                }`}
              >
                <Icon className="w-4 h-4" />
                {item.label}
              </button>
            );
          })}
        </nav>
        <div className="p-3 border-t border-graphite-700 text-[11px] font-mono text-slate-400">
          WS: <span className={state.wsConnected ? 'text-emerald-400' : 'text-rose-400'}>{state.wsConnected ? 'LIVE' : 'OFFLINE'}</span>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 p-6 overflow-y-auto">
        <header className="flex items-center justify-between mb-6 pb-3 border-b border-graphite-800">
          <h1 className="text-lg font-semibold text-slate-100">
            {NAV_ITEMS.find((n) => n.id === page)?.label}
          </h1>
          {state.lastError && (
            <div className="px-3 py-1 rounded bg-rose-950 border border-rose-700 text-rose-300 text-xs font-mono">
              {state.lastError}
            </div>
          )}
        </header>

        {page === 'usrp-link' && <USRPWirelessLinkPage />}
        {page === 'v2v-chat' && <TwoSdrV2VChatPage liveSnap={state.veilx} />}
        {page === 'veilx' && <VeilXDashboardPage liveSnap={state.veilx} />}
        {page === 'overview' && (
          <SystemOverviewPage
            hardware={state.hardware}
            tx={state.tx}
            rx={state.rx}
            config={config}
            latestValidation={latestValidation}
            wsConnected={state.wsConnected}
          />
        )}
        {page === 'hardware' && <HardwareManagerPage hardware={state.hardware} onRefresh={refreshHealth} />}
        {page === 'transmitter' && (
          <TransmitterPage
            config={config}
            onConfigChange={setConfig}
            hardware={state.hardware}
            tx={state.tx}
            supportedModulations={supportedMods}
          />
        )}
        {page === 'receiver' && <ReceiverPage rx={state.rx} />}
        {page === 'analyzer' && <SignalAnalyzerPage tx={state.tx} rx={state.rx} />}
        {page === 'validation' && (
          <ValidationCenterPage latestReport={latestValidation} onReport={setLatestValidation} />
        )}
        {page === 'logs' && <LogsDiagnosticsPage />}
      </main>
    </div>
  );
}
