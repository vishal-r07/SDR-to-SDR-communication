UNO Q (2GB RAM) TERMINAL-ONLY C-V2X V2V SETUP (NO DASHBOARD)
==============================================================

1. INSTALL MINIMAL PACKAGES ON BOTH UNO Q BOARDS (Ubuntu/Debian):
   sudo apt-get update
   sudo apt-get install -y python3-uhd python3-numpy uhd-host
   sudo uhd_images_downloader -t b2xx
   # Verify USRP-2900 is detected over USB:
   uhd_find_devices

2. COPY THE unoq_v2v/ FOLDER TO BOTH UNO Q BOARDS:
   scp -r unoq_v2v/ user@unoq-tx:~/unoq_v2v/
   scp -r unoq_v2v/ user@unoq-rx:~/unoq_v2v/

3. ATTACH MONOPOLE ANTENNA TO "TX1 RX1" (TX/RX) ON BOTH SDRs.

4. RUN TERMINAL COMMANDS:
   --- UNO Q #1 (TX - Normal Driving Fixed Message @ 5890 MHz C-V2X) ---
   cd ~/unoq_v2v
   python3 unoq_tx.py --freq 5890e6 --tx-gain 30 --rate-hz 2 --repeats 2

   --- UNO Q #2 (RX - Receive & Decode 3GPP Rel-14 PC5 Messages @ 5890 MHz) ---
   cd ~/unoq_v2v
   python3 unoq_rx.py --freq 5890e6 --rx-gain 30

   (Optional ISM 866 MHz test: replace --freq 5890e6 with --freq 866e6 on BOTH boards.)

5. 2GB RAM OPTIMIZATIONS INCLUDED:
   - Zero FastAPI, Uvicorn, Node, React, SciPy, or SQLite overhead (~45 MB RSS).
   - Precomputed RRC filter & 4096-pt FFT frequency grid.
   - Pre-allocated RX buffer & bounded queue (maxsize=4) + bounded deduplication (128).
