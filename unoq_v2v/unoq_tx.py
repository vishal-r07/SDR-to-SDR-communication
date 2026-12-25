#!/usr/bin/env python3
"""UNO Q (2GB RAM) Terminal-Only C-V2X Transmitter (SDR 1).

Transmits fixed Normal Driving CAM messages formatted as 3GPP Rel-14 LTE-V2X PC5 frames
over NI USRP-2900 (TX1 RX1 / TX/RX port). Zero web UI, minimal RAM (~45 MB).
"""

from __future__ import annotations

import argparse
import time
from datetime import datetime

import numpy as np
import uhd

from pc5_lite import (
    SAMPLE_RATE,
    encode_pc5_rel14_cam,
    make_normal_driving_cam,
    modulate_packet,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="UNO Q 2GB-RAM C-V2X Normal Driving TX (SDR 1)")
    parser.add_argument("--serial", default="auto", help="USRP serial or 'auto'")
    parser.add_argument("--freq", type=float, default=5890e6, help="Center freq Hz (default 5890e6 C-V2X, or 866e6)")
    parser.add_argument("--tx-gain", type=float, default=30.0, help="TX gain dB (default 30)")
    parser.add_argument("--rate-hz", type=float, default=2.0, help="CAM broadcast rate Hz (default 2.0)")
    parser.add_argument("--repeats", type=int, default=2, help="PHY burst repeats per CAM (default 2)")
    parser.add_argument("--speed", type=float, default=65.0, help="Fixed vehicle speed km/h (default 65.0)")
    parser.add_argument("--station-id", type=int, default=1001, help="Station / Src L2 ID (default 1001)")
    args = parser.parse_args()

    addr = "type=b200" if args.serial.lower() == "auto" else f"type=b200,serial={args.serial}"
    print(f"[UNOQ-TX] Opening USRP ({addr})...")
    usrp = uhd.usrp.MultiUSRP(addr)
    usrp.set_tx_rate(SAMPLE_RATE, 0)
    usrp.set_tx_antenna("TX/RX", 0)
    usrp.set_tx_freq(uhd.libpyuhd.types.tune_request(args.freq), 0)
    usrp.set_tx_gain(args.tx_gain, 0)

    st_args = uhd.usrp.StreamArgs("fc32", "sc16")
    st_args.channels = [0]
    tx_stream = usrp.get_tx_stream(st_args)

    cam_payload = make_normal_driving_cam(station_id=args.station_id, speed_kmh=args.speed, heading_deg=0.0)
    pad = np.zeros(1024, dtype=np.complex64)
    md = uhd.types.TXMetadata()
    md.start_of_burst = True
    md.end_of_burst = True

    period_s = 1.0 / max(0.2, args.rate_hz)
    seq = 1

    print(
        f"[UNOQ-TX] ONLINE @ {args.freq / 1e6:.2f} MHz | TX Gain={args.tx_gain} dB | "
        f"Rate={args.rate_hz} Hz | 3GPP Rel-14 PC5 Mode 4"
    )
    print(f"[UNOQ-TX] Fixed Payload: {cam_payload.decode('utf-8')}")
    print("[UNOQ-TX] Broadcasting... (Ctrl+C to stop)\n")

    try:
        while True:
            t0 = time.monotonic()
            now_t = time.time()
            dfn = int((now_t * 100) % 1024)
            sf = int((now_t * 1000) % 10)

            pc5_frame = encode_pc5_rel14_cam(
                dfn=dfn,
                subframe=sf,
                src_l2_id=args.station_id,
                payload=cam_payload,
                priority=5,
                mcs=7,
            )
            iq = np.concatenate([pad, modulate_packet(seq, pc5_frame, amp=0.55), pad])
            iq_2d = iq[None, :]

            for _ in range(max(1, args.repeats)):
                tx_stream.send(iq_2d, md, timeout=1.0)
                if args.repeats > 1:
                    time.sleep(0.05)

            ts = datetime.now().strftime("%H:%M:%S")
            print(
                f"[{ts}] TX #{seq:<5d} | DFN={dfn:4d} SF={sf} PPPP=5 MCS=7 "
                f"Src=0x{args.station_id:06X}->0xFFFFFF | NORMAL_DRIVING {args.speed:.1f} km/h"
            )
            seq = (seq % 65535) + 1

            elapsed = time.monotonic() - t0
            if elapsed < period_s:
                time.sleep(period_s - elapsed)
    except KeyboardInterrupt:
        print("\n[UNOQ-TX] Stopped cleanly.")


if __name__ == "__main__":
    main()
