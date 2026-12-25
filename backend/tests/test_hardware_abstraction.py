"""Phase 2 tests: Hardware abstraction, capability validation, RX-only enforcement, and RF safety."""

import pytest

from backend.drivers.mock_driver import SimulatedSDRDevice
from backend.drivers.rtlsdr_driver import RTLSDRDevice
from backend.drivers.uhd_driver import _parse_uhd_find_output
from backend.hardware.base import DeviceInfo, DriverType, RadioConfig, StreamDirection
from backend.hardware.manager import HardwareManager
from backend.hardware.safety import SafetyVerificationState, validate_device_config


def test_parse_uhd_find_output():
    sample = """
    -- UHD Device 0
    type: b200
    name: MyB210
    serial: 318A9B2
    product: B210

    -- UHD Device 1
    type: b200
    serial: 318A9B9
    product: B200mini
    """
    devs = _parse_uhd_find_output(sample)
    assert len(devs) == 2
    assert devs[0]["serial"] == "318A9B2"
    assert devs[0]["product"] == "B210"
    assert devs[1]["serial"] == "318A9B9"


def test_rx_only_device_cannot_be_assigned_tx():
    rtl_info = DeviceInfo(
        serial="RTL0001",
        name="RTL-SDR",
        manufacturer="Realtek",
        model="RTL2832U",
        driver=DriverType.RTLSDR,
        driver_status="mocked",
        usb_status="connected",
        is_simulated=False,
    )
    rtl = RTLSDRDevice(rtl_info)
    caps = rtl.get_capabilities()
    assert caps.tx_supported is False
    assert caps.rx_supported is True

    check = validate_device_config(
        caps,
        StreamDirection.TX,
        RadioConfig(center_freq_hz=915e6, sample_rate_hz=1e6, bandwidth_hz=1e6, gain_db=10),
    )
    assert not check.valid
    assert any("RX-only" in e for e in check.errors)

    with pytest.raises(RuntimeError):
        rtl.start_tx()


def test_rf_safety_attenuation_and_protected_bands():
    safety = SafetyVerificationState(
        cabled_attenuated_confirmed=True,
        attenuation_db=20.0,
        tx_max_power_dbm=10.0,
        rx_max_input_dbm=-15.0,
        authorized_frequency_confirmed=True,
    )
    ok, msg = safety.is_rf_path_safe()
    assert not ok
    assert "30.0 dB" in msg

    safety.attenuation_db = 30.0
    ok2, _ = safety.is_rf_path_safe()
    assert ok2

    sim_caps = SimulatedSDRDevice(
        DeviceInfo("SIM-1", "Sim", "Sim", "Sim", DriverType.SIMULATED, "sim", "virtual", True)
    ).get_capabilities()
    # Protected GNSS band 1575.42 MHz without cabled confirmation must fail
    res = validate_device_config(
        sim_caps,
        StreamDirection.TX,
        RadioConfig(center_freq_hz=1575.42e6, sample_rate_hz=1e6, bandwidth_hz=1e6, gain_db=20),
        cabled_confirmed=False,
    )
    assert not res.valid


def test_hardware_manager_serial_assignment():
    mgr = HardwareManager()
    found = mgr.discover_devices(include_simulated=True)
    serials = {d.serial for d in found}
    assert "SIM-TX-001" in serials
    assert "SIM-RX-002" in serials

    mgr.connect("SIM-TX-001", role="tx")
    mgr.connect("SIM-RX-002", role="rx")
    assert mgr.get_tx_device().info.serial == "SIM-TX-001"
    assert mgr.get_rx_device().info.serial == "SIM-RX-002"

    # Cannot assign same device to both TX and RX
    with pytest.raises(ValueError):
        mgr.assign_role("SIM-TX-001", "rx")

    res = mgr.configure_pair(
        RadioConfig(center_freq_hz=915e6, sample_rate_hz=1e6, bandwidth_hz=1e6, gain_db=30),
        RadioConfig(center_freq_hz=915e6, sample_rate_hz=1e6, bandwidth_hz=1e6, gain_db=30),
    )
    assert res["actual_tx"]["center_freq_hz"] == 915e6
    mgr.close_all()
