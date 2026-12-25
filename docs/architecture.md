# VEIL-X Architecture

## Distributed Two-Node Topology
- **Vehicle A (`deployment/unoq-a/veh_a_agent.py`)**: UNO Q #1 (ARM64, 2 GB RAM) + USRP-2900 #1 + Nano 1 (L298N 4 motors + dynamics/GNSS sim) + Nano 2 (Headlight/Warning/Siren) over 500 kbps CAN (`D4=CAN_TX`, `D5=CAN_RX`).
- **Vehicle B (`deployment/unoq-b/veh_b_agent.py`)**: UNO Q #2 (ARM64, 2 GB RAM) + USRP-2900 #2. Performs RF demodulation, integrity, ECDSA P-256 verification, replay/freshness, plausibility, and local safety warnings independently of laptop/Wi-Fi/cloud.
- **Laptop Engineering Console (`backend/main.py` + `frontend/`)**: Connects over local management network for telemetry, scenarios, attack lab, and JSON/CSV reports; never relays safety messages.

## Layered Software Separation
1. CAN / ECU Layer (`config/can/veilx_vehicle.dbc`, `backend/veilx/vehicle/can_gateway.py`)
2. Canonical Vehicle State (`backend/veilx/vehicle/canonical.py`)
3. Facilities (`backend/veilx/its_messages/cam_denm.py` — `VEILX_LAB_CAM_DENM_V1`)
4. Security (`backend/veilx/security/pki.py`, `private_session.py`, `plausibility.py`)
5. Radio Transport (`backend/veilx/transport/`: `SimulationTransport`, `RawSdrTransport`, `LtePc5Transport`)
6. Hardware Abstraction & RF Gate (`backend/drivers/uhd_driver.py`, `backend/veilx/safety/rf_gate.py`)
7. Safety Decision Engine (`backend/veilx/safety/collision.py`)
8. Optional V2N Cloud Plane (`backend/veilx/v2n/cloud_client.py` — TLS 1.3, decoupled from V2V)
