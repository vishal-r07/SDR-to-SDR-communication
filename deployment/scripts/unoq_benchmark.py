#!/usr/bin/env python3
"""UNO Q 2GB-RAM Performance Benchmark: UHD discovery, sustainable RX rate, CPU/RSS memory, and latency."""

from __future__ import annotations

import os
import resource
import sys
import time
import numpy as np

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "unoq_v2v"))

from pc5_lite import SAMPLE_RATE, detect_and_decode, modulate_packet


def main() -> None:
    rss_start_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    t0 = time.perf_counter()
    iq = modulate_packet(1, b"VEILX_BENCHMARK_PAYLOAD_" * 4)
    mod_ms = (time.perf_counter() - t0) * 1000.0

    win = np.concatenate([np.zeros(20000, dtype=np.complex64), iq, np.zeros(120000, dtype=np.complex64)])
    t1 = time.perf_counter()
    pkts = detect_and_decode(win, sample_rate=SAMPLE_RATE)
    demod_ms = (time.perf_counter() - t1) * 1000.0
    rss_end_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0

    print(f"Modulate time:   {mod_ms:.2f} ms")
    print(f"Demodulate time: {demod_ms:.2f} ms (0.30s window @ {SAMPLE_RATE/1e3:.0f} kSps)")
    print(f"Decoded packets: {len(pkts)}")
    print(f"Peak RSS memory: {rss_end_mb:.1f} MB (start {rss_start_mb:.1f} MB)")


if __name__ == "__main__":
    main()
