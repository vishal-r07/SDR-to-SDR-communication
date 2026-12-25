/*
 * SLAVE 1 — Nano 1: Powertrain (L298N 4 Motors) + Simulated GNSS/NavIC/Dynamics
 * Master ECU: UNO Q #1 (sends 0x050 Master Control Frame every 100 ms)
 * Default on boot: MODE_NORMAL (65 km/h forward, Brake OFF)
 *
 * Reads Master Command CAN ID 0x050:
 *   buf[0] = mode (0=STOP, 1=NORMAL, 2=BRAKE, 3=LEFT, 4=RIGHT, 5=EMERGENCY)
 *   buf[1] = flags (bit0=loadFlag, bit1=navicFix)
 *
 * Continuously broadcasts on CAN:
 *   0x101 (100 ms): speed, heading, accel, brake/ebrake/load/navic flags, category
 *   0x102 (200 ms): simulated GNSS lat/lon
 *   0x103 (500 ms): altitude, vehicle dimensions, NavIC sats, active mode
 */

#include <SPI.h>
#include <mcp_can.h>

const int CAN_CS_PIN  = 10;
const int CAN_INT_PIN = 2;
MCP_CAN CAN0(CAN_CS_PIN);

// L298N Motor Driver Pins
const int ENA = 5;
const int IN1 = 3;
const int IN2 = 4;
const int ENB = 6;
const int IN3 = 7;
const int IN4 = 8;

const uint8_t VEH_LEN_DM = 45;   // 4.5 m
const uint8_t VEH_WID_DM = 18;   // 1.8 m

enum DriveMode : uint8_t {
  MODE_STOP = 0,
  MODE_NORMAL = 1,
  MODE_BRAKE = 2,
  MODE_LEFT = 3,
  MODE_RIGHT = 4,
  MODE_EMERGENCY = 5
};

DriveMode mode = MODE_NORMAL;    // Default NORMAL driving
float simSpeedKmh = 65.0f;
float simHeadingDeg = 90.0f;
float simAccelMps2 = 0.2f;
int32_t simLat1e6 = 12971600L;
int32_t simLon1e6 = 77594600L;
int16_t simAltDm  = 9200;

bool brakeActive = false;
bool emergencyBrake = false;
bool loadFlag = false;
bool navicFix = true;
uint8_t vehCategory = 1;         // 1=Passenger, 5=Emergency

unsigned long last100ms = 0;
unsigned long last200ms = 0;
unsigned long last500ms = 0;

void driveMotors(int leftPwm, bool leftFwd, int rightPwm, bool rightFwd) {
  digitalWrite(IN1, leftFwd ? HIGH : LOW);
  digitalWrite(IN2, leftFwd ? LOW  : HIGH);
  analogWrite(ENA, constrain(leftPwm, 0, 255));

  digitalWrite(IN3, rightFwd ? HIGH : LOW);
  digitalWrite(IN4, rightFwd ? LOW  : HIGH);
  analogWrite(ENB, constrain(rightPwm, 0, 255));
}

void stopMotors() {
  digitalWrite(IN1, LOW); digitalWrite(IN2, LOW); analogWrite(ENA, 0);
  digitalWrite(IN3, LOW); digitalWrite(IN4, LOW); analogWrite(ENB, 0);
}

void applyDriveMode() {
  switch (mode) {
    case MODE_NORMAL:
      driveMotors(180, true, 180, true);
      simSpeedKmh = 65.0f;
      simAccelMps2 = 0.2f;
      brakeActive = false;
      emergencyBrake = false;
      vehCategory = 1;
      break;
    case MODE_BRAKE:
      stopMotors();
      simSpeedKmh = 0.0f;
      simAccelMps2 = -8.5f;
      brakeActive = true;
      emergencyBrake = true;
      vehCategory = 1;
      break;
    case MODE_LEFT:
      driveMotors(90, true, 190, true);
      simSpeedKmh = 35.0f;
      simAccelMps2 = -0.5f;
      simHeadingDeg = fmod(simHeadingDeg + 355.0f, 360.0f);
      brakeActive = false;
      emergencyBrake = false;
      vehCategory = 1;
      break;
    case MODE_RIGHT:
      driveMotors(190, true, 90, true);
      simSpeedKmh = 35.0f;
      simAccelMps2 = -0.5f;
      simHeadingDeg = fmod(simHeadingDeg + 5.0f, 360.0f);
      brakeActive = false;
      emergencyBrake = false;
      vehCategory = 1;
      break;
    case MODE_EMERGENCY:
      driveMotors(255, true, 255, true);
      simSpeedKmh = 95.0f;
      simAccelMps2 = 2.8f;
      brakeActive = false;
      emergencyBrake = false;
      vehCategory = 5;
      break;
    case MODE_STOP:
    default:
      stopMotors();
      simSpeedKmh = 0.0f;
      simAccelMps2 = 0.0f;
      brakeActive = true;
      emergencyBrake = false;
      vehCategory = 1;
      break;
  }
}

