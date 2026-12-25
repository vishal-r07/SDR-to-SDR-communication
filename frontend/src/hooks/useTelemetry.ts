import { useEffect, useRef, useState } from 'react';
import type { HardwareSnapshot, PacketRecord, RxTelemetry, TxTelemetry } from '../types/sdr';

export interface TelemetryState {
  wsConnected: boolean;
  hardware: HardwareSnapshot | null;
  tx: TxTelemetry | null;
  rx: RxTelemetry | null;
  veilx: Record<string, unknown> | null;
  recentPackets: PacketRecord[];
  lastError: string | null;
}

export function useTelemetry() {
  const [state, setState] = useState<TelemetryState>({
    wsConnected: false,
    hardware: null,
    tx: null,
    rx: null,
    veilx: null,
    recentPackets: [],
    lastError: null,
  });
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    let closed = false;
    let reconnectTimer: number | undefined;

    const connect = () => {
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const url = `${proto}//${window.location.host}/ws/telemetry`;
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!closed) {
          setState((s) => ({ ...s, wsConnected: true }));
        }
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'hardware') {
            setState((s) => ({ ...s, hardware: msg.data }));
          } else if (msg.type === 'tx') {
            setState((s) => ({ ...s, tx: msg.data }));
          } else if (msg.type === 'rx') {
            setState((s) => ({ ...s, rx: msg.data }));
          } else if (msg.type === 'veilx') {
            setState((s) => ({ ...s, veilx: msg.data }));
          } else if (msg.type === 'packet') {
            setState((s) => ({
              ...s,
              recentPackets: [msg.data, ...s.recentPackets].slice(0, 100),
            }));
          } else if (msg.type === 'error') {
            setState((s) => ({ ...s, lastError: msg.data?.message || 'Unknown error' }));
          }
        } catch {
          // ignore malformed message
        }
      };

      ws.onclose = () => {
        if (!closed) {
          setState((s) => ({ ...s, wsConnected: false }));
          reconnectTimer = window.setTimeout(connect, 2000);
        }
      };
    };

    connect();
    return () => {
      closed = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      wsRef.current?.close();
    };
  }, []);

  return { state, setState };
}
