/*
 * SLAVE 2 — Nano 2: Body Lighting (Headlight + Warning LED + Siren)
 * Master ECU: UNO Q #1 (0x050) + Powertrain Slave: Nano 1 (0x101)
 *
 * Automatically reacts to:
 *   - Nano 1's reported Brake / Emergency Brake / Speed / Category (0x101)
 *   - UNO Q Master ECU's Headlight / Siren override bits (0x050)
 * Continuously broadcasts 0x201 (100 ms) back to UNO Q Master ECU.
 */

#include <SPI.h>
#include <mcp_can.h>

const int CAN_CS_PIN  = 10;
const int CAN_INT_PIN = 2;
MCP_CAN CAN0(CAN_CS_PIN);

const int HEADLIGHT_PIN = 4;
const int WARNING_PIN   = 5;
const int SIREN_PIN     = 6;

bool headlightOn = true;       // Default ON in Normal Driving
uint8_t warningState = 0;      // 0=OFF, 1=BLINK_BRAKE, 2=STROBE_EMERGENCY
bool sirenOn = false;

bool masterHeadlight = true;
bool masterSiren = false;
bool nano1Brake = false;
bool nano1EBrake = false;
uint8_t nano1Cat = 1;

unsigned long lastCanTx = 0;
unsigned long lastBlink = 0;
bool ledPhase = false;

void readCanBus() {
  while (CAN_MSGAVAIL == CAN0.checkReceive()) {
    long unsigned int rxId = 0;
    unsigned char len = 0;
    unsigned char buf[8];
    CAN0.readMsgBuf(&rxId, &len, buf);
    uint16_t id = rxId & 0x7FF;

    if (id == 0x050 && len >= 3) {
      // Master ECU command from UNO Q
      uint8_t mMode = buf[0];
      masterHeadlight = (buf[2] & 0x01) != 0;
      masterSiren = (buf[2] & 0x02) != 0 || (mMode == 5);
    } else if (id == 0x101 && len >= 8) {
      // Live telemetry from Nano 1 (Motor Slave)
      uint8_t flags = buf[6];
      nano1Brake = (flags & 0x01) != 0;
      nano1EBrake = (flags & 0x02) != 0;
      nano1Cat = buf[7];
    }
  }

  headlightOn = masterHeadlight;
  if (masterSiren || nano1Cat == 5) {
    warningState = 2; // Fast strobe
    sirenOn = true;
  } else if (nano1EBrake || nano1Brake) {
    warningState = 1; // Brake warning blink
    sirenOn = false;
  } else {
    warningState = 0; // Normal driving
    sirenOn = false;
  }
}

void updateOutputs() {
  digitalWrite(HEADLIGHT_PIN, headlightOn ? HIGH : LOW);

  unsigned long now = millis();
  unsigned long interval = (warningState == 2) ? 100 : 250;
  if (warningState == 0) {
    digitalWrite(WARNING_PIN, LOW);
    digitalWrite(SIREN_PIN, LOW);
  } else {
    if (now - lastBlink >= interval) {
      lastBlink = now;
      ledPhase = !ledPhase;
      digitalWrite(WARNING_PIN, ledPhase ? HIGH : LOW);
      digitalWrite(SIREN_PIN, (sirenOn && ledPhase) ? HIGH : LOW);
    }
  }
}

void sendCan201() {
  byte buf[4];
  buf[0] = headlightOn ? 1 : 0;
  buf[1] = warningState;
  buf[2] = sirenOn ? 1 : 0;
  buf[3] = 0;
  CAN0.sendMsgBuf(0x201, 0, 4, buf);
}

void setup() {
  Serial.begin(115200);
  pinMode(HEADLIGHT_PIN, OUTPUT);
  pinMode(WARNING_PIN, OUTPUT);
  pinMode(SIREN_PIN, OUTPUT);

  while (CAN0.begin(MCP_ANY, CAN_500KBPS, MCP_8MHZ) != CAN_OK) {
    Serial.println(F("[NANO2-SLAVE] MCP2515 init failed, retrying..."));
    delay(500);
  }
  CAN0.setMode(MCP_NORMAL);
  Serial.println(F("[NANO2-SLAVE] Online. Following UNO Q (0x050) + Nano 1 (0x101)..."));
}

void loop() {
  readCanBus();
  updateOutputs();

  unsigned long now = millis();
  if (now - lastCanTx >= 100) {
    lastCanTx = now;
    sendCan201();
  }
}
