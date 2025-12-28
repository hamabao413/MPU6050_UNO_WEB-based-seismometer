\
/*
  02_MPU6050_Quake_Logger.ino
  Arduino UNO + MPU6050 震動/地震測試（Serial 輸出 + 事件偵測）

  v1.1.0 變更：
  - 建議將 SAMPLE_MS 調整到 10~20ms（100~50Hz）以更接近常見強震儀取樣率
  - Web 端已改為固定時間視窗顯示、並顯示估算延遲(ms)


  特色：
  - 不依賴外部 MPU6050 函式庫（直接讀取暫存器）
  - 輸出格式：aX/aY/aZ/tmp/gX/gY/gZ（接近你舊輸出風格）
  - 震動事件偵測：以加速度向量大小偏離 1g 的幅度作為近似震動強度
  - 啟動後 2 秒自動校正偏移（請保持靜止）

  版本：v1.1.0
*/

#include <Wire.h>

// ====== 使用者可調參數 ======
static const uint8_t  MPU_ADDR = 0x68;  // 0x68 或 0x69（依掃描結果調整）
static const uint32_t SERIAL_BAUD = 115200;
static const uint32_t I2C_CLOCK_HZ = 100000;

static const uint16_t SAMPLE_MS = 20;           // 取樣間隔（ms），建議 10~20ms           // 取樣間隔（ms）
static const float    QUAKE_THRESHOLD_G = 0.18; // 震動觸發門檻（g），建議 0.10~0.50
static const uint32_t EVENT_COOLDOWN_MS = 1200; // 事件冷卻時間（ms）
static const uint16_t CALIB_MS = 2000;          // 啟動校正時間（ms）

// 量測比例（MPU6050 預設 ACCEL=±2g）
static const float ACC_LSB_PER_G  = 16384.0f;  // ±2g

// ====== MPU6050 暫存器 ======
static const uint8_t REG_WHO_AM_I   = 0x75;
static const uint8_t REG_PWR_MGMT_1 = 0x6B;
static const uint8_t REG_ACCEL_XOUT_H = 0x3B;

// ====== 狀態 ======
int16_t accBiasX = 0, accBiasY = 0, accBiasZ = 0;
uint32_t lastSampleMs = 0;
uint32_t lastEventMs  = 0;
uint32_t eventCount   = 0;

struct MpuRaw {
  int16_t ax, ay, az;
  int16_t temp;
  int16_t gx, gy, gz;
};

static bool writeReg(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(val);
  return (Wire.endTransmission(true) == 0);
}

static bool readBytes(uint8_t startReg, uint8_t* out, uint8_t len) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(startReg);
  if (Wire.endTransmission(false) != 0) return false; // repeated start
  uint8_t got = Wire.requestFrom((int)MPU_ADDR, (int)len, (int)true);
  if (got != len) return false;
  for (uint8_t i = 0; i < len; i++) out[i] = Wire.read();
  return true;
}

static bool readWhoAmI(uint8_t &who) {
  uint8_t b = 0xFF;
  if (!readBytes(REG_WHO_AM_I, &b, 1)) return false;
  who = b;
  return true;
}

static bool readRaw(MpuRaw &m) {
  uint8_t buf[14];
  if (!readBytes(REG_ACCEL_XOUT_H, buf, 14)) return false;

  m.ax   = (int16_t)((buf[0]  << 8) | buf[1]);
  m.ay   = (int16_t)((buf[2]  << 8) | buf[3]);
  m.az   = (int16_t)((buf[4]  << 8) | buf[5]);
  m.temp = (int16_t)((buf[6]  << 8) | buf[7]);
  m.gx   = (int16_t)((buf[8]  << 8) | buf[9]);
  m.gy   = (int16_t)((buf[10] << 8) | buf[11]);
  m.gz   = (int16_t)((buf[12] << 8) | buf[13]);

  return true;
}

static float rawTempToC(int16_t rawTemp) {
  // Temp_in_C = raw/340 + 36.53
  return ((float)rawTemp) / 340.0f + 36.53f;
}

