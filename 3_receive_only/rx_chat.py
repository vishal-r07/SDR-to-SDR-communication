import argparse
import numpy as np
import uhd

from phy_modem import SAMPLE_RATE, detect_and_decode
from usrp_helpers import open_usrp


def main():
    parser = argparse.ArgumentParser(description="Continuous wireless RX messenger on NI USRP-2900")
    parser.add_argument("--serial", default="auto", help="RX USRP serial or 'auto' (default: auto)")
    parser.add_argument("--freq", type=float, default=866.0e6, help="Center frequency in Hz (default: 866e6)")
    parser.add_argument("--gain", type=float, default=30.0, help="RX gain in dB (default: 30)")
    parser.add_argument("--ant", default="TX/RX", help="RX antenna port: TX/RX or RX2 (default: TX/RX)")
    args = parser.parse_args()

    print(f"Initializing RX USRP serial={args.serial} ({args.ant}) @ {args.freq/1e6:.2f} MHz, gain={args.gain} dB...")
    rx_usrp = open_usrp(args.serial)
    rx_usrp.set_rx_rate(SAMPLE_RATE, 0)
    rx_usrp.set_rx_antenna(args.ant, 0)
    rx_usrp.set_rx_freq(uhd.libpyuhd.types.tune_request(args.freq), 0)
    rx_usrp.set_rx_gain(args.gain, 0)

    st_args = uhd.usrp.StreamArgs("fc32", "sc16")
    st_args.channels = [0]
    rx_streamer = rx_usrp.get_rx_stream(st_args)

    chunk_samps = 16384
    window_samps = int(0.40 * SAMPLE_RATE)  # 200k samples = 0.4s windows with overlap
    overlap_samps = 32768
    buf = np.empty((1, chunk_samps), dtype=np.complex64)
    ring = np.zeros(0, dtype=np.complex64)
    seen_seqs = set()

    cmd = uhd.types.StreamCMD(uhd.types.StreamMode.start_cont)
    cmd.stream_now = True
    rx_streamer.issue_stream_cmd(cmd)

    md = uhd.types.RXMetadata()
    print("Listening for packets (Ctrl+C to stop)...")
    try:
        while True:
            got = rx_streamer.recv(buf, md, timeout=1.0)
            if md.error_code == uhd.types.RXMetadataErrorCode.overflow:
                continue
            if md.error_code != uhd.types.RXMetadataErrorCode.none:
                print(f"[RX warn] {md.strerror()}")
                continue
            if got <= 0:
                continue

            ring = np.concatenate([ring, buf[0, :got]])
            if len(ring) >= window_samps:
                pkts = detect_and_decode(ring)
                for p in pkts:
                    key = (p["seq"], p["payload"])
                    if key not in seen_seqs:
                        seen_seqs.add(key)
                        msg = p["payload"].decode("utf-8", errors="replace")
                        print(
                            f"[RX seq={p['seq']:03d}] SNR={p['snr_db']:5.1f} dB | "
                            f"CFO={p['cfo_hz']:+7.1f} Hz | msg: {msg}"
                        )
                ring = ring[-overlap_samps:]
    except KeyboardInterrupt:
        print("\nStopping RX...")
    finally:
        stop_cmd = uhd.types.StreamCMD(uhd.types.StreamMode.stop_cont)
        rx_streamer.issue_stream_cmd(stop_cmd)


if __name__ == "__main__":
    main()
