// ESP32-C3 Super Mini - Four-button + EC11 Dial PC controller (firmware 2.0.0-EC11)
// Board: "ESP32C3 Dev Module", USB CDC On Boot: ENABLED (GPIO20/21 are used by OLED/button)
// Libraries: U8g2, ArduinoJson 7.x   (Preferences, mbedTLS ship with the ESP32 core)
// --------------------------------------------------
// Uses BLE GATT for command link & EC11 rotary knob controls.
// Shortcut buttons remain 100% identical to original design.
// --------------------------------------------------

#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLE2902.h>
#include <Preferences.h>
#include <Wire.h>
#include <U8g2lib.h>
#include <ArduinoJson.h>
#include <time.h>
#include <sys/time.h>
#include "mbedtls/md.h"

// BLE UUIDs
#define SERVICE_UUID        "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
#define CONTROL_CHAR_UUID   "beb5483e-36e1-4688-b7f5-ea07361b26a8"

#define FW_VERSION "2.0.0-EC11"

// ----------------------- Pins (your wiring table) -----------------------
const int PIN_SDA = 20, PIN_SCL = 5;
const int PIN_BTN[5] = {3, 21, 1, 2, 10};   // 0 centre, 1 top, 2 right, 3 bottom, 4 left (UNCHANGED)
const int PIN_ENC_A = 4;                     // EC11 Phase A (CLK) - freed from mic
const int PIN_ENC_B = 6;                     // EC11 Phase B (DT)  - freed from mic
const int PIN_ENC_SW = 7;                    // EC11 Push Switch   - freed from mic
const int BATTERY_PIN = 0;                   // Battery monitor via voltage divider on GPIO0

// ----------------------- Globals -----------------------
U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
Preferences prefs;
BLEServer *pServer = nullptr;
BLECharacteristic *pControlChar = nullptr;
bool deviceConnected = false;
uint8_t contrast = 120;

// Application state (Shortcut slots completely preserved)
struct Slot { char l[9]; char n[17]; bool e; bool c; };
Slot slots[4] = {
  {"WORK", "Work Mode", true, false},
  {"MIN ALL", "Minimize All", true, false},
  {"CLOSE", "Close All Apps", true, true},
  {"SHUTDN", "Shutdown PC", true, true}
};

enum Screen { S_HOME, S_MENU, S_SHORT, S_GAME, S_DIAL, S_STATUS, S_SET, S_ABOUT, S_CONFIRM, S_CANCEL, S_PAIR };
enum Ev { E_NONE, E_SHORT, E_LONG };
Screen scr = S_HOME;
int menuIdx = 0, setIdx = 0, confirmSlot = 0;
const int MENU_COUNT = 6;
const char *MENU[MENU_COUNT] = {"Shortcuts", "Game Mode", "Dial Controller", "Connection Status", "Device Settings", "About"};
const char *SETM[5] = {"Pair with PC", "Forget PC", "Brightness", "Reboot", "Back"};

// 24x24 Monochrome Menu Icons
static const unsigned char MENU_ICON_SHORT[] U8X8_PROGMEM = {
  0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xf8, 0xc3, 0x1f, 0x04, 0x24, 0x20, 0x04, 0x24, 0x20, 0xe4,
  0x24, 0x27, 0xe4, 0x24, 0x27, 0xe4, 0x24, 0x27, 0x04, 0x24, 0x20, 0x04, 0x24, 0x20, 0xf8, 0xc3,
  0x1f, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xf8, 0xc3, 0x1f, 0x04, 0x24, 0x20, 0x04, 0x24, 0x20,
  0xe4, 0x24, 0x27, 0xe4, 0x24, 0x27, 0xe4, 0x24, 0x27, 0x04, 0x24, 0x20, 0x04, 0x24, 0x20, 0xf8,
  0xc3, 0x1f, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};

static const unsigned char MENU_ICON_GAME[] U8X8_PROGMEM = {
  0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xf0, 0x00, 0x0f, 0xf0, 0x00, 0x0f, 0xf0,
  0xc3, 0x0f, 0xf8, 0xff, 0x1f, 0xfc, 0xff, 0x3f, 0xfc, 0xff, 0x3f, 0x3c, 0xfe, 0x3d, 0x3c, 0xd6,
  0x3f, 0x1c, 0x7c, 0x37, 0x3c, 0xfe, 0x3f, 0x3c, 0xfe, 0x3d, 0xfc, 0x81, 0x3f, 0xfc, 0x81, 0x3f,
  0xfc, 0x81, 0x3f, 0xfc, 0x81, 0x3f, 0xf0, 0x81, 0x0f, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
  0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};

static const unsigned char MENU_ICON_DIAL[] U8X8_PROGMEM = {
  0x00, 0x18, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xff, 0x00, 0x80,
  0x81, 0x01, 0x40, 0x24, 0x02, 0x20, 0xe7, 0x04, 0xb0, 0xe7, 0x0d, 0x90, 0xe7, 0x09, 0xd0, 0xe7,
  0x0b, 0xd1, 0xe7, 0x8b, 0xd1, 0xff, 0x8b, 0xd0, 0xff, 0x0b, 0x90, 0xff, 0x09, 0xb0, 0xff, 0x0d,
  0x20, 0xff, 0x04, 0x40, 0x3c, 0x02, 0x80, 0x81, 0x01, 0x00, 0xff, 0x00, 0x00, 0x00, 0x00, 0x00,
  0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};

