/*
 * UNO Q STM32U585 (Arduino Zephyr Core) Bidirectional CAN <-> Serial Bridge
 * Uses native Zephyr <zephyr/drivers/can.h> (no Arduino_CAN.h required).
 *
 * - CAN -> Linux (/dev/ttyHS1): prints "CAN <hex_id> <hex_bytes>\n"
 * - Linux -> CAN (/dev/ttyHS1): reads  "TX <hex_id> <hex_bytes>\n" and sends onto CAN
 */

#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/can.h>

#if DT_HAS_CHOSEN(zephyr_canbus)
const struct device *const can_dev = DEVICE_DT_GET(DT_CHOSEN(zephyr_canbus));
#elif DT_NODE_HAS_STATUS(DT_NODELABEL(fdcan1), okay)
const struct device *const can_dev = DEVICE_DT_GET(DT_NODELABEL(fdcan1));
#else
const struct device *const can_dev = DEVICE_DT_GET_ANY(st_stm32_fdcan);
#endif

CAN_MSGQ_DEFINE(rx_msgq, 16);
const struct can_filter rx_filter_all = {
  .id = 0,
  .mask = 0,
  .flags = 0
};

String rxLine;

uint8_t hexNibble(char c) {
  if (c >= '0' && c <= '9') return (uint8_t)(c - '0');
  if (c >= 'a' && c <= 'f') return (uint8_t)(c - 'a' + 10);
  if (c >= 'A' && c <= 'F') return (uint8_t)(c - 'A' + 10);
  return 0;
}

void handleSerialTx() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      rxLine.trim();
      if (rxLine.startsWith("TX ")) {
        int sp1 = rxLine.indexOf(' ', 3);
        if (sp1 > 3) {
          uint32_t cid = (uint32_t)strtoul(rxLine.substring(3, sp1).c_str(), nullptr, 16);
          String hexData = rxLine.substring(sp1 + 1);
          hexData.trim();
          uint8_t len = (uint8_t)min((int)(hexData.length() / 2), 8);
          struct can_frame tx_frame = {0};
          tx_frame.id = cid & 0x7FF;
          tx_frame.dlc = len;
          for (uint8_t i = 0; i < len; i++) {
            tx_frame.data[i] = (hexNibble(hexData[2 * i]) << 4) | hexNibble(hexData[2 * i + 1]);
          }
          can_send(can_dev, &tx_frame, K_MSEC(20), NULL, NULL);
        }
      }
      rxLine = "";
    } else if (rxLine.length() < 64) {
      rxLine += c;
    }
  }
}

void setup() {
  Serial.begin(115200);
  if (!device_is_ready(can_dev)) {
    Serial.println("CAN_ERR device_not_ready");
    while (1) { delay(1000); }
  }
  if (can_set_bitrate(can_dev, 500000) != 0) {
    Serial.println("CAN_ERR bitrate_500k_failed");
  }
  if (can_set_mode(can_dev, CAN_MODE_NORMAL) != 0 || can_start(can_dev) != 0) {
    Serial.println("CAN_ERR start_failed");
    while (1) { delay(1000); }
  }
  can_add_rx_filter_msgq(can_dev, &rx_msgq, &rx_filter_all);
  Serial.println("CAN_READY 500k");
}

void loop() {
  handleSerialTx();
  struct can_frame rx_frame;
  while (k_msgq_get(&rx_msgq, &rx_frame, K_NO_WAIT) == 0) {
    Serial.print("CAN ");
    Serial.print(rx_frame.id, HEX);
    Serial.print(" ");
    for (uint8_t i = 0; i < rx_frame.dlc; i++) {
      if (rx_frame.data[i] < 0x10) Serial.print('0');
      Serial.print(rx_frame.data[i], HEX);
    }
    Serial.println();
  }
}
