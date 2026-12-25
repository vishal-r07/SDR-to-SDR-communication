#!/usr/bin/env python3
"""UNO Q #1 (2GB RAM) MASTER VEHICLE ECU + USRP-2900 C-V2X RADIO.

Architecture:
  - UNO Q #1 is the Master ECU: boots in DEFAULT NORMAL_DRIVING mode automatically.
  - Broadcasts Master Control CAN Frame 0x050 every 100 ms to Nano 1 (Motors) & Nano 2 (Lights).
  - Reads live Slave CAN frames: 0x101..0x103 (Nano 1) and 0x201 (Nano 2).
  - Continuously broadcasts 3GPP Rel-14 LTE-V2X PC5 Mode 4 frames over USRP-2900.
  - Optional live terminal keys (+ Enter) to switch modes anytime:
      n=Normal (default), b=Emergency Brake, e=Emergency Siren, l=Left, r=Right,
      s=Stop, h=Toggle Headlight, d=Toggle Load, g=Toggle NavIC Fix
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
import select
import socket
import struct
import sys
import threading
import time
from typing import Any, Dict, Optional

import numpy as np
import uhd

from pc5_lite import SAMPLE_RATE, encode_pc5_rel14_cam, modulate_packet


class MasterVehicleECU:
    """Master ECU state + CAN 0x050 command builder + Slave telemetry aggregator."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.mode: int = 1          # 1=NORMAL_DRIVING (default)
        self.load_flag: bool = False
        self.navic_fix: bool = True
        self.headlight: bool = True
        self.siren: bool = False

        self.can_rx_count = 0
        self.can_tx_count = 0
        self.data: Dict[str, Any] = {
            "type": "CAM",
            "id": 1001,
            "state": "NORMAL_DRIVING",
            "lat": 12.971600,
            "lon": 77.594600,
            "alt": 920.0,
            "spd": 65.0,
            "hdg": 90.0,
            "acc": 0.2,
            "brk": 0,
            "ebrk": 0,
            "dim": "4.5x1.8m",
            "cat": "PASSENGER",
            "navic": "FIX(9)",
            "load": 0,
            "hl": 1,
            "warn": 0,
            "siren": 0,
        }

    def apply_key(self, ch: str) -> Optional[str]:
        c = ch.strip().lower()
        if not c:
            return None
        with self.lock:
            if c == "n":
                self.mode, self.siren = 1, False
            elif c == "b":
                self.mode, self.siren = 2, False
            elif c == "l":
                self.mode, self.siren = 3, False
            elif c == "r":
                self.mode, self.siren = 4, False
            elif c == "e":
                self.mode, self.siren = 5, True
            elif c == "s":
                self.mode, self.siren = 0, False
            elif c == "h":
                self.headlight = not self.headlight
            elif c == "d":
                self.load_flag = not self.load_flag
            elif c == "g":
                self.navic_fix = not self.navic_fix
            else:
                return None
            return f"mode={self.mode} hl={int(self.headlight)} siren={int(self.siren)} load={int(self.load_flag)} navic={int(self.navic_fix)}"

    def build_master_0x050(self) -> bytes:
        with self.lock:
            f1 = (1 if self.load_flag else 0) | (2 if self.navic_fix else 0)
            f2 = (1 if self.headlight else 0) | (2 if self.siren else 0)
            return bytes([self.mode & 0xFF, f1, f2, 0])

    def update_from_can(self, can_id: int, raw: bytes) -> None:
        with self.lock:
            self.can_rx_count += 1
            if can_id == 0x101 and len(raw) >= 8:
                spd_cms, hdg_cdeg, acc_cms2, flags, cat = struct.unpack(">HHhBB", raw[:8])
                self.data["spd"] = round((spd_cms / 100.0) * 3.6, 1)
                self.data["hdg"] = round(hdg_cdeg / 100.0, 1)
                self.data["acc"] = round(acc_cms2 / 100.0, 2)
                self.data["brk"] = 1 if (flags & 0x01) else 0
                self.data["ebrk"] = 1 if (flags & 0x02) else 0
                self.data["load"] = 1 if (flags & 0x04) else 0
                if (flags & 0x08) == 0:
                    self.data["navic"] = "NO_FIX"
                self.data["cat"] = "EMERGENCY" if cat == 5 else "PASSENGER"
                if self.data["ebrk"]:
                    self.data["type"], self.data["state"] = "DENM", "EMERGENCY_BRAKE"
                elif cat == 5:
                    self.data["type"], self.data["state"] = "DENM", "EMERGENCY_SIREN"
                elif self.data["spd"] < 0.5:
                    self.data["type"], self.data["state"] = "CAM", "STOPPED"
                else:
                    self.data["type"], self.data["state"] = "CAM", "NORMAL_DRIVING"
            elif can_id == 0x102 and len(raw) >= 8:
                lat_1e6, lon_1e6 = struct.unpack(">ii", raw[:8])
                self.data["lat"] = round(lat_1e6 / 1e6, 6)
                self.data["lon"] = round(lon_1e6 / 1e6, 6)
            elif can_id == 0x103 and len(raw) >= 6:
                alt_dm, len_dm, wid_dm, sats, _m = struct.unpack(">hBBBB", raw[:6])
                self.data["alt"] = round(alt_dm / 10.0, 1)
                self.data["dim"] = f"{len_dm / 10.0:.1f}x{wid_dm / 10.0:.1f}m"
                self.data["navic"] = f"FIX({sats})" if sats > 0 else "NO_FIX"
            elif can_id == 0x201 and len(raw) >= 3:
                self.data["hl"] = int(raw[0])
                self.data["warn"] = int(raw[1])
                self.data["siren"] = int(raw[2])

    def snapshot_json(self) -> tuple[bytes, int]:
        with self.lock:
            is_urgent = bool(self.data["ebrk"] or self.data["siren"] or self.data["cat"] == "EMERGENCY")
            pppp = 1 if is_urgent else 5
            return json.dumps(self.data, separators=(",", ":")).encode("utf-8"), pppp