static const unsigned char MENU_ICON_CONN[] U8X8_PROGMEM = {
  0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x00, 0x00, 0x18, 0x00, 0x00, 0x38, 0x00, 0x00,
  0x58, 0x00, 0x04, 0x98, 0x40, 0x04, 0x18, 0x41, 0x04, 0x99, 0x40, 0x44, 0x5a, 0x44, 0x44, 0x3c,
  0x44, 0x44, 0x18, 0x44, 0x44, 0x18, 0x44, 0x44, 0x3c, 0x44, 0x44, 0x5a, 0x44, 0x04, 0x99, 0x40,
  0x04, 0x18, 0x41, 0x04, 0x98, 0x40, 0x00, 0x58, 0x00, 0x00, 0x38, 0x00, 0x00, 0x18, 0x00, 0x00,
  0x18, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};

static const unsigned char MENU_ICON_SET[] U8X8_PROGMEM = {
  0x00, 0x3c, 0x00, 0x00, 0x3c, 0x00, 0x00, 0x3c, 0x00, 0x18, 0x00, 0x18, 0x38, 0x7e, 0x1c, 0xf0,
  0xff, 0x0f, 0xe0, 0xff, 0x07, 0xe0, 0xff, 0x07, 0xe0, 0xff, 0x07, 0xf0, 0xc3, 0x0f, 0xf7, 0x81,
  0xef, 0xf7, 0x81, 0xef, 0xf7, 0x81, 0xef, 0xf7, 0x81, 0xef, 0xf0, 0xc3, 0x0f, 0xe0, 0xff, 0x07,
  0xe0, 0xff, 0x07, 0xe0, 0xff, 0x07, 0xf0, 0xff, 0x0f, 0x38, 0x7e, 0x1c, 0x18, 0x00, 0x18, 0x00,
  0x3c, 0x00, 0x00, 0x3c, 0x00, 0x00, 0x3c, 0x00
};

static const unsigned char MENU_ICON_ABOUT[] U8X8_PROGMEM = {
  0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xff, 0x00, 0xc0, 0xff, 0x03, 0xe0, 0x00, 0x07, 0x70,
  0x18, 0x0e, 0x38, 0x18, 0x1c, 0x18, 0x00, 0x18, 0x0c, 0x00, 0x30, 0x0c, 0x1c, 0x30, 0x0c, 0x18,
  0x30, 0x0c, 0x18, 0x30, 0x0c, 0x18, 0x30, 0x0c, 0x18, 0x30, 0x0c, 0x18, 0x30, 0x0c, 0x18, 0x30,
  0x18, 0x7e, 0x18, 0x38, 0x7e, 0x1c, 0x70, 0x00, 0x0e, 0xe0, 0x00, 0x07, 0xc0, 0xff, 0x03, 0x00,
  0xff, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
};

char devId[13];
uint8_t secret[32];
bool paired = false;
bool pairMode = false;
char pairCode[7] = "000000";
uint32_t pairUntil = 0;
uint8_t pairFails = 0;
int32_t tzOff = 19800;

// Authentication flags
bool authed = false;
String sessionN;
String myCn;

// Dial / Rotary state
char dialMode[16] = "Volume";
int dialVal = 50;
char dialTxt[20] = "50%";

// Command sequencing
uint32_t lastPing = 0, lastSt = 0, seqCtr = 0, cancelUntil = 0, confirmUntil = 0;
struct { bool on; uint32_t seq; int slot; uint32_t t; } pend = {false, 0, 0, 0};

// ---------------------- Battery Monitoring (GPIO0) ----------------------
int battPct = 100;
float battVolt = 4.2f;
uint32_t lastBattRead = 0;

void readBattery() {
  uint32_t now = millis();
  if (now - lastBattRead < 1000 && lastBattRead != 0) return;
  lastBattRead = now;

  if (BATTERY_PIN < 0) return;

  // Average 16 ADC samples for noise-free reading
  uint32_t sum = 0;
  for (int i = 0; i < 16; i++) {
    sum += analogReadMilliVolts(BATTERY_PIN);
    delayMicroseconds(100);
  }
  uint32_t pinMv = sum / 16;

  // Voltage divider: 4.2V (4200mV) at battery = 1.24V (1240mV) at GPIO0
  uint32_t vBatMv = (pinMv * 4200UL) / 1240UL;
  battVolt = vBatMv / 1000.0f;

  // 3.4V (3400mV) is 0%, 4.2V (4200mV) is 100% (range = 800mV)
  int pct = 0;
  if (vBatMv > 3400UL) {
    pct = (int)((vBatMv - 3400UL) * 100UL / 800UL);
  }
  battPct = constrain(pct, 0, 100);
}

// UI/toast helpers
char toastTxt[28] = "";
uint32_t toastUntil = 0;
void toast(const char *s, uint32_t ms = 3000) { strlcpy(toastTxt, s, sizeof toastTxt); toastUntil = millis() + ms; }

// ---------------------- Hex helpers ----------------------
String toHex(const uint8_t *b, size_t n) {
  String s; s.reserve(n * 2);
  for (size_t i = 0; i < n; i++) {
    char t[3]; snprintf(t, 3, "%02x", b[i]); s += t;
  }
  return s;
}
bool fromHex(const char *h, uint8_t *o, size_t n) {
  if (!h || strlen(h) != n * 2) return false;
  for (size_t i = 0; i < n; i++) {
    unsigned v; if (sscanf(h + 2 * i, "%2x", &v) != 1) return false; o[i] = v;
  }
  return true;
}
bool ctEq(const uint8_t *a, const uint8_t *b, size_t n) {
  uint8_t r = 0;
  for (size_t i = 0; i < n; i++) r |= a[i] ^ b[i];
  return r == 0;
}
void hmacRaw(const uint8_t *key, const uint8_t *msg, size_t len, uint8_t out[32]) {
  mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), key, 32, msg, len, out);
}
String hmacHex(const String &m) {
  uint8_t o[32];
  hmacRaw(secret, (const uint8_t *)m.c_str(), m.length(), o);
  return toHex(o, 32);
}

