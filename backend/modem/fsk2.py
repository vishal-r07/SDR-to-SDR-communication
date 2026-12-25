"""2-FSK digital modem (unshaped rectangular frequency shift keying)."""

from __future__ import annotations

import numpy as np
from backend.modem.base import ModemConfig
from backend.modem.gfsk import GFSKModem
from backend.modem.base import bytes_to_bits


class FSK2Modem(GFSKModem):
    """2-FSK modem using rectangular frequency pulses and quadrature FM demodulation."""

    name = "2-FSK"

    def modulate(self, frame_bytes: bytes) -> np.ndarray:
        sps = self.config.samples_per_symbol
        bits = bytes_to_bits(frame_bytes)
        nrz = bits.astype(np.float64) * 2.0 - 1.0
        pad = np.zeros(8 * sps, dtype=np.float64)
        freq_pulse = np.concatenate([pad, np.repeat(nrz, sps), pad])
        dphi = (np.pi * self.config.modulation_index / float(sps)) * freq_pulse
        phase = np.cumsum(dphi)
        return (self.config.amplitude * np.exp(1j * phase)).astype(np.complex64)