def _socketcan_worker(iface: str, ecu: MasterVehicleECU, stop_evt: threading.Event) -> None:
    sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
    sock.bind((iface,))
    sock.settimeout(0.05)
    fmt = "<IB3x8s"
    last_tx = 0.0
    try:
        while not stop_evt.is_set():
            now = time.monotonic()
            if now - last_tx >= 0.10:
                last_tx = now
                cmd = ecu.build_master_0x050()
                sock.send(struct.pack(fmt, 0x050, len(cmd), cmd.ljust(8, b"\x00")))
                with ecu.lock:
                    ecu.can_tx_count += 1
            try:
                pkt = sock.recv(16)
                can_id, can_dlc, data = struct.unpack(fmt, pkt)
                ecu.update_from_can(can_id & 0x7FF, data[:can_dlc])
            except socket.timeout:
                pass
    finally:
        sock.close()


def _serial_worker(port: str, baud: int, ecu: MasterVehicleECU, stop_evt: threading.Event) -> None:
    import termios

    fd = os.open(port, os.O_RDWR | os.O_NOCTTY)
    attrs = termios.tcgetattr(fd)
    baud_const = getattr(termios, f"B{baud}", termios.B115200)
    attrs[4] = baud_const
    attrs[5] = baud_const
    attrs[3] &= ~(termios.ICANON | termios.ECHO | termios.ECHOE | termios.ISIG)
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = 1
    termios.tcsetattr(fd, termios.TCSANOW, attrs)

    buf = b""
    last_tx = 0.0
    try:
        while not stop_evt.is_set():
            now = time.monotonic()
            if now - last_tx >= 0.10:
                last_tx = now
                cmd = ecu.build_master_0x050()
                os.write(fd, f"TX 050 {cmd.hex()}\n".encode("ascii"))
                with ecu.lock:
                    ecu.can_tx_count += 1

            r, _, _ = select.select([fd], [], [], 0.05)
            if r:
                chunk = os.read(fd, 256)
                if chunk:
                    buf += chunk
                    while b"\n" in buf:
                        line_b, buf = buf.split(b"\n", 1)
                        line = line_b.decode("ascii", errors="ignore").strip()
                        if line.startswith("CAN "):
                            parts = line.split()
                            if len(parts) == 3:
                                try:
                                    ecu.update_from_can(int(parts[1], 16), bytes.fromhex(parts[2]))
                                except ValueError:
                                    pass
    finally:
        os.close(fd)


