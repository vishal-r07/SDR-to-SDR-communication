# Known Limitations

1. **Genuine LTE-V2X PC5 Mode 4 (`LTE_V2X_PC5_MODE4`)**: Unavailable on Windows 11 and not installed/verified on the 2 GB RAM UNO Q nodes (HHI Sidelink targets Linux + TUN + B210/X300/N310 at higher sample rates). `VEILX_SECURE_RAW_SDR` is the active physical SDR demonstrator.
2. **CAM/DENM Encoding**: Uses `VEILX_LAB_CAM_DENM_V1` (custom bit-packed lab schema), not full ASN.1-compiled ETSI EN 302 637-2/3 modules.
3. **Key Protection**: `LabPKI` uses software-protected PEM keys (`0o600`), not a hardware HSM/secure element.
4. **Live Two-USRP RF Run**: Automated tests verify all software, cryptographic, CAN, and simulated-IQ paths; physical two-USRP conducted/OTA metrics must be recorded when both USRPs are attached.
