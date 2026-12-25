#!/usr/bin/env python3
"""Windows/Linux Laptop Terminal Receiver for UNO Q C-V2X Transmitter.

Uses backend.drivers.uhd_driver.UHDDevice (works with uhd.dll C-API on Windows
as well as python-uhd on Linux), decodes 3GPP Rel-14 LTE-V2X PC5 frames from
unoq_tx.py, verifies CRC-24A, and prints them in the terminal.
"""

from __future__ import annotations

import argparse
import collections
from datetime import datetime
import json
import os
import queue
import sys
import threading

import numpy as np

# Ensure repo root is on sys.path so backend.* imports work from anywhere
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from backend.drivers.uhd_driver import UHDDevice
from backend.hardware.base import RadioConfig, StreamDirection
from pc5_lite import SAMPLE_RATE, decode_pc5_rel14_cam, detect_and_decode


def main() -> None:
    parser = argparse.ArgumentParser(description="Laptop Terminal C-V2X Receiver (uhd.dll / python-uhd)")
    parser.add_argument("--serial", default="auto", help="USRP serial or 'auto'")
    parser.add_argument("--freq", type=float, default=5890e6, help="Center freq Hz (must match unoq_tx.py, default 5890e6)")
    parser.add_argument("--rx-gain", type=float, default=30.0, help="RX gain dB (default 30)")
    args = parser.parse_args()

    devices = UHDDevice.discover()
    if not devices:
        print("[LAPTOP-RX] ERROR: No USRP devices found. Check USB 3.0 cable and uhd_find_devices.exe.")
        sys.exit(1)

    target = devices[0]
    if args.serial.lower() != "auto":
        matches = [d for d in devices if d.serial == args.serial]
        if not matches:
            print(f"[LAPTOP-RX] ERROR: Serial '{args.serial}' not found. Available: {[d.serial for d in devices]}")
            sys.exit(1)
        target = matches[0]

    print(f"[LAPTOP-RX] Opening {target.model} (serial={target.serial}, driver={target.driver_status})...")
    dev = UHDDevice(target)
    dev.open()
    dev.configure(
        StreamDirection.RX,
        RadioConfig(
            center_freq_hz=args.freq,
            sample_rate_hz=SAMPLE_RATE,
            bandwidth_hz=SAMPLE_RATE,
            gain_db=args.rx_gain,
            antenna="TX/RX",
        ),
    )

    stop_evt = threading.Event()
    decode_q: queue.Queue = queue.Queue(maxsize=6)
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
                        f"[{ts}] RX #{p['seq']:<5d} | RAW | "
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
    window_samps = int(0.30 * SAMPLE_RATE)
    overlap_samps = 32768
    ring = np.zeros(0, dtype=np.complex64)
    discard = 32768

    dev.start_rx()
    print(f"[LAPTOP-RX] ONLINE @ {args.freq / 1e6:.2f} MHz | RX Gain={args.rx_gain} dB | Antenna=TX/RX")
    print("[LAPTOP-RX] Listening for UNO Q 3GPP Rel-14 PC5 frames... (Ctrl+C to stop)\n")

    import time
    total_samps = 0
    last_mon = time.monotonic()
    peak_seen = 0.0

    try:
        while not stop_evt.is_set():
            chunk, _overflow = dev.recv_samples(chunk_samps, timeout_s=0.5)
            if len(chunk) == 0:
                if time.monotonic() - last_mon >= 3.0:
                    print("[LAPTOP-RX] (waiting for IQ samples from USRP...)")
                    last_mon = time.monotonic()
                continue
            total_samps += len(chunk)
            p_now = float(np.max(np.abs(chunk)))
            if p_now > peak_seen:
                peak_seen = p_now
            if time.monotonic() - last_mon >= 3.0:
                rms = float(np.sqrt(np.mean(np.abs(chunk) ** 2)))
                print(f"[MON] rx_samps={total_samps} rms={rms:.5f} peak={peak_seen:.4f} (listening @ {args.freq/1e6:.2f} MHz)")
                peak_seen = 0.0
                last_mon = time.monotonic()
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
        print("\n[LAPTOP-RX] Stopping...")
    finally:
        stop_evt.set()
        t_dec.join(timeout=1.5)
        dev.close()
        print("[LAPTOP-RX] Stopped cleanly.")


if __name__ == "__main__":
    main()