// ---------------------- EC11 Rotary Encoder & Push Button ----------------------
// 16-state Gray Code transition table for EC11
// Index: (prevState << 2) | currState
DRAM_ATTR static const int8_t ENC_TABLE[16] = {
   0,  1, -1,  0,
  -1,  0,  0,  1,
   1,  0,  0, -1,
   0, -1,  1,  0
};

volatile int8_t encDelta = 0;
portMUX_TYPE encMutex = portMUX_INITIALIZER_UNLOCKED;
int encDivisor = 4; // Default 4: Full-step (4 transitions per physical detent click for standard EC11)

void IRAM_ATTR encIsr() {
  static uint8_t prevState = 0b11;
  static int8_t subStep = 0;

  uint8_t a = digitalRead(PIN_ENC_A);
  uint8_t b = digitalRead(PIN_ENC_B);
  uint8_t currState = (a << 1) | b;
  if (currState == prevState) return;

  uint8_t index = (prevState << 2) | currState;
  prevState = currState;

  int8_t movement = ENC_TABLE[index];
  if (movement != 0) {
    subStep += movement;
    if (subStep >= encDivisor) {
      portENTER_CRITICAL_ISR(&encMutex);
      encDelta++;
      portEXIT_CRITICAL_ISR(&encMutex);
      subStep -= encDivisor;
    } else if (subStep <= -encDivisor) {
      portENTER_CRITICAL_ISR(&encMutex);
      encDelta--;
      portEXIT_CRITICAL_ISR(&encMutex);
      subStep += encDivisor;
    }
  }
}

const int K_NONE = 0;
const int K_SHORT = 1;
const int K_LONG = 2;

int pollKnobButton() {
  static bool lastState = HIGH, stableState = HIGH;
  static uint32_t lastChange = 0, pressStart = 0;
  static bool longFired = false;
  uint32_t now = millis();
  bool raw = digitalRead(PIN_ENC_SW);
  if (raw != lastState) {
    lastState = raw;
    lastChange = now;
  }
  if (now - lastChange > 35 && raw != stableState) {
    stableState = raw;
    if (stableState == LOW) { // Pressed down
      pressStart = now;
      longFired = false;
    } else { // Released
      if (!longFired && (now - pressStart < 500)) {
        return K_SHORT;
      }
    }
  }
  if (stableState == LOW && !longFired && (now - pressStart >= 500)) {
    longFired = true;
    return K_LONG;
  }
  return K_NONE;
}

void dialInit() {
  pinMode(PIN_ENC_A, INPUT_PULLUP);
  pinMode(PIN_ENC_B, INPUT_PULLUP);
  pinMode(PIN_ENC_SW, INPUT_PULLUP);
  encDivisor = 4; // Standard EC11 full-step (4 Gray code transitions per detent click)
  attachInterrupt(digitalPinToInterrupt(PIN_ENC_A), encIsr, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_ENC_B), encIsr, CHANGE);
}

// ---------------------- Persistence ----------------------
bool applyCfg(const String &line, bool persist) {
  JsonDocument d;
  if (line.length() == 0 || deserializeJson(d, line)) return false;
  JsonArray a = d["slots"];
  if (a.size() != 4) return false;
  for (int i = 0; i < 4; i++) {
    strlcpy(slots[i].l, a[i]["l"] | "", sizeof slots[i].l);
    strlcpy(slots[i].n, a[i]["n"] | "", sizeof slots[i].n);
    slots[i].e = a[i]["e"] | 0; slots[i].c = a[i]["c"] | 0;
  }
  tzOff = d["tz"] | tzOff;
  if (persist) {
    prefs.putString("cfg", line);
    JsonDocument o; o["t"] = "cfgack"; o["v"] = d["v"] | 0;
    sendJson(o);
  }
  return true;
}

// ---------------------- BLE helpers ----------------------
void sendJson(JsonDocument &d) {
  if (deviceConnected && pControlChar) {
    String s; serializeJson(d, s); s += '\n';
    pControlChar->setValue((uint8_t*)s.c_str(), s.length());
    pControlChar->notify();
  }
}
void newPairCode() {
  snprintf(pairCode, 7, "%06u", (unsigned)(esp_random() % 1000000));
  pairMode = true; pairUntil = millis() + 180000; pairFails = 0;
}
void dropTcp() {
  authed = false;
  scr = S_HOME;
}
void forgetPc() {
  prefs.remove("sec");
  paired = false;
  dropTcp();
  newPairCode();
  scr = S_PAIR;
}

// ---------------------- BLE callbacks ----------------------
void handleLine(const String &line);

class MyServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer* pServer) override {
    deviceConnected = true;
  }
  void onDisconnect(BLEServer* pServer) override {
    deviceConnected = false;
    authed = false;
    scr = S_HOME;
    pServer->getAdvertising()->start();
  }
};

portMUX_TYPE bleMutex = portMUX_INITIALIZER_UNLOCKED;
String bleRxAccumulator = "";
volatile bool bleLineReady = false;

class ControlCallbacks : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic *pCharacteristic) override {
    size_t len = pCharacteristic->getLength();
    uint8_t* data = pCharacteristic->getData();
    if (len > 0 && data != nullptr) {
      portENTER_CRITICAL(&bleMutex);
      for (size_t i = 0; i < len; i++) {
        char c = (char)data[i];
        if (c == '\n') {
          bleLineReady = true;
        } else {
          bleRxAccumulator += c;
        }
      }
      portEXIT_CRITICAL(&bleMutex);
    }
  }
};

