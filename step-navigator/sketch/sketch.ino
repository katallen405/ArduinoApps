// MPU-6050 -> Linux side. Streams 6-axis samples at 50 Hz via Bridge.
// Raw Wire register access, so no IMU library is needed.
#include <Wire.h>
#include <Arduino_RouterBridge.h>
#include <Arduino_LED_Matrix.h>

// Which I2C bus the MPU-6050 is on. UNO Q: Wire = A4/A5 header pins,
// Wire1 = Qwiic connector. Change if the sensor isn't found.
#define IMU_WIRE Wire
#define MPU_ADDR 0x68          // 0x69 if AD0 is pulled high
#define SAMPLE_PERIOD_MS 20    // 50 Hz

const float ACC_LSB_PER_G   = 2048.0f;  // +-16 g (heel strikes spike hard)
const float GYR_LSB_PER_DPS = 32.8f;    // +-1000 dps

// 8x13 LED matrix: Python renders frames (scrolling IP:port at startup) and sends
// each as 104 chars of '0'/'1'.
Arduino_LED_Matrix matrix;
static uint8_t matrixFrame[8 * 13];

void matrix_frame(String s) {
  for (int i = 0; i < 8 * 13; i++) matrixFrame[i] = (i < (int)s.length() && s[i] == '1') ? 7 : 0;
  matrix.draw(matrixFrame);
}

static void writeReg(uint8_t reg, uint8_t val) {
  IMU_WIRE.beginTransmission(MPU_ADDR);
  IMU_WIRE.write(reg);
  IMU_WIRE.write(val);
  IMU_WIRE.endTransmission();
}

static bool readSample(float *o) {
  IMU_WIRE.beginTransmission(MPU_ADDR);
  IMU_WIRE.write(0x3B);  // ACCEL_XOUT_H
  if (IMU_WIRE.endTransmission(false) != 0) return false;
  if (IMU_WIRE.requestFrom((uint8_t)MPU_ADDR, (uint8_t)14) != 14) return false;
  int16_t v[7];
  for (int i = 0; i < 7; i++) {
    uint8_t h = IMU_WIRE.read(), l = IMU_WIRE.read();
    v[i] = (int16_t)((h << 8) | l);
  }
  o[0] = v[0] / ACC_LSB_PER_G;  o[1] = v[1] / ACC_LSB_PER_G;  o[2] = v[2] / ACC_LSB_PER_G;
  o[3] = v[4] / GYR_LSB_PER_DPS; o[4] = v[5] / GYR_LSB_PER_DPS; o[5] = v[6] / GYR_LSB_PER_DPS;
  return true;
}

void setup() {
  Bridge.begin();
  matrix.begin();
  matrix.setGrayscaleBits(3);
  matrix.clear();
  Bridge.provide("matrix_frame", matrix_frame);
  IMU_WIRE.begin();
  IMU_WIRE.setClock(400000);
  writeReg(0x6B, 0x00);  // wake
  writeReg(0x1A, 0x03);  // DLPF ~44 Hz
  writeReg(0x1B, 0x10);  // gyro +-1000 dps
  writeReg(0x1C, 0x18);  // accel +-16 g
}

void loop() {
  static uint32_t next = 0;
  uint32_t now = millis();
  if ((int32_t)(now - next) < 0) return;
  next = now + SAMPLE_PERIOD_MS;
  float s[6];
  if (readSample(s)) {
    Bridge.notify("imu", s[0], s[1], s[2], s[3], s[4], s[5], (int)now);
  }
}