def main() -> None:
    parser = argparse.ArgumentParser(description="UNO Q #1 Master ECU + USRP-2900 C-V2X TX")
    parser.add_argument("--source", choices=["socketcan", "serial"], default="serial")
    parser.add_argument("--iface", default="can0", help="SocketCAN interface if --source socketcan")
    parser.add_argument("--port", default="/dev/ttyACM0", help="Serial bridge port if --source serial")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--serial", default="auto", help="USRP serial or 'auto'")
    parser.add_argument("--freq", type=float, default=5890e6, help="Center freq Hz (default 5890e6)")
    parser.add_argument("--tx-gain", type=float, default=55.0, help="TX gain dB (default 55)")
    parser.add_argument("--rate-hz", type=float, default=2.0, help="Radio broadcast rate Hz (default 2)")
    parser.add_argument("--repeats", type=int, default=2, help="PHY burst repeats (default 2)")
    args = parser.parse_args()

    ecu = MasterVehicleECU()
    stop_evt = threading.Event()
    if args.source == "socketcan":
        t_can = threading.Thread(target=_socketcan_worker, args=(args.iface, ecu, stop_evt), daemon=True)
    else:
        t_can = threading.Thread(target=_serial_worker, args=(args.port, args.baud, ecu, stop_evt), daemon=True)
    t_can.start()

    addr = "type=b200" if args.serial.lower() == "auto" else f"type=b200,serial={args.serial}"
    print(f"[UNOQ-MASTER-ECU] Opening USRP ({addr})...")
    usrp = uhd.usrp.MultiUSRP(addr)
    usrp.set_tx_rate(SAMPLE_RATE, 0)
    usrp.set_tx_antenna("TX/RX", 0)
    usrp.set_tx_freq(uhd.libpyuhd.types.tune_request(args.freq), 0)
    usrp.set_tx_gain(args.tx_gain, 0)

    st_args = uhd.usrp.StreamArgs("fc32", "sc16")
    st_args.channels = [0]
    tx_stream = usrp.get_tx_stream(st_args)

    pad = np.zeros(1024, dtype=np.complex64)
    md = uhd.types.TXMetadata()
    md.start_of_burst = True
    md.end_of_burst = True

    period_s = 1.0 / max(0.2, args.rate_hz)
    seq = 1
    print(f"[UNOQ-MASTER-ECU] ONLINE @ {args.freq / 1e6:.2f} MHz | DEFAULT=NORMAL_DRIVING | CAN={args.source}")
    print("[UNOQ-MASTER-ECU] Optional keys (+Enter): n=Normal b=Brake e=Emergency l=Left r=Right s=Stop h=Headlight d=Load g=NavIC\n")

    try:
        while True:
            t0 = time.monotonic()
            # Non-blocking optional keyboard check for live mode switching
            r_in, _, _ = select.select([sys.stdin], [], [], 0.0)
            if r_in:
                line = sys.stdin.readline()
                if line:
                    res = ecu.apply_key(line[0])
                    if res:
                        print(f"[UNOQ-MASTER-ECU] Command -> {res}")

            now_t = time.time()
            dfn = int((now_t * 100) % 1024)
            sf = int((now_t * 1000) % 10)
            payload, pppp = ecu.snapshot_json()

            pc5_frame = encode_pc5_rel14_cam(dfn=dfn, subframe=sf, src_l2_id=1001, payload=payload, priority=pppp, mcs=7)
            iq = np.concatenate([pad, modulate_packet(seq, pc5_frame, amp=0.55), pad])[None, :]

            for _ in range(max(1, args.repeats)):
                tx_stream.send(iq, md, timeout=1.0)
                if args.repeats > 1:
                    time.sleep(0.05)

            ts = datetime.now().strftime("%H:%M:%S")
            print(
                f"[{ts}] TX #{seq:<5d} DFN={dfn:4d} SF={sf} PPPP={pppp} "
                f"CAN_TX={ecu.can_tx_count} CAN_RX={ecu.can_rx_count} | {payload.decode('utf-8')}"
            )
            seq = (seq % 65535) + 1

            elapsed = time.monotonic() - t0
            if elapsed < period_s:
                time.sleep(period_s - elapsed)
    except KeyboardInterrupt:
        print("\n[UNOQ-MASTER-ECU] Stopping...")
    finally:
        stop_evt.set()
        t_can.join(timeout=1.0)


if __name__ == "__main__":
    main()
