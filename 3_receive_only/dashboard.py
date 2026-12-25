import argparse
import collections
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import pathlib
import queue
import threading
import time
import webbrowser

import numpy as np
import uhd

from phy_modem import SAMPLE_RATE, detect_and_decode, modulate_packet
from usrp_helpers import discover_usrp_serials, open_usrp

UI_PATH = pathlib.Path(__file__).with_name("dashboard_ui.html")


class RadioBridge:
    def __init__(self, role: str, tx_serial: str, rx_serial: str, freq_hz: float, tx_gain: float, rx_gain: float):
        self.role = role
        self.tx_serial = tx_serial
        self.rx_serial = rx_serial
        self.freq_hz = freq_hz
        self.tx_gain = tx_gain
        self.rx_gain = rx_gain

        self.status = "starting"
        self.error = None
        self.tdd_single = False
        self.overruns = 0
        self.sent_count = 0
        self.rx_count = 0
        self.last_snr_db = None
        self.last_cfo_hz = None
        self.last_sync = None

        self._seq = 1
        self._sent_log = collections.deque(maxlen=200)
        self._rx_log = collections.deque(maxlen=200)
        self._seen_keys = set()
        self._recent_self_sent = {}

        self._lock = threading.Lock()
        self._tx_lock = threading.Lock()
        self._config_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._decode_queue = queue.Queue(maxsize=12)
        self._mute_rx_until = 0.0
        self._reset_rx_ring = False

        self.rx_usrp = None
        self.tx_usrp = None
        self.rx_streamer = None
        self.tx_streamer = None
        self._rx_thread = None
        self._decode_thread = None

    def _detect_serial(self, usrp, is_tx: bool, fallback: str) -> str:
        try:
            info = usrp.get_usrp_tx_info(0) if is_tx else usrp.get_usrp_rx_info(0)
            return info.get("mboard_serial") or fallback
        except Exception:
            return fallback

    def start(self):
        try:
            st_args = uhd.usrp.StreamArgs("fc32", "sc16")
            st_args.channels = [0]

            if self.role == "both" and (self.tx_serial == "auto" or self.rx_serial == "auto"):
                serials = discover_usrp_serials()
                if len(serials) >= 2:
                    if "31EEB00" in serials and "31EEB09" in serials:
                        self.tx_serial = "31EEB00"
                        self.rx_serial = "31EEB09"
                    else:
                        self.tx_serial = serials[0]
                        self.rx_serial = serials[1]
                    self.tdd_single = False
                elif len(serials) == 1:
                    self.tx_serial = serials[0]
                    self.rx_serial = serials[0]
                    self.tdd_single = True
                else:
                    self.tdd_single = True

            if self.role == "both" and (self.tdd_single or (self.tx_serial == self.rx_serial and self.tx_serial not in ("remote", "auto"))):
                self.tdd_single = True
                self.status = "initializing_tdd"
                shared_usrp = open_usrp(self.rx_serial)
                det = self._detect_serial(shared_usrp, False, self.rx_serial)
                self.rx_serial = det
                self.tx_serial = det
                self.rx_usrp = shared_usrp
                self.tx_usrp = shared_usrp
            else:
                if self.role in ("both", "rx"):
                    self.status = "initializing_rx"
                    self.rx_usrp = open_usrp(self.rx_serial)
                    self.rx_serial = self._detect_serial(self.rx_usrp, False, self.rx_serial)
                    if self.role == "both":
                        time.sleep(0.5)

                if self.role in ("both", "tx"):
                    self.status = "initializing_tx"
                    self.tx_usrp = open_usrp(self.tx_serial)
                    self.tx_serial = self._detect_serial(self.tx_usrp, True, self.tx_serial)

            self._apply_radio_settings(self.freq_hz, self.tx_gain, self.rx_gain)

            if self.rx_usrp is not None:
                self.rx_streamer = self.rx_usrp.get_rx_stream(st_args)
                self._decode_thread = threading.Thread(target=self._decode_loop, daemon=True)
                self._decode_thread.start()
                self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True)
                self._rx_thread.start()

            if self.tx_usrp is not None:
                self.tx_streamer = self.tx_usrp.get_tx_stream(st_args)

            self.status = "online"
        except Exception as exc:
            self.status = "error"
            self.error = str(exc)
            raise

    def _apply_radio_settings(self, freq_hz: float, tx_gain: float, rx_gain: float):
        freq_hz = float(np.clip(freq_hz, 70e6, 6000e6))
        tx_gain = float(np.clip(tx_gain, 0.0, 75.0))
        rx_gain = float(np.clip(rx_gain, 0.0, 70.0))

        with self._tx_lock, self._config_lock:
            if self.rx_usrp is not None:
                self.rx_usrp.set_rx_rate(SAMPLE_RATE, 0)
                self.rx_usrp.set_rx_antenna("TX/RX", 0)
                self.rx_usrp.set_rx_freq(uhd.libpyuhd.types.tune_request(freq_hz), 0)
                self.rx_usrp.set_rx_gain(rx_gain, 0)

            if self.tx_usrp is not None:
                self.tx_usrp.set_tx_rate(SAMPLE_RATE, 0)
                self.tx_usrp.set_tx_antenna("TX/RX", 0)
                self.tx_usrp.set_tx_freq(uhd.libpyuhd.types.tune_request(freq_hz), 0)
                self.tx_usrp.set_tx_gain(tx_gain, 0)

            self.freq_hz = freq_hz
            self.tx_gain = tx_gain
            self.rx_gain = rx_gain

    def update_config(self, freq_mhz: float, tx_gain: float, rx_gain: float):
        self._apply_radio_settings(freq_mhz * 1e6, tx_gain, rx_gain)

    def send_message(self, message: str, repeats: int = 3) -> dict:
        if self.tx_streamer is None:
            raise RuntimeError("Transmit is disabled in RX-only mode")
        if self.status != "online":
            raise RuntimeError(f"Radios not online (status={self.status})")
        payload = message.encode("utf-8")
        if not payload:
            raise ValueError("Message cannot be empty")
        if len(payload) > 1024:
            raise ValueError("Message too long (max 1024 bytes)")

        pad_head = np.zeros(1024, dtype=np.complex64)
        pad_tail = np.zeros(1024, dtype=np.complex64)

        with self._tx_lock:
            with self._lock:
                seq = self._seq
                self._seq = (self._seq % 65535) + 1
                if self.tdd_single:
                    self._recent_self_sent[(seq, payload)] = time.monotonic() + 4.0
                    self._mute_rx_until = time.monotonic() + 1.0
                    self._reset_rx_ring = True
            pkt = np.concatenate([pad_head, modulate_packet(seq, payload, amp=0.55), pad_tail])
            for _ in range(repeats):
                md = uhd.types.TXMetadata()
                md.start_of_burst = True
                md.end_of_burst = True
                self.tx_streamer.send(pkt[None, :], md, timeout=1.0)
                time.sleep(0.06)
            if self.tdd_single:
                with self._lock:
                    self._mute_rx_until = time.monotonic() + 0.15
                    self._reset_rx_ring = True

        entry = {
            "seq": seq,
            "time": datetime.now().strftime("%H:%M:%S"),
            "msg": message,
            "bytes": len(payload),
            "freq_mhz": round(self.freq_hz / 1e6, 3),
            "tx_gain": self.tx_gain,
            "repeats": repeats,
        }
        with self._lock:
            self.sent_count += 1
            self._sent_log.append(entry)
        return entry

    def clear_logs(self):
        with self._lock:
            self._sent_log.clear()
            self._rx_log.clear()
            self._seen_keys.clear()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "role": self.role,
                "tdd_single": self.tdd_single,
                "status": self.status,
                "error": self.error,
                "tx_serial": self.tx_serial,
                "rx_serial": self.rx_serial,
                "sample_rate_ksps": SAMPLE_RATE / 1e3,
                "freq_mhz": round(self.freq_hz / 1e6, 3),
                "tx_gain": self.tx_gain,
                "rx_gain": self.rx_gain,
                "overruns": self.overruns,
                "sent_count": self.sent_count,
                "rx_count": self.rx_count,
                "last_snr_db": self.last_snr_db,
                "last_cfo_hz": self.last_cfo_hz,
                "last_sync": self.last_sync,
                "sent": list(self._sent_log),
                "received": list(self._rx_log),
            }

    def _rx_loop(self):
        chunk_samps = 16384
        window_samps = int(0.35 * SAMPLE_RATE)
        overlap_samps = 40960
        buf = np.empty((1, chunk_samps), dtype=np.complex64)
        ring = np.zeros(0, dtype=np.complex64)
        md = uhd.types.RXMetadata()

        cmd = uhd.types.StreamCMD(uhd.types.StreamMode.start_cont)
        cmd.stream_now = True
        self.rx_streamer.issue_stream_cmd(cmd)

        discard_remaining = 32768
        try:
            while not self._stop_event.is_set():
                got = self.rx_streamer.recv(buf, md, timeout=0.5)
                if md.error_code == uhd.types.RXMetadataErrorCode.overflow:
                    with self._lock:
                        self.overruns += 1
                    continue
                if md.error_code == uhd.types.RXMetadataErrorCode.timeout:
                    continue
                if md.error_code != uhd.types.RXMetadataErrorCode.none:
                    continue
                if got <= 0:
                    continue

                chunk = buf[0, :got]
                if discard_remaining > 0:
                    drop = min(discard_remaining, len(chunk))
                    discard_remaining -= drop
                    chunk = chunk[drop:]
                    if len(chunk) == 0:
                        continue

                if self.tdd_single:
                    now_m = time.monotonic()
                    if self._reset_rx_ring:
                        ring = np.zeros(0, dtype=np.complex64)
                        self._reset_rx_ring = False
                    if now_m < self._mute_rx_until:
                        continue

                ring = np.concatenate([ring, chunk])
                if len(ring) >= window_samps:
                    try:
                        self._decode_queue.put_nowait(ring.copy())
                    except queue.Full:
                        pass
                    ring = ring[-overlap_samps:]
        finally:
            try:
                stop_cmd = uhd.types.StreamCMD(uhd.types.StreamMode.stop_cont)
                self.rx_streamer.issue_stream_cmd(stop_cmd)
            except Exception:
                pass

    def _decode_loop(self):
        while not self._stop_event.is_set():
            try:
                win = self._decode_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            pkts = detect_and_decode(win)
            if not pkts:
                continue
            now = datetime.now().strftime("%H:%M:%S")
            now_m = time.monotonic()
            with self._lock:
                for p in pkts:
                    key = (p["seq"], p["payload"])
                    if key in self._recent_self_sent and now_m < self._recent_self_sent[key]:
                        continue
                    if key in self._seen_keys:
                        continue
                    self._seen_keys.add(key)
                    if len(self._seen_keys) > 500:
                        self._seen_keys.clear()
                    text = p["payload"].decode("utf-8", errors="replace")
                    snr = round(float(p["snr_db"]), 1)
                    cfo = round(float(p["cfo_hz"]), 1)
                    sync_val = round(float(p["sync_corr"]), 3)
                    self.rx_count += 1
                    self.last_snr_db = snr
                    self.last_cfo_hz = cfo
                    self.last_sync = sync_val
                    self._rx_log.append(
                        {
                            "seq": p["seq"],
                            "time": now,
                            "msg": text,
                            "bytes": len(p["payload"]),
                            "snr_db": snr,
                            "cfo_hz": cfo,
                            "sync_corr": sync_val,
                            "freq_mhz": round(self.freq_hz / 1e6, 3),
                        }
                    )

    def stop(self):
        self._stop_event.set()
        if self._rx_thread is not None and self._rx_thread.is_alive():
            self._rx_thread.join(timeout=2.0)
        if self._decode_thread is not None and self._decode_thread.is_alive():
            self._decode_thread.join(timeout=2.0)