void bleInit() {
  BLEDevice::init("PC_Controller_C3");
  pServer = BLEDevice::createServer();
  pServer->setCallbacks(new MyServerCallbacks());

  BLEService *pService = pServer->createService(SERVICE_UUID);

  pControlChar = pService->createCharacteristic(
      CONTROL_CHAR_UUID,
      BLECharacteristic::PROPERTY_READ |
      BLECharacteristic::PROPERTY_WRITE |
      BLECharacteristic::PROPERTY_WRITE_NR |
      BLECharacteristic::PROPERTY_NOTIFY |
      BLECharacteristic::PROPERTY_INDICATE);
  pControlChar->setCallbacks(new ControlCallbacks());
  pControlChar->addDescriptor(new BLE2902());

  pService->start();

  BLEAdvertising *pAdvertising = BLEDevice::getAdvertising();
  pAdvertising->addServiceUUID(SERVICE_UUID);
  pAdvertising->setScanResponse(true);
  pAdvertising->setMinPreferred(0x06);
  pAdvertising->setMinPreferred(0x12);
  BLEDevice::startAdvertising();
}

// ---------------------- Network polling (BLE) ----------------------
void blePoll() {
  if (!deviceConnected) {
    if (authed) dropTcp();
    return;
  }
  if (authed) {
    if (millis() - lastPing > 12000) { dropTcp(); toast("PC Offline"); return; }
    if (millis() - lastSt > 1000) {
      lastSt = millis();
      JsonDocument o;
      o["t"] = "st";
      o["dial_mode"] = dialMode;
      o["dial_val"] = dialVal;
      o["rssi"] = -50;
      o["battery"] = battPct;
      o["v_bat"] = battVolt;
      sendJson(o);
    }
  }
}

// Forward declaration
void handlePair(JsonDocument &d);

// ---------------------- Messaging ----------------------
void handleLine(const String &line) {
  JsonDocument d;
  if (deserializeJson(d, line)) return;
  const char *t = d["t"] | "";
  if (!strcmp(t, "hello")) {
    JsonDocument o;
    o["t"] = "hello";
    o["id"] = devId;
    o["fw"] = FW_VERSION;
    o["pair"] = pairMode ? 1 : 0;
    sendJson(o);
  } else if (!strcmp(t, "ch") && paired) {
    sessionN = String((const char *)(d["n"] | ""));
    if (sessionN.length() < 8) return;
    uint8_t r[16];
    esp_fill_random(r, 16);
    myCn = toHex(r, 16);
    JsonDocument o;
    o["t"] = "auth";
    o["h"] = hmacHex("dev" + sessionN);
    o["cn"] = myCn;
    sendJson(o);
  } else if (!strcmp(t, "ok") && paired && sessionN.length()) {
    if (hmacHex("pc" + myCn + sessionN) != String((const char *)(d["h"] | ""))) {
      authed = false;
      toast("PC auth failed");
      return;
    }
    authed = true;
    lastPing = millis();
    toast("PC Connected");
    scr = S_SHORT;
    long tm = d["time"] | 0L;
    tzOff = d["tz"] | tzOff;
    if (tm > 1700000000) {
      timeval tv = {tm, 0};
      settimeofday(&tv, NULL);
    }
  } else if (!strcmp(t, "pair")) {
    handlePair(d);
  } else if (!strcmp(t, "err")) {
    toast(d["m"] | "PC error", 4000);
  } else if (authed) {
    if (!strcmp(t, "cfg")) applyCfg(line, true);
    else if (!strcmp(t, "ping")) { lastPing = millis(); }
    else if (!strcmp(t, "dial_sync")) {
      strlcpy(dialMode, d["mode"] | "Volume", sizeof dialMode);
      dialVal = d["val"] | 50;
      strlcpy(dialTxt, d["txt"] | "", sizeof dialTxt);
      char tb[28];
      snprintf(tb, sizeof tb, "%s: %s", dialMode, dialTxt);
      toast(tb, 1800);
    } else if (!strcmp(t, "set_enc_div")) {
      int dv = d["div"] | 4;
      if (dv == 2 || dv == 4) {
        encDivisor = dv;
        prefs.putInt("encDiv", encDivisor);
        toast(encDivisor == 2 ? "Encoder: Half-step" : "Encoder: Full-step", 2000);
      }
    } else if (!strcmp(t, "ack") && pend.on && (uint32_t)(d["seq"] | 0) == pend.seq) {
      const char *s = d["s"] | "", *m = d["m"] | "";
      char b[28];
      if (!strcmp(s, "run")) {
        pend.t = millis();
        snprintf(b, sizeof b, "Running %s", m);
        toast(b, 25000);
      } else {
        pend.on = false;
        if (!strcmp(s, "done")) {
          toast(m[0] ? m : "Completed", 4000);
          int cx = d["cx"] | 0;
          if (cx > 0) {
            cancelUntil = millis() + cx * 1000UL;
            scr = S_CANCEL;
          }
        } else if (!strcmp(s, "part")) {
          snprintf(b, sizeof b, "Partial: %s", m);
          toast(b, 5000);
        } else {
          snprintf(b, sizeof b, "Failed: %s", m);
          toast(b, 5000);
        }
      }
    }
  }
}

