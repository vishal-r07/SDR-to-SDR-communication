#!/usr/bin/env python3
"""UNO Q (2GB RAM) Terminal-Only C-V2X Receiver (SDR 2).

Receives over NI USRP-2900 (TX1 RX1 / TX/RX port), decodes 3GPP Rel-14 LTE-V2X PC5 frames,
verifies CRC-24A, and prints received C-V2X messages in terminal. Zero web UI, minimal RAM.
"""

from __future__ import annotations

import argparse
import collections
from datetime import datetime
import json
import queue
import threading

import numpy as np
import uhd

from pc5_lite import SAMPLE_RATE, decode_pc5_rel14_cam, detect_and_decode


def main() -> None:
    parser = argparse.ArgumentParser(description="UNO Q 2GB-RAM C-V2X Receiver (SDR 2)")
    parser.add_argument("--serial", default="auto", help="USRP serial or 'auto'")
    parser.add_argument("--freq", type=float, default=5890e6, help="Center freq Hz (default 5890e6 C-V2X, or 866e6)")
    parser.add_argument("--rx-gain", type=float, default=30.0, help="RX gain dB (default 30)")
    args = parser.parse_args()

    addr = "type=b200" if args.serial.lower() == "auto" else f"type=b200,serial={args.serial}"
    print(f"[UNOQ-RX] Opening USRP ({addr})...")
    usrp = uhd.usrp.MultiUSRP(addr)
    usrp.set_rx_rate(SAMPLE_RATE, 0)
    usrp.set_rx_antenna("TX/RX", 0)
    usrp.set_rx_freq(uhd.libpyuhd.types.tune_request(args.freq), 0)
    usrp.set_rx_gain(args.rx_gain, 0)

    st_args = uhd.usrp.StreamArgs("fc32", "sc16")
    st_args.channels = [0]
    rx_stream = usrp.get_rx_stream(st_args)

    stop_evt = threading.Event()
    # Small bounded queue (maxsize=4) keeps RAM strictly < 15 MB even on 2GB SBC
    decode_q: queue.Queue = queue.Queue(maxsize=4)
    seen = collections.deque(maxlen=128)

    def decode_worker() -> None:
        while not stop_evt.is_set():
            try:
                win = decode_q.get(timeout=0.25)
            except queue.Empty:
                continue
            pkts = detect_and_decode(win, sample_rate=SAMPLE_RATE)
            for p in pkts:
                key = (p["seq"], p["payload"])
                if key in seen:
                    continue
                seen.append(key)

                pc5 = decode_pc5_rel14_cam(p["payload"])
                ts = datetime.now().strftime("%H:%M:%S")
                if pc5 is None:
                    raw_txt = p["payload"].decode("utf-8", errors="replace")
                    print(
                        f"[{ts}] RX #{p['seq']:<5d} | RAW (non-PC5) | "
                        f"SNR={p['snr_db']:.1f}dB CFO={p['cfo_hz']:.0f}Hz | {raw_txt}"
                    )
                    continue

                inner = pc5["payload"].decode("utf-8", errors="replace")
                try:
                    cam = json.loads(inner)
                    if "spd" in cam:
                        summary = (
                            f"{cam.get('type','CAM')}/{cam.get('state')} | "
                            f"Spd={cam.get('spd')}km/h Hdg={cam.get('hdg')}deg Acc={cam.get('acc')}m/s2 | "
                            f"Pos=({cam.get('lat')},{cam.get('lon')},{cam.get('alt')}m) | "
                            f"Brk={cam.get('brk')} EBrk={cam.get('ebrk')} Cat={cam.get('cat')} "
                            f"NavIC={cam.get('navic')} Load={cam.get('load')} HL={cam.get('hl')} Siren={cam.get('siren')}"
                        )
                    else:
                        summary = (
                            f"{cam.get('state', 'CAM')} | ID={cam.get('id')} | "
                            f"Speed={cam.get('spd_kmh')} km/h | Hdg={cam.get('hdg')} deg | Brake={cam.get('brake')}"
                        )
                except Exception:
                    summary = inner

                print(
                    f"[{ts}] RX #{p['seq']:<5d} | DFN={pc5['dfn']:4d} SF={pc5['subframe']} "
                    f"PPPP={pc5['pppp']} MCS={pc5['mcs']} {pc5['src_l2_id']}->{pc5['dst_l2_id']} CRC24A=OK | "
                    f"SNR={p['snr_db']:.1f}dB CFO={p['cfo_hz']:.0f}Hz | {summary}"
                )

    t_dec = threading.Thread(target=decode_worker, daemon=True)
    t_dec.start()

    chunk_samps = 16384
    window_samps = int(0.30 * SAMPLE_RATE)  # 150,000 samples (~1.2 MB)
    overlap_samps = 32768
    buf = np.empty((1, chunk_samps), dtype=np.complex64)
    ring = np.zeros(0, dtype=np.complex64)
    md = uhd.types.RXMetadata()

    cmd = uhd.types.StreamCMD(uhd.types.StreamMode.start_cont)
    cmd.stream_now = True
    rx_stream.issue_stream_cmd(cmd)
    discard = 32768

    print(f"[UNOQ-RX] ONLINE @ {args.freq / 1e6:.2f} MHz | RX Gain={args.rx_gain} dB | 3GPP Rel-14 PC5 Mode 4")
    print("[UNOQ-RX] Listening on TX/RX antenna... (Ctrl+C to stop)\n")

    try:
        while not stop_evt.is_set():
            got = rx_stream.recv(buf, md, timeout=0.5)
            if md.error_code != uhd.types.RXMetadataErrorCode.none or got <= 0:
                continue
            chunk = buf[0, :got]
            if discard > 0:
                drop = min(discard, len(chunk))
                discard -= drop
                chunk = chunk[drop:]
                if len(chunk) == 0:
                    continue
            ring = np.concatenate([ring, chunk])
            if len(ring) >= window_samps:
                try:
                    decode_q.put_nowait(ring.copy())
                except queue.Full:
                    pass
                ring = ring[-overlap_samps:]
    except KeyboardInterrupt:
        print("\n[UNOQ-RX] Stopping...")
    finally:
        stop_evt.set()
        try:
            rx_stream.issue_stream_cmd(uhd.types.StreamCMD(uhd.types.StreamMode.stop_cont))
        except Exception:
            pass
        t_dec.join(timeout=1.5)
        print("[UNOQ-RX] Stopped cleanly.")


if __name__ == "__main__":
    main()
