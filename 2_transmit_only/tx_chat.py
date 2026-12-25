import argparse
import sys
import time
import numpy as np
import uhd

from phy_modem import SAMPLE_RATE, modulate_packet
from usrp_helpers import open_usrp


def main():
    parser = argparse.ArgumentParser(description="Interactive wireless TX messenger on NI USRP-2900")
    parser.add_argument("--serial", default="auto", help="TX USRP serial or 'auto' (default: auto)")
    parser.add_argument("--freq", type=float, default=866.0e6, help="Center frequency in Hz (default: 866e6)")
    parser.add_argument("--gain", type=float, default=30.0, help="TX gain in dB (default: 30)")
    parser.add_argument("--repeats", type=int, default=2, help="Transmit repeats per message (default: 2)")
    args = parser.parse_args()

    print(f"Initializing TX USRP serial={args.serial} @ {args.freq/1e6:.2f} MHz, gain={args.gain} dB...")
    tx_usrp = open_usrp(args.serial)
    tx_usrp.set_tx_rate(SAMPLE_RATE, 0)
    tx_usrp.set_tx_antenna("TX/RX", 0)
    tx_usrp.set_tx_freq(uhd.libpyuhd.types.tune_request(args.freq), 0)
    tx_usrp.set_tx_gain(args.gain, 0)

    st_args = uhd.usrp.StreamArgs("fc32", "sc16")
    st_args.channels = [0]
    tx_streamer = tx_usrp.get_tx_stream(st_args)

    pad_head = np.zeros(1024, dtype=np.complex64)
    pad_tail = np.zeros(1024, dtype=np.complex64)

    print("Ready! Type a message and press Enter (Ctrl+C or 'quit' to exit):")
    seq = 1
    try:
        while True:
            line = input(f"[TX #{seq}] > ")
            if line.strip().lower() in ("quit", "exit"):
                break
            payload = line.encode("utf-8")
            if len(payload) > 1024:
                print("Message too long (max 1024 bytes).")
                continue
            pkt = np.concatenate([pad_head, modulate_packet(seq, payload, amp=0.55), pad_tail])
            for _ in range(args.repeats):
                md = uhd.types.TXMetadata()
                md.start_of_burst = True
                md.end_of_burst = True
                tx_streamer.send(pkt[None, :], md, timeout=1.0)
                time.sleep(0.08)
            print(f"  Sent seq={seq} ({len(payload)} bytes, {args.repeats}x)")
            seq += 1
    except (KeyboardInterrupt, EOFError):
        print("\nTX stopped.")


if __name__ == "__main__":
    main()