// Pairing flow
void handlePair(JsonDocument &d) {
  if (!pairMode) return;
  String n = String((const char *)(d["n"] | ""));
  uint8_t e[32], m[32];
  if (n.length() < 8 || n.length() > 40 ||
      !fromHex(d["e"] | "", e, 32) ||
      !fromHex(d["m"] | "", m, 32)) return;
  uint8_t K[32];
  String kin = String(pairCode) + n;
  mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
             (const uint8_t *)kin.c_str(), kin.length(), K);
  uint8_t S[32], buf[80], mac[32];
  for (int i = 0; i < 32; i++) S[i] = e[i] ^ K[i];
  memcpy(buf, S, 32);
  memcpy(buf + 32, n.c_str(), n.length());
  mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                  K, 32, buf, 32 + n.length(), mac);
  if (!ctEq(mac, m, 32)) {
    if (++pairFails >= 3) {
      newPairCode();
      toast("Pair failed");
    }
    return;
  }
  memcpy(secret, S, 32);
  prefs.putBytes("sec", secret, 32);
  paired = true;
  pairMode = false;
  JsonDocument o;
  o["t"] = "paired";
  sendJson(o);
  toast("Paired!", 4000);
  scr = S_HOME;
}

// ---------------------- Commands (Shortcut Buttons) ----------------------
void sendCmd(int slot, bool confirmed) {
  if (!slots[slot].e) { toast("Disabled"); return; }
  if (!authed) { toast("PC Offline"); return; }
  if (pend.on && millis() - pend.t < 1000) { toast("Busy - wait for PC"); return; }
  uint32_t seq = ++seqCtr;
  JsonDocument d;
  d["t"] = "cmd";
  d["slot"] = slot;
  d["seq"] = seq;
  d["cf"] = confirmed ? 1 : 0;
  d["h"] = hmacHex(sessionN + ":" + seq + ":" + slot + ":" + (confirmed ? 1 : 0));
  sendJson(d);
  pend = {true, seq, slot, millis()};
  toast("Command Sent", 20000);
}
void sendCancel() {
  uint32_t seq = ++seqCtr;
  JsonDocument d;
  d["t"] = "cancel";
  d["seq"] = seq;
  d["h"] = hmacHex(sessionN + ":" + seq + ":cancel");
  sendJson(d);
  cancelUntil = 0;
  scr = S_SHORT;
  toast("Cancel sent");
}
void trigger(int slot) {
  if (slots[slot].c && slots[slot].e && authed && !pend.on) {
    confirmSlot = slot;
    confirmUntil = millis() + 8000;
    scr = S_CONFIRM;
    return;
  }
  sendCmd(slot, false);
}

// ---------------------- Buttons (5-button pad untouched) ----------------------
int pollButtons(Ev &ev) {
  static bool stable[5] = {1,1,1,1,1}, last[5] = {1,1,1,1,1}, fired[5];
  static uint32_t chg[5], dn[5];
  uint32_t now = millis();
  for (int i = 0; i < 5; i++) {
    bool r = digitalRead(PIN_BTN[i]);
    if (r != last[i]) { last[i] = r; chg[i] = now; }
    if (now - chg[i] > 25 && r != stable[i]) {
      stable[i] = r;
      if (!r) { dn[i] = now; fired[i] = false; if (i) { ev = E_SHORT; return i; } }
      else if (i == 0 && !fired[0]) { ev = E_SHORT; return 0; }
    }
    if (i == 0 && !stable[0] && !fired[0] && now - dn[0] > 700) {
      fired[0] = true; ev = E_LONG; return 0;
    }
  }
  ev = E_NONE; return -1;
}
// ---------------------- Game Mode Helper ----------------------
void sendGameDir(const char *dir, const char *act) {
  if (deviceConnected && pControlChar) {
    JsonDocument d;
    d["t"] = "game";
    d["d"] = dir;
    d["a"] = act;
    sendJson(d);
  }
}

void gamePoll() {
  if (scr != S_GAME) return;
  static bool prevDown[5] = {false, false, false, false, false};
  static uint32_t lastChg[5] = {0, 0, 0, 0, 0};
  uint32_t now = millis();
  const char *dirs[5] = {"", "up", "right", "down", "left"};

  for (int i = 1; i <= 4; i++) {
    bool raw = (digitalRead(PIN_BTN[i]) == LOW);
    if (raw != prevDown[i] && (now - lastChg[i] > 20)) {
      prevDown[i] = raw;
      lastChg[i] = now;
      sendGameDir(dirs[i], raw ? "down" : "up");
    }
  }
}

