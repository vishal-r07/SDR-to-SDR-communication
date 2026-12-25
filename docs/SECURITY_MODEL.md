# VEIL-X Security Model

1. **Public Safety Broadcasts (CAM/DENM — Authenticity & Integrity, Not Encryption)**
   - Signed with **ECDSA on NIST P-256 + SHA-256** using **VEIL-X Laboratory PKI** (`LabPKI`, software-protected keys with `0o600` permissions; no HSM).
   - Verifies certificate trust chain, expiry, CRL revocation, ITS-AID permissions, freshness window (`3s`), and bounded replay cache.
   - Followed by **Physical Plausibility Checks** (`PhysicalPlausibilityEngine`) so signed false telemetry is flagged `AUTHENTIC_BUT_SUSPICIOUS`.
   - Public broadcasts are readable by any receiver by design; an observer cannot forge Vehicle A's signature.

2. **Private V2V Diagnostics (Confidentiality + Integrity)**
   - **Authenticated Ephemeral ECDH (P-256)**: Separate ephemeral ECDH key pairs (never reusing ECDSA signing keys), signed handshake transcript, **HKDF-SHA-256** key derivation, and mutual HMAC key confirmation (`PrivateSessionManager`).
   - **AES-256-GCM**: 96-bit monotonic nonce (`4B salt + 8B counter`, never reused), cleartext header bound as AAD, strict sequence replay protection.

3. **In-Vehicle CAN Security Gateway**
   - Enforces CAN ID allowlist (`0x050`, `0x101`–`0x103`, `0x201`), DLC, rate limits, signal range, staleness, and NavIC fix validity. Unauthenticated RF packets never actuate vehicle motors.
