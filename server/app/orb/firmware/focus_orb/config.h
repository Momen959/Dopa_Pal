// Focus Orb firmware configuration: pin map, timings, feature flags.
// The same map is a wire table in orb/README.md. Keep the two in sync.
#pragma once

#define ORB_FW_VERSION "0.2.0"

// ---------------------------------------------------------------- microphone
// INMP441, I2S receive, L/R tied to GND, VDD 3.3 V.
#define PIN_MIC_SCK 4
#define PIN_MIC_WS  5
#define PIN_MIC_SD  6

// ---------------------------------------------------------------------- RFID
// MFRC522 on SPI, 3.3 V only. IRQ unused.
#define PIN_RFID_SDA  10
#define PIN_RFID_SCK  12
#define PIN_RFID_MOSI 11
#define PIN_RFID_MISO 13
#define PIN_RFID_RST  9

// ----------------------------------------------------------------------- PIR
// HC-SR501 OUT, module VCC 5 V.
#define PIN_PIR 7

// ------------------------------------------------------------------- buttons
// Seven push buttons to GND, internal pull-ups (active LOW).
// 39..42 are the ESP32-S3 JTAG pins; using them as plain inputs is fine here.
#define PIN_BTN_UP    39
#define PIN_BTN_DOWN  38
#define PIN_BTN_LEFT  40
#define PIN_BTN_RIGHT 41
#define PIN_BTN_OK    42
#define PIN_BTN_MENU  1
#define PIN_BTN_BACK  2

// --------------------------------------------------------------------- motor
// 1027 vibration motor through a PN2222 (1k base, flyback diode).
#define PIN_MOTOR 18

// --------------------------------------------------------------------- OLED
// SSD1306 0.96" 128x64 over I2C, address 0x3C, 3.3 V.
#define PIN_OLED_SDA 15
#define PIN_OLED_SCL 16
#define ORB_OLED_ADDR 0x3C
#define ORB_OLED_WIDTH 128
#define ORB_OLED_HEIGHT 64

// ------------------------------------------------------------------- buzzer
// One pin, module of unknown type: passive buzzers need a square wave, active
// buzzers need DC. buzzer.cpp is the only place that knows the difference.
#define PIN_BUZZER 17
#define ORB_BUZZER_LEDC_CHANNEL 0
#define ORB_BUZZER_PASSIVE_FREQ 2700
#define ORB_BUZZER_DUAL_DUTY 680   // ~66% duty 10-bit PWM: sings on passive piezo & energizes active buzzers
// 1 = drive the pin as plain DC (use if the module turns out to be active and
// does not respond to the square wave). 0 = square wave via LEDC (dual default).
#define ORB_BUZZER_ACTIVE_DRIVE 0

// ------------------------------------------------------------- feature flags
#define ORB_ENABLE_RFID    1
#define ORB_ENABLE_DISPLAY 1
#define ORB_ENABLE_BUZZER  1
#define ORB_ENABLE_MOTOR   1
#define ORB_ENABLE_WIFI    1
// Gate audio streaming on voice activity: idle between utterances, stream 8 kHz
// PCM16 chunks only while speech is active, endpoint on trailing silence.
#define ORB_STREAM_AUDIO   1

// -------------------------------------------------------------------- timings
#define ORB_SERIAL_BAUD 115200

#define BTN_DEBOUNCE_MS   25
#define BTN_LONGPRESS_MS  700

#define PIR_HOLD_MS       5000

#define RFID_SAME_TAG_MS  2000

#define MIC_SAMPLE_RATE         16000
#define VOICE_STREAM_RATE       8000
#define MIC_DMA_BUF_COUNT       8
#define MIC_DMA_BUF_LEN         256
#define VAD_START_RMS           900.0f   // 16-bit scale; tune on the bench
#define VAD_STOP_RMS            500.0f
#define VAD_MIN_SPEECH_MS       220
#define VAD_HANGOVER_MS         450
#define VOICE_PRE_ROLL_MS       240
#define VOICE_MAX_UTTERANCE_MS  2500
#define VOICE_CHUNK_SAMPLES     160      // 160 int16 samples = 320B raw -> 428B base64
#define VOICE_TX_PACE_MS        48

#define ORB_DEFAULT_STEP_MINUTES 25
#define ORB_MORE_TIME_MINUTES    5
#define ORB_MAX_STEPS            8
#define ORB_STEP_DONE_DWELL_MS   2500   // how long "STEP DONE" stays up
#define ORB_PRESENCE_GRACE_MS    120000 // no PIR for this long auto-pauses
#define ORB_NUDGE_AFTER_MS       480000 // no voice during focus -> nudge
#define HEARTBEAT_MS             5000

// WiFi and bridge address live in secrets.h, which is gitignored. Copy
// secrets.example.h to secrets.h and fill it in.
#if __has_include("secrets.h")
#include "secrets.h"
#else
#define ORB_WIFI_SSID "change-me"
#define ORB_WIFI_PASS "change-me"
#define ORB_BRIDGE_HOST "192.168.1.50"
#define ORB_BRIDGE_PORT 8787
#endif
