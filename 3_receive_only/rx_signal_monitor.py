import argparse
import time
import numpy as np
import uhd

from phy_modem import SAMPLE_RATE, detect_and_decode
from usrp_helpers import open_usrp


def analyze_chunk(seg: np.ndarray, sample_rate: float):
    s = seg - np.complex64(np.median(seg.real) + 1j * np.median(seg.imag))
    n = min(len(s), 65536)
    s_fft = s[:n]
    win = np.hanning(n).astype(np.float32)
    spec = np.fft.fftshift(np.fft.fft(s_fft * win))
    pwr_db = 20.0 * np.log10(np.abs(spec) / np.sum(win) + 1e-12)
    freqs = np.fft.fftshift(np.fft.fftfreq(n, d=1.0 / sample_rate))

    # Exclude tiny +/- 1.5 kHz DC zone when checking RF peak
    mask = np.abs(freqs) > 1500.0
    idx = int(np.argmax(pwr_db[mask]))
    peak_db = float(pwr_db[mask][idx])
    peak_hz = float(freqs[mask][idx])
    floor_db = float(np.median(pwr_db))
    return peak_db, floor_db, peak_db - floor_db, peak_hz


def main():
    parser = argparse.ArgumentParser(description="Live USRP-2900 RX Signal & Packet Monitor")
    parser.add_argument("--serial", default="auto", help="USRP serial or 'auto' (default: auto)")
    parser.add_argument("--freq", type=float, default=866.0e6, help="Center freq Hz (e.g. 866e6 or 5890e6)")
    parser.add_argument("--gain", type=float, default=40.0, help="RX gain in dB (default: 40)")
    parser.add_argument("--ant", default="TX/RX", help="RX antenna port: TX/RX or RX2 (default: TX/RX)")
    parser.add_argument("--rate", type=float, default=SAMPLE_RATE, help="Sample rate in Hz (default: 500e3)")
    parser.add_argument("--seconds", type=float, default=0.0, help="Capture duration in seconds (0 = continuous)")
    parser.add_argument("--save", default="", help="Optional raw complex64 IQ output file (.fc32)")
    args = parser.parse_args()

    usrp = open_usrp(args.serial)
    rx_info = usrp.get_usrp_rx_info(0)
    serial = rx_info.get("mboard_serial", args.serial)

    usrp.set_rx_rate(args.rate, 0)
    usrp.set_rx_antenna(args.ant, 0)
    usrp.set_rx_freq(uhd.libpyuhd.types.tune_request(args.freq), 0)
    usrp.set_rx_gain(args.gain, 0)

    st_args = uhd.usrp.StreamArgs("fc32", "sc16")
    st_args.channels = [0]
    rx_streamer = usrp.get_rx_stream(st_args)

    print(
        f"RX ONLINE: serial={serial} | ant={args.ant} | freq={args.freq/1e6:.3f} MHz | "
        f"rate={args.rate/1e3:.0f} ksps | gain={args.gain} dB"
    )
    if args.save:
        print(f"Saving raw complex64 IQ to: {args.save}")

    iq_file = open(args.save, "wb") if args.save else None
    chunk_samps = 16384
    window_samps = int(0.35 * args.rate)
    overlap_samps = 40960
    buf = np.empty((1, chunk_samps), dtype=np.complex64)
    ring = np.zeros(0, dtype=np.complex64)
    md = uhd.types.RXMetadata()

    cmd = uhd.types.StreamCMD(uhd.types.StreamMode.start_cont)
    cmd.stream_now = True
    rx_streamer.issue_stream_cmd(cmd)

    total_samps = 0
    overruns = 0
    discard_left = 32768
    t_start = time.time()
    last_report = 0.0
    seen_seqs = set()

    try:
        while True:
            if args.seconds > 0 and (time.time() - t_start) >= args.seconds:
                break
            got = rx_streamer.recv(buf, md, timeout=0.5)
            if md.error_code == uhd.types.RXMetadataErrorCode.overflow:
                overruns += 1
                continue
            if md.error_code == uhd.types.RXMetadataErrorCode.timeout:
                continue
            if md.error_code != uhd.types.RXMetadataErrorCode.none or got <= 0:
                continue

            chunk = buf[0, :got]
            if discard_left > 0:
                drop = min(discard_left, len(chunk))
                discard_left -= drop
                chunk = chunk[drop:]
                if len(chunk) == 0:
                    continue

            total_samps += len(chunk)
            if iq_file is not None:
                iq_file.write(chunk.tobytes())

            ring = np.concatenate([ring, chunk])
            if len(ring) >= window_samps:
                now = time.time()
                if now - last_report >= 0.8:
                    pk_db, fl_db, snr_db, pk_hz = analyze_chunk(ring, args.rate)
                    print(
                        f"[RX {now - t_start:5.1f}s] samps={total_samps:9d} overruns={overruns} | "
                        f"floor={fl_db:6.1f} dBFS | peak={pk_db:6.1f} dBFS (@{pk_hz:+8.1f} Hz, {snr_db:4.1f} dB over floor)"
                    )
                    last_report = now

                if abs(args.rate - SAMPLE_RATE) < 1.0:
                    for p in detect_and_decode(ring):
                        key = (p["seq"], p["payload"])
                        if key not in seen_seqs:
                            seen_seqs.add(key)
                            msg = p["payload"].decode("utf-8", errors="replace")
                            print(
                                f"  >> DECODED [seq={p['seq']}] SNR={p['snr_db']:.1f} dB | "
                                f"CFO={p['cfo_hz']:+.1f} Hz | msg='{msg}'"
                            )
                ring = ring[-overlap_samps:]
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        try:
            rx_streamer.issue_stream_cmd(uhd.types.StreamCMD(uhd.types.StreamMode.stop_cont))
        except Exception:
            pass
        if iq_file is not None:
            iq_file.close()

    print(f"DONE: captured {total_samps} samples, overruns={overruns}, decoded_packets={len(seen_seqs)}")


if __name__ == "__main__":
    main()