void select(int idx) {
  if (idx == 0) scr = S_SHORT;
  else if (idx == 1) scr = S_GAME;
  else if (idx == 2) scr = S_DIAL;
  else if (idx == 3) scr = S_STATUS;
  else if (idx == 4) { scr = S_SET; setIdx = 0; }
  else scr = S_ABOUT;
}
void onButton(int b, Ev ev) {
  switch (scr) {
    case S_HOME: if (b == 0) { scr = S_MENU; menuIdx = 0; } break;
    case S_MENU:
      if (b == 4) menuIdx = (menuIdx + MENU_COUNT - 1) % MENU_COUNT;      // Left button: previous
      else if (b == 2) menuIdx = (menuIdx + 1) % MENU_COUNT;              // Right button: next
      else if (b == 1) menuIdx = (menuIdx + MENU_COUNT - 1) % MENU_COUNT; // Top button: previous
      else if (b == 3) menuIdx = (menuIdx + 1) % MENU_COUNT;              // Bottom button: next
      else if (b == 0 && ev == E_SHORT) select(menuIdx);                  // Centre button: OK / Select
      else if (b == 0 && ev == E_LONG) scr = S_HOME;                      // Centre long press: Home
      break;
    case S_GAME:
      if (b == 0) {
        if (ev == E_SHORT) {
          sendGameDir("ok", "press");
          toast("OK", 600);
        } else if (ev == E_LONG) {
          sendGameDir("all", "up");
          scr = S_MENU;
        }
      }
      break;
    case S_SHORT:
      if (b == 0) scr = (ev == E_LONG) ? S_HOME : S_MENU;
      else trigger(b - 1);
      break;
    case S_CONFIRM:
      if (b == 0 && ev == E_SHORT) { scr = S_SHORT; sendCmd(confirmSlot, true); }
      else { scr = S_SHORT; toast("Cancelled"); }
      break;
    case S_CANCEL: if (b == 0) sendCancel(); break;
    case S_DIAL:
      if (b == 0 || b == 4) scr = S_MENU;
      break;
    case S_SET:
      if (b == 1) setIdx = (setIdx + 4) % 5;
      else if (b == 3) setIdx = (setIdx + 1) % 5;
      else if (b == 4) scr = S_MENU;
      else if (b == 0 || b == 2) {
        if (setIdx == 0) { newPairCode(); scr = S_PAIR; }
        else if (setIdx == 1) forgetPc();
        else if (setIdx == 2) {
          contrast = contrast < 100 ? 120 :
                       (contrast < 200 ? 255 : 40);
          oled.setContrast(contrast);
          prefs.putUChar("ctr", contrast);
        }
        else if (setIdx == 3) ESP.restart();
        else scr = S_MENU;
      }
      break;
    case S_PAIR: if (b == 0 || b == 4) { if (paired) pairMode = false; scr = S_MENU; } break;
    default: scr = S_MENU; break;
  }
}

