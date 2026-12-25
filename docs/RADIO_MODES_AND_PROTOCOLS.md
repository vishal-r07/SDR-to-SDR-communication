# Radio Modes and Protocols

| Mode | Meaning | UI Wording |
|---|---|---|
| `SIMULATION_ONLY` | No physical RF transmission | Simulated |
| `RAW_SDR_DIAGNOSTIC` | Existing custom 500 kSps DBPSK SDR diagnostic link | Raw SDR link |
| `VEILX_SECURE_RAW_SDR` | Custom 500 kSps DBPSK PHY carrying ECDSA-signed / AES-GCM VEIL-X frames (`VEILXRawFrame`) | Secure VEIL-X raw SDR link — custom PHY |
| `LTE_V2X_PC5_MODE4` | Genuine 3GPP Rel-14 LTE-V2X PC5 Mode 4 stack (HHI Sidelink / srsLTE) | LTE-V2X PC5 Mode 4 |
| `V2N_CLOUD` | Optional TLS 1.3 cloud diagnostics | V2N cloud |

## LTE-V2X Release 14 Feasibility Findings
- Candidate evaluated: **HHI Sidelink** (`https://github.com/Paul-Geppert/sidelink`, srsLTE-derived).
- Hardware & Host Constraints: Targets B210/X300/N310 on Linux with `/dev/net/tun` at 15.36–23.04 MSps. On Windows 11 (`uhd.dll`) and 2 GB RAM ARM64 UNO Q nodes, genuine LTE-V2X Mode 4 is **unavailable** and remains strictly gated (`LtePc5Transport` / `probe_hhi_sidelink_stack`). Custom DBPSK waveforms are never labelled as LTE-V2X PC5.
