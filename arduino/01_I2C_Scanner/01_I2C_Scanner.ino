\
/*
  01_I2C_Scanner.ino
  Arduino UNO I2C 掃描器（用於確認 MPU6050 是否有回應）
  - 版本：v1.0.0
  - 版本說明：掃描 1~126 位址，列出 ACK 的裝置
*/

#include <Wire.h>

static const uint32_t SERIAL_BAUD = 115200;
static const uint32_t I2C_CLOCK_HZ = 100000;

void setup() {
  Serial.begin(SERIAL_BAUD);
  delay(200);

  Wire.begin();                 // UNO 預設 SDA=A4, SCL=A5
  Wire.setClock(I2C_CLOCK_HZ);

  Serial.println();
  Serial.println(F("I2C Scanner (UNO) ..."));
  Serial.println(F("Expect MPU6050 at 0x68 or 0x69"));
  Serial.println();

  uint8_t found = 0;

  for (uint8_t addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    uint8_t err = Wire.endTransmission(true);

    if (err == 0) {
      found++;
      Serial.print(F("Found I2C device at 0x"));
      if (addr < 16) Serial.print('0');
      Serial.println(addr, HEX);
    }
  }

  if (found == 0) {
    Serial.println(F("No I2C device found."));
    Serial.println(F("Check: SDA(A4), SCL(A5), VCC, GND(common ground), wiring quality."));
  } else {
    Serial.print(F("Scan done. Found devices: "));
    Serial.println(found);
  }
}

void loop() {
  // nothing
}