void readMasterCan() {
  while (CAN_MSGAVAIL == CAN0.checkReceive()) {
    long unsigned int rxId = 0;
    unsigned char len = 0;
    unsigned char buf[8];
    CAN0.readMsgBuf(&rxId, &len, buf);

    if ((rxId & 0x7FF) == 0x050 && len >= 2) {
      uint8_t newMode = buf[0];
      if (newMode <= MODE_EMERGENCY) {
        mode = (DriveMode)newMode;
      }
      loadFlag = (buf[1] & 0x01) != 0;
      navicFix = (buf[1] & 0x02) != 0;
      applyDriveMode();
    }
  }
}

void sendCan101() {
  uint16_t spdCms = (uint16_t)(simSpeedKmh / 3.6f * 100.0f);
  uint16_t hdgCdeg = (uint16_t)(simHeadingDeg * 100.0f);
  int16_t accCms2 = (int16_t)(simAccelMps2 * 100.0f);
  uint8_t flags = (brakeActive ? 0x01 : 0)
                | (emergencyBrake ? 0x02 : 0)
                | (loadFlag ? 0x04 : 0)
                | (navicFix ? 0x08 : 0);

  byte buf[8];
  buf[0] = (spdCms >> 8) & 0xFF;
  buf[1] = spdCms & 0xFF;
  buf[2] = (hdgCdeg >> 8) & 0xFF;
  buf[3] = hdgCdeg & 0xFF;
  buf[4] = (accCms2 >> 8) & 0xFF;
  buf[5] = accCms2 & 0xFF;
  buf[6] = flags;
  buf[7] = vehCategory;
  CAN0.sendMsgBuf(0x101, 0, 8, buf);
}

void sendCan102() {
  if (simSpeedKmh > 1.0f && navicFix) {
    float rad = simHeadingDeg * 0.0174532925f;
    simLat1e6 += (int32_t)(cos(rad) * simSpeedKmh * 0.15f);
    simLon1e6 += (int32_t)(sin(rad) * simSpeedKmh * 0.15f);
  }
  byte buf[8];
  buf[0] = (simLat1e6 >> 24) & 0xFF;
  buf[1] = (simLat1e6 >> 16) & 0xFF;
  buf[2] = (simLat1e6 >> 8)  & 0xFF;
  buf[3] = simLat1e6 & 0xFF;
  buf[4] = (simLon1e6 >> 24) & 0xFF;
  buf[5] = (simLon1e6 >> 16) & 0xFF;
  buf[6] = (simLon1e6 >> 8)  & 0xFF;
  buf[7] = simLon1e6 & 0xFF;
  CAN0.sendMsgBuf(0x102, 0, 8, buf);
}

void sendCan103() {
  byte buf[8];
  buf[0] = (simAltDm >> 8) & 0xFF;
  buf[1] = simAltDm & 0xFF;
  buf[2] = VEH_LEN_DM;
  buf[3] = VEH_WID_DM;
  buf[4] = navicFix ? 9 : 0;
  buf[5] = (uint8_t)mode;
  buf[6] = 0;
  buf[7] = 0;
  CAN0.sendMsgBuf(0x103, 0, 8, buf);
}

void setup() {
  Serial.begin(115200);
  pinMode(ENA, OUTPUT); pinMode(IN1, OUTPUT); pinMode(IN2, OUTPUT);
  pinMode(ENB, OUTPUT); pinMode(IN3, OUTPUT); pinMode(IN4, OUTPUT);

  while (CAN0.begin(MCP_ANY, CAN_500KBPS, MCP_8MHZ) != CAN_OK) {
    Serial.println(F("[NANO1-SLAVE] MCP2515 init failed, retrying..."));
    delay(500);
  }
  CAN0.setMode(MCP_NORMAL);
  applyDriveMode();
  Serial.println(F("[NANO1-SLAVE] Online in DEFAULT NORMAL mode. Listening to UNO Q (0x050)..."));
}

void loop() {
  readMasterCan();
  unsigned long now = millis();
  if (now - last100ms >= 100) {
    last100ms = now;
    sendCan101();
  }
  if (now - last200ms >= 200) {
    last200ms = now;
    sendCan102();
  }
  if (now - last500ms >= 500) {
    last500ms = now;
    sendCan103();
  }
}