// ---------------------- Drawing ----------------------
void ctr(const char *s, int y) {
  oled.drawStr((128 - oled.getStrWidth(s)) / 2, y, s);
}
String timeStr() {
  time_t t = time(nullptr);
  if (t < 1700000000) return "--:--";
  t += tzOff;
  struct tm m;
  gmtime_r(&t, &m);
  char b[8];
  snprintf(b, 8, "%02d:%02d", m.tm_hour, m.tm_min);
  return b;
}
void header(const char *title) {
  oled.setFont(u8g2_font_6x10_tf);
  oled.drawStr(0, 9, title);

  const char *r = authed ? "PC OK" : (deviceConnected ? "PC --" : "No BLE");
  int rW = oled.getStrWidth(r);
  oled.drawStr(128 - rW, 9, r);

  // Battery percentage number and icon before status indicator
  char bp[8];
  snprintf(bp, sizeof bp, "%d%%", battPct);
  int bpW = oled.getStrWidth(bp);

  // Icon is 10px wide, 2px space, percentage text bpW, 3px space before r
  int iconX = 128 - rW - 3 - 10;
  int bpX = iconX - 2 - bpW;

  if (bpX > oled.getStrWidth(title) + 2) {
    oled.drawStr(bpX, 9, bp);
    oled.drawFrame(iconX, 3, 10, 6);
    oled.drawBox(iconX + 10, 5, 1, 2);
    int fillW = constrain((battPct * 6) / 100, (battPct > 3 ? 1 : 0), 6);
    if (fillW > 0) oled.drawBox(iconX + 2, 4, fillW, 4);
  } else {
    // If title is wider, still draw percentage number
    int minBpX = 128 - rW - 2 - bpW;
    if (minBpX > oled.getStrWidth(title)) {
      oled.drawStr(minBpX, 9, bp);
    }
  }
  oled.drawHLine(0, 11, 128);
}
void drawList(const char *title, const char **items, int n, int sel) {
  header(title);
  for (int i = 0; i < n; i++) {
    int y = 21 + 10 * i;
    char b[26];
    strlcpy(b, items[i], sizeof b);
    if (title[0] == 'S' && title[1] == 'E' && i == 2)
      snprintf(b, sizeof b, "Brightness %d%%", contrast * 100 / 255);
    if (i == sel) { oled.drawBox(0, y - 9, 128, 11); oled.setDrawColor(0); }
    oled.drawStr(3, y, b);
    oled.setDrawColor(1);
  }
}
void drawHome() {
  oled.setFont(u8g2_font_helvB12_tf);
  oled.drawStr(0, 13, timeStr().c_str());
  oled.setFont(u8g2_font_6x10_tf);

  // Top right: Battery % and icon
  char bp[16];
  snprintf(bp, sizeof bp, "%d%%", battPct);
  int bpW = oled.getStrWidth(bp);
  int batX = 128 - bpW - 13;
  oled.drawFrame(batX, 4, 10, 6);
  oled.drawBox(batX + 10, 6, 1, 2);
  int fillW = constrain((battPct * 6) / 100, (battPct > 3 ? 1 : 0), 6);
  if (fillW > 0) oled.drawBox(batX + 2, 5, fillW, 4);
  oled.drawStr(batX + 13, 10, bp);

  char b[32];
  snprintf(b, sizeof b, "PC:   %s",
           authed ? "Online" :
           (pairMode ? "Pairing" :
            (deviceConnected ? "Handshake" : "Offline")));
  oled.drawStr(0, 27, b);
  snprintf(b, sizeof b, "Dial: %s %s", dialMode, dialTxt);
  oled.drawStr(0, 39, b);
  snprintf(b, sizeof b, "Batt: %d%% (%.2fV)", battPct, battVolt);
  oled.drawStr(0, 51, b);
  if (millis() < toastUntil) oled.drawStr(0, 63, toastTxt);
  else oled.drawStr(0, 63, "Centre: Menu");
}
void drawShort() {
  header("SHORTCUTS");
  const char *L[4];
  for (int i = 0; i < 4; i++) L[i] = slots[i].e ? slots[i].l : "(off)";
  ctr(L[0], 24);
  oled.drawStr(0, 38, L[3]);
  oled.drawStr(128 - oled.getStrWidth(L[1]), 38, L[1]);
  ctr("[MENU]", 38);
  ctr(L[2], 52);
  oled.drawHLine(0, 54, 128);
  if (millis() < toastUntil) oled.drawStr(0, 63, toastTxt);
  else oled.drawStr(0, 63, "C:Menu  hold:Home");
}
void drawDial() {
  header("DIAL");
  char b[32];
  snprintf(b, sizeof b, "Mode: %s", dialMode);
  oled.drawStr(0, 23, b);
  oled.drawFrame(0, 27, 128, 8);
  int barW = constrain((126 * dialVal) / 100, 0, 126);
  oled.drawBox(1, 28, barW, 6);
  snprintf(b, sizeof b, "Value: %s", dialTxt);
  oled.drawStr(0, 47, b);
  if (millis() < toastUntil) oled.drawStr(0, 63, toastTxt);
  else oled.drawStr(0, 63, "Turn: Adj  Push: Act");
}
void drawStatus() {
  header("STATUS");
  char b[32];
  oled.drawStr(0, 22, "Type: BLE GATT");
  snprintf(b, sizeof b, "Status: %s",
           deviceConnected ? "Connected" : "Advertising");
  oled.drawStr(0, 33, b);
  snprintf(b, sizeof b, "ID: %s", devId);
  oled.drawStr(0, 44, b);
  snprintf(b, sizeof b, "Battery: %d%% (%.2fV)", battPct, battVolt);
  oled.drawStr(0, 55, b);
}
void drawFrameScreens() {
  char b[32];
  if (scr == S_CONFIRM) {
    header("CONFIRM");
    ctr(slots[confirmSlot].n, 28);
    ctr("Are you sure?", 42);
    oled.drawStr(0, 63, "C=Yes   other=No");
    if (millis() > confirmUntil) { scr = S_SHORT; toast("Cancelled"); }
  } else if (scr == S_CANCEL) {
    long left = ((long)cancelUntil - (long)millis()) / 1000 + 1;
    header("SHUTTING DOWN");
    snprintf(b, sizeof b, "PC acts in %lds", left < 0 ? 0 : left);
    ctr(b, 32);
    oled.drawStr(0, 63, "Centre = CANCEL");
    if (millis() > cancelUntil) {
      scr = S_HOME;
      toast("PC going offline", 5000);
    }
  } else if (scr == S_PAIR) {
    header("PAIRING");
    oled.setFont(u8g2_font_helvB14_tf);
    ctr(pairCode, 36);
    oled.setFont(u8g2_font_6x10_tf);
    ctr("Type this code in the", 48);
    ctr("PC app > Pairing", 60);
  } else if (scr == S_ABOUT) {
    header("ABOUT");
    oled.drawStr(0, 24, "PC Controller C3");
    oled.drawStr(0, 35, "FW " FW_VERSION);
    snprintf(b, sizeof b, "ID %s", devId);
    oled.drawStr(0, 46, b);
    oled.drawStr(0, 57, "BLE GATT + EC11 Dial");
  }
}
void drawMenu() {
  char hbuf[16];
  snprintf(hbuf, sizeof hbuf, "MENU  %d/%d", menuIdx + 1, MENU_COUNT);
  header(hbuf);

  // Left arrow indicator triangle
  oled.drawTriangle(4, 31, 10, 25, 10, 37);

  // Right arrow indicator triangle
  oled.drawTriangle(124, 31, 118, 25, 118, 37);

  // Centered 24x24 bitmap logo
  const unsigned char *icons[MENU_COUNT] = {
    MENU_ICON_SHORT,
    MENU_ICON_GAME,
    MENU_ICON_DIAL,
    MENU_ICON_CONN,
    MENU_ICON_SET,
    MENU_ICON_ABOUT
  };
  oled.drawXBMP(52, 14, 24, 24, icons[menuIdx]);

  // Menu option name centered below logo
  oled.setFont(u8g2_font_6x10_tf);
  ctr(MENU[menuIdx], 49);

  // Divider line & navigation footer
  oled.drawHLine(0, 52, 128);
  if (millis() < toastUntil) {
    oled.drawStr(0, 63, toastTxt);
  } else {
    oled.drawStr(0, 63, "< L/R >  OK:Select");
  }
}

