#!/usr/bin/env bash
set -e
echo "Installing GNU Radio, UHD, python3-uhd, and numpy..."
sudo apt update
sudo apt install -y gnuradio uhd-host python3-uhd python3-numpy

echo "Downloading USRP B200/NI-2900 FPGA/FW images..."
sudo uhd_images_downloader -t b2xx || uhd_images_downloader -t b2xx

echo "Configuring USB udev permissions for NI USRP-2900 (VID 3923) and Ettus B200 (VID 2500)..."
if [ -f /usr/lib/uhd/utils/uhd-usrp.rules ]; then
  sudo cp /usr/lib/uhd/utils/uhd-usrp.rules /etc/udev/rules.d/
fi
sudo tee /etc/udev/rules.d/99-ni-usrp-2900.rules >/dev/null <<'EOF'
SUBSYSTEM=="usb", ATTR{idVendor}=="3923", MODE="0666"
SUBSYSTEM=="usb", ATTR{idVendor}=="2500", MODE="0666"
EOF
sudo udevadm control --reload-rules
sudo udevadm trigger

echo "Done! Unplug & replug your USRP-2900 into USB 3.0, then run: uhd_find_devices"