def make_handler(bridge: RadioBridge):
    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, code: int, data: dict):
            raw = json.dumps(data).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                html = UI_PATH.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return
            if self.path.startswith("/api/state"):
                self._send_json(HTTPStatus.OK, bridge.snapshot())
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self):
            try:
                if self.path == "/api/send":
                    body = self._read_json()
                    entry = bridge.send_message(str(body.get("message", "")), repeats=int(body.get("repeats", 3)))
                    self._send_json(HTTPStatus.OK, {"ok": True, "entry": entry})
                    return
                if self.path == "/api/config":
                    body = self._read_json()
                    bridge.update_config(
                        float(body.get("freq_mhz", bridge.freq_hz / 1e6)),
                        float(body.get("tx_gain", bridge.tx_gain)),
                        float(body.get("rx_gain", bridge.rx_gain)),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "state": bridge.snapshot()})
                    return
                if self.path == "/api/clear":
                    bridge.clear_logs()
                    self._send_json(HTTPStatus.OK, {"ok": True})
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})

    return DashboardHandler


def main():
    parser = argparse.ArgumentParser(description="NI USRP-2900 Web Messaging Dashboard (Both, TX-Only, or RX-Only)")
    parser.add_argument("--role", choices=["both", "tx", "rx"], default="both")
    parser.add_argument("--tx-serial", default=None)
    parser.add_argument("--rx-serial", default=None)
    parser.add_argument("--freq", type=float, default=866.0e6)
    parser.add_argument("--tx-gain", type=float, default=30.0)
    parser.add_argument("--rx-gain", type=float, default=30.0)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if args.role == "both":
        tx_serial = args.tx_serial or "auto"
        rx_serial = args.rx_serial or "auto"
    elif args.role == "tx":
        tx_serial = args.tx_serial or "auto"
        rx_serial = "remote"
    else:
        tx_serial = "remote"
        rx_serial = args.rx_serial or "auto"

    bridge = RadioBridge(args.role, tx_serial, rx_serial, args.freq, args.tx_gain, args.rx_gain)
    print(f"Starting USRP-2900 bridge (role={args.role}, RX={rx_serial}, TX={tx_serial})...")
    bridge.start()
    print(f"Online (role={args.role}, TX={bridge.tx_serial}, RX={bridge.rx_serial}) @ {args.freq/1e6:.2f} MHz")

    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(bridge))
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Dashboard running at {url} (Press Ctrl+C to stop)")

    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down dashboard...")
    finally:
        server.shutdown()
        bridge.stop()


if __name__ == "__main__":
    main()