void drawGame() {
  header("GAME MODE");

  bool upDown = (digitalRead(PIN_BTN[1]) == LOW);
  bool rightDown = (digitalRead(PIN_BTN[2]) == LOW);
  bool downDown = (digitalRead(PIN_BTN[3]) == LOW);
  bool leftDown = (digitalRead(PIN_BTN[4]) == LOW);

  oled.setFont(u8g2_font_6x10_tf);

  // UP
  if (upDown) {
    oled.drawBox(54, 15, 20, 11);
    oled.setDrawColor(0);
    oled.drawStr(61, 24, "^");
    oled.setDrawColor(1);
  } else {
    oled.drawFrame(54, 15, 20, 11);
    oled.drawStr(61, 24, "^");
  }

  // DOWN
  if (downDown) {
    oled.drawBox(54, 39, 20, 11);
    oled.setDrawColor(0);
    oled.drawStr(61, 48, "v");
    oled.setDrawColor(1);
  } else {
    oled.drawFrame(54, 39, 20, 11);
    oled.drawStr(61, 48, "v");
  }

  // LEFT
  if (leftDown) {
    oled.drawBox(30, 27, 20, 11);
    oled.setDrawColor(0);
    oled.drawStr(36, 36, "<");
    oled.setDrawColor(1);
  } else {
    oled.drawFrame(30, 27, 20, 11);
    oled.drawStr(36, 36, "<");
  }

  // RIGHT
  if (rightDown) {
    oled.drawBox(78, 27, 20, 11);
    oled.setDrawColor(0);
    oled.drawStr(84, 36, ">");
    oled.setDrawColor(1);
  } else {
    oled.drawFrame(78, 27, 20, 11);
    oled.drawStr(84, 36, ">");
  }

  // Center indicator (OK)
  bool okDown = (digitalRead(PIN_BTN[0]) == LOW);
  if (okDown) {
    oled.drawBox(54, 27, 20, 11);
    oled.setDrawColor(0);
    oled.drawStr(58, 36, "OK");
    oled.setDrawColor(1);
  } else {
    oled.drawFrame(54, 27, 20, 11);
    oled.drawStr(58, 36, "OK");
  }

  // Footer
  oled.drawHLine(0, 53, 128);
  if (millis() < toastUntil) oled.drawStr(0, 63, toastTxt);
  else oled.drawStr(0, 63, "C:OK  Hold C:Exit");
}

void draw() {
  oled.clearBuffer();
  oled.setFont(u8g2_font_6x10_tf);
  switch (scr) {
    case S_HOME: drawHome(); break;
    case S_MENU: drawMenu(); break;
    case S_SHORT: drawShort(); break;
    case S_GAME: drawGame(); break;
    case S_DIAL: drawDial(); break;
    case S_STATUS: drawStatus(); break;
    case S_SET: drawList("SETTINGS", SETM, 5, setIdx); break;
    default: drawFrameScreens(); break;
  }
  oled.sendBuffer();
}

// ---------------------- Serial provisioning ----------------------
void serialPoll() {
  while (Serial.available()) {
    Serial.read();
  }
}

// ---------------------- Arduino setup/loop ----------------------
void setup() {
  Serial.begin(115200);
  for (int i = 0; i < 5; i++) pinMode(PIN_BTN[i], INPUT_PULLUP);
  Wire.setPins(PIN_SDA, PIN_SCL);
  Wire.begin();
  oled.begin();
  oled.setBusClock(400000);
  prefs.begin("pcc", false);
  contrast = prefs.getUChar("ctr", 120);
  oled.setContrast(contrast);
  uint64_t mac = ESP.getEfuseMac();
  snprintf(devId, sizeof devId, "%012llx", (unsigned long long)mac);
  paired = prefs.getBytesLength("sec") == 32;
  if (paired) prefs.getBytes("sec", secret, 32);
  applyCfg(prefs.getString("cfg", ""), false);
  if (!paired) { newPairCode(); scr = S_PAIR; }
  
  dialInit();

  if (BATTERY_PIN >= 0) {
    pinMode(BATTERY_PIN, INPUT);
    analogSetPinAttenuation(BATTERY_PIN, ADC_11db);
  }
  readBattery();

  oled.clearBuffer();
  oled.setFont(u8g2_font_6x10_tf);
  ctr("PC Controller", 30);
  ctr("starting...", 44);
  oled.sendBuffer();
  bleInit();
  Serial.printf("PC Controller %s  id=%s\n", FW_VERSION, devId);
}

void loop() {
  serialPoll();
  blePoll();
  gamePoll();
  readBattery();

  // Read EC11 encoder ticks - ALWAYS acts as PC Dial Controller in all modes
  int8_t d = 0;
  portENTER_CRITICAL(&encMutex);
  d = encDelta;
  encDelta = 0;
  portEXIT_CRITICAL(&encMutex);
  if (d != 0 && (authed || deviceConnected)) {
    JsonDocument o;
    o["t"] = "rot";
    o["d"] = d > 0 ? 1 : -1;
    o["steps"] = abs(d);
    sendJson(o);
  }

  // Read EC11 knob button - ALWAYS acts as PC Dial Controller in all modes
  int kev = pollKnobButton();
  if (kev == K_SHORT && (authed || deviceConnected)) {
    JsonDocument o;
    o["t"] = "knob";
    o["ev"] = "click";
    sendJson(o);
  } else if (kev == K_LONG && (authed || deviceConnected)) {
    JsonDocument o;
    o["t"] = "knob";
    o["ev"] = "long";
    sendJson(o);
  }

  // Process incoming BLE messages
  bool haveLine = false;
  String lineMsg = "";
  portENTER_CRITICAL(&bleMutex);
  if (bleLineReady) {
    lineMsg = bleRxAccumulator;
    bleRxAccumulator = "";
    bleLineReady = false;
    haveLine = true;
  }
  portEXIT_CRITICAL(&bleMutex);

  if (haveLine) {
    Serial.print("BLE RX: ");
    Serial.println(lineMsg);
    handleLine(lineMsg);
  }

  // Poll 5 physical shortcut buttons (Top, Right, Bottom, Left, Centre)
  Ev ev;
  int b = pollButtons(ev);
  if (b >= 0) onButton(b, ev);

  if (pend.on && millis() - pend.t > 25000) {
    pend.on = false;
    toast("No reply from PC", 5000);
  }
  if (pairMode && millis() > pairUntil) {
    if (paired) pairMode = false;
    else newPairCode();
  }
  static uint32_t lastDraw = 0;
  if (millis() - lastDraw > 120) {
    lastDraw = millis();
    draw();
  }
  delay(1);
}