static void calibrateBias() {
  Serial.println(F("[CAL] 校正開始（請保持靜止）..."));
  uint32_t t0 = millis();

  int32_t sumX = 0, sumY = 0, sumZ = 0;
  uint16_t n = 0;

  while (millis() - t0 < CALIB_MS) {
    MpuRaw m;
    if (readRaw(m)) {
      sumX += m.ax;
      sumY += m.ay;
      sumZ += m.az;
      n++;
    }
    delay(5);
  }

  if (n == 0) {
    Serial.println(F("[CAL] 讀取失敗，無法校正（請先跑 I2C Scanner 確認 0x68/0x69）"));
    accBiasX = accBiasY = accBiasZ = 0;
    return;
  }

  accBiasX = (int16_t)(sumX / (int32_t)n);
  accBiasY = (int16_t)(sumY / (int32_t)n);
  accBiasZ = (int16_t)(sumZ / (int32_t)n);

  Serial.print(F("[CAL] 完成。Bias ax/ay/az = "));
  Serial.print(accBiasX); Serial.print(F(", "));
  Serial.print(accBiasY); Serial.print(F(", "));
  Serial.println(accBiasZ);

  Serial.println(F("[CAL] 開始即時輸出..."));
}

static void printLine(const MpuRaw &m, float tempC) {
  Serial.print(F("aX = "));  Serial.print(m.ax);
  Serial.print(F(" | aY = ")); Serial.print(m.ay);
  Serial.print(F(" | aZ = ")); Serial.print(m.az);
  Serial.print(F(" | tmp = ")); Serial.print(tempC, 2);
  Serial.print(F(" | gX = ")); Serial.print(m.gx);
  Serial.print(F(" | gY = ")); Serial.print(m.gy);
  Serial.print(F(" | gZ = ")); Serial.println(m.gz);
}

static float quakeStrengthG(const MpuRaw &m) {
  float ax = (float)(m.ax - accBiasX) / ACC_LSB_PER_G;
  float ay = (float)(m.ay - accBiasY) / ACC_LSB_PER_G;
  float az = (float)(m.az - accBiasZ) / ACC_LSB_PER_G;

  float mag = sqrt(ax*ax + ay*ay + az*az);
  return fabs(mag - 1.0f);
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  delay(200);

  Wire.begin();                 // UNO: SDA=A4, SCL=A5
  Wire.setClock(I2C_CLOCK_HZ);

  Serial.println();
  Serial.println(F("MPU6050 Quake Logger (UNO) v1.0.0"));
  Serial.print(F("I2C addr: 0x")); Serial.println(MPU_ADDR, HEX);

  bool ok = writeReg(REG_PWR_MGMT_1, 0x00);
  delay(50);

  uint8_t who = 0xFF;
  bool whoOk = readWhoAmI(who);

  if (!ok || !whoOk) {
    Serial.println(F("[ERR] 無法與 MPU6050 通訊。請先跑 01_I2C_Scanner 確認有掃到 0x68/0x69。"));
    Serial.println(F("      檢查：SDA(A4)、SCL(A5)、VCC、GND(共地)、線材/接觸、位址設定。"));
  } else {
    Serial.print(F("[OK] WHO_AM_I = 0x"));
    Serial.println(who, HEX);
  }

  calibrateBias();
  lastSampleMs = millis();
}

void loop() {
  uint32_t now = millis();
  if (now - lastSampleMs < SAMPLE_MS) return;
  lastSampleMs = now;

  MpuRaw m;
  if (!readRaw(m)) {
    Serial.println(F("[ERR] 讀取失敗（I2C requestFrom不足）"));
    delay(50);
    return;
  }

  float tempC = rawTempToC(m.temp);
  printLine(m, tempC);

  float strength = quakeStrengthG(m);
  if (strength >= QUAKE_THRESHOLD_G && (now - lastEventMs) >= EVENT_COOLDOWN_MS) {
    lastEventMs = now;
    eventCount++;

    Serial.print(F("*** QUake Event *** #"));
    Serial.print(eventCount);
    Serial.print(F(" | strength(g) = "));
    Serial.print(strength, 3);
    Serial.print(F(" | t(ms) = "));
    Serial.println(now);
  }
}
