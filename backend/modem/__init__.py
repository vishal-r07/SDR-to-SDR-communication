"""Modem registry and factory."""

from __future__ import annotations

from typing import List
from backend.modem.base import BaseModem, ModemConfig
from backend.modem.bpsk import BPSKModem
from backend.modem.fsk2 import FSK2Modem
from backend.modem.gfsk import GFSKModem
from backend.modem.qpsk import QPSKModem
from backend.modem.usrp_dbpsk import USRPDBPSKModem

SUPPORTED_MODULATIONS: List[str] = ["GFSK", "2-FSK", "BPSK", "QPSK", "USRP-DBPSK"]


def create_modem(config: ModemConfig) -> BaseModem:
    mod = config.modulation.upper()
    if mod == "GFSK":
        return GFSKModem(config)
    if mod in ("2-FSK", "2FSK", "FSK2"):
        return FSK2Modem(config)
    if mod == "BPSK":
        return BPSKModem(config)
    if mod == "QPSK":
        return QPSKModem(config)
    if mod in ("USRP-DBPSK", "DBPSK-PILOT"):
        return USRPDBPSKModem(config)
    raise ValueError(f"Unsupported modulation '{config.modulation}'. Supported: {SUPPORTED_MODULATIONS}")
