# Focus Orb: Software & Hardware Companion

The Focus Orb is an ESP32-S3 N16R8 desk device for DopaPal. It reads seven push-buttons, voice activity and VAD-gated speech chunks from an INMP441 I2S microphone, HC-SR501 PIR presence, and MFRC522 RFID tags, runs one session state machine (`idle`, `focusing`, `paused`, `step_complete`, `session_complete`, `error`), drives a `128x64` SSD1306 OLED (masked cleanly to a central circular viewport), plays distinct cues through a single GPIO17 buzzer driver, pulses a PN2222-switched vibration motor on GPIO18, and exchanges newline-delimited JSON over both USB Serial (`COM` CH343 UART) and WiFi TCP.

Everything integrates **additively** into the existing DopaPal server and Electron/React client with zero module restructuring or breaking renames.

## 1. Wire-to-Pin Table (Locked Hardware Pinout)

Wire according to this table before flashing. Nothing in `config.h` needs editing once wired (only optional WiFi credentials in `secrets.h`).

| Component | Module Pin | ESP32-S3 Pin | Notes |
| --- | --- | --- | --- |
| **INMP441 Microphone** | `VDD` | `3V3` | 3.3 V only |
| | `GND` | `GND` | |
| | `L/R` | `GND` | Selects left channel (`I2S_CHANNEL_FMT_ONLY_LEFT`) |
| | `SCK` | `GPIO4` | Legacy I2S bit clock (`driver/i2s.h`) |
| | `WS` | `GPIO5` | Legacy I2S word select |
| | `SD` | `GPIO6` | Legacy I2S serial data in |
| **MFRC522 RFID** | `3.3V` | `3V3` | **3.3 V only** (5 V destroys the board) |
| | `GND` | `GND` | |
| | `SDA (SS)` | `GPIO10` | SPI chip select |
| | `SCK` | `GPIO12` | SPI clock |
| | `MOSI` | `GPIO11` | SPI MOSI |
| | `MISO` | `GPIO13` | SPI MISO |
| | `RST` | `GPIO9` | Hardware reset |
| | `IRQ` | Not connected | Unused |
| **HC-SR501 PIR** | `VCC` | `5V` | Needs 5 V supply |
| | `GND` | `GND` | |
| | `OUT` | `GPIO7` | 3.3 V digital logic out |
| **Button Up** | Leg 1 / Leg 2 | `GPIO39` / `GND` | Internal `INPUT_PULLUP`, active LOW |
| **Button Down** | Leg 1 / Leg 2 | `GPIO38` / `GND` | Internal `INPUT_PULLUP`, active LOW |
| **Button Left** | Leg 1 / Leg 2 | `GPIO40` / `GND` | Internal `INPUT_PULLUP`, active LOW |
| **Button Right** | Leg 1 / Leg 2 | `GPIO41` / `GND` | Internal `INPUT_PULLUP`, active LOW |
| **Button OK** | Leg 1 / Leg 2 | `GPIO42` / `GND` | Internal `INPUT_PULLUP`, active LOW |
| **Button Menu** | Leg 1 / Leg 2 | `GPIO1` / `GND` | Internal `INPUT_PULLUP`, active LOW |
| **Button Back** | Leg 1 / Leg 2 | `GPIO2` / `GND` | Internal `INPUT_PULLUP`, active LOW |
| **OLED SSD1306 0.96"** | `VCC` | `3V3` | I2C address `0x3C` |
| | `GND` | `GND` | |
| | `SDA` | `GPIO15` | Hardware I2C SDA |
| | `SCL` | `GPIO16` | Hardware I2C SCL |
| **Buzzer** | `+` | `GPIO17` | Single `buzzerTone()` drives passive & active |
| | `-` | `GND` | |
| **Vibration Motor** | `+` | `3V3` | Driven via transistor, never directly from GPIO |
| | `-` | `PN2222 Collector` | |
| **PN2222 Transistor** | `Base` | `GPIO18` via `1 kOhm` | 1 kOhm resistor in series with Base |
| | `Emitter` | `GND` | |
| | `Collector` | `Motor -` | |
| **Flyback Diode (1N4001)** | `Anode` (no stripe) | `Motor -` | Across motor terminals |
| | `Cathode` (stripe) | `Motor +` (`3V3`) | Across motor terminals |

Pins intentionally avoided: `0`, `3`, `45`, `46` (strapping/input-only), `19`, `20` (native USB OTG), `43`, `44` (UART0 -> `COM` CH343), `26`–`37` (Octal Flash / OPI PSRAM on N16R8).

### Buzzer Compatibility (Passive and Active Behind One Function)

All alerts route through one function (`buzzerTone()` / `buzzerPlayCue()` in `buzzer.cpp` driving `GPIO17`):
- By default (`ORB_BUZZER_ACTIVE_DRIVE = 0`), `GPIO17` emits an LEDC square wave (`ORB_BUZZER_DUAL_DUTY = 680/1024` at cue frequency), which plays clean pitches on a passive piezo and also energizes an active buzzer.
- If the borrowed buzzer is an active DC module and prefers plain DC ON/OFF, either set `ORB_BUZZER_ACTIVE_DRIVE` to `1` in `config.h`, or toggle it live at runtime over Serial/TCP without reflashing by sending:
  `{"v":1,"type":"buzzer_mode","active":true}`

---

## 2. Repository Architecture & Layout

```text
dopapal_system/
├── scripts/
│   └── orb_serial_bridge.py           # Repo-root wrapper (--port COM3)
└── server/
    ├── scripts/
    │   └── orb_serial_bridge.py       # Primary USB Serial Bridge CLI with live logs
    └── app/
        ├── core/config.py             # ORB_SERIAL_PORT / ORB_SERIAL_BAUD (off by default)
        ├── services/
        │   ├── orb_service.py         # Additive pause/resume/end, 7-button & 8-command handlers
        │   └── orb_serial_service.py  # Optional FastAPI background serial listener
        ├── api/v1/orb.py              # REST /orb/session/{pause,resume,end}, /orb/voice-command & WS
        └── orb/
            ├── README.md              # This guide (Wire Table in Section 1)
            ├── bridge/
            │   ├── orb_bridge/        # Protocol, VAD WAV upsampler/STT, DopapalClient, Serial/TCP transports
            │   ├── tags.example.json  # Example RFID UID -> profile mapping
            │   └── tests/             # 38 bridge unit tests
            └── firmware/focus_orb/
                ├── focus_orb.ino      # Main loop, button mapping, bridge JSON command handler
                ├── config.h           # Locked pin map & VAD/buzzer/timing settings
                ├── secrets.example.h  # Copy to secrets.h (gitignored) for optional WiFi
                ├── session.h/.cpp     # State machine (idle/focusing/paused/step_complete/session_complete/error)
                ├── display_ssd1306.*  # 128x64 OLED UI with r=31 circular viewport mask + M/P/R icons
                ├── buzzer.h/.cpp      # Unified single-function active/passive cue patterns
                ├── voice.h/.cpp       # Legacy driver/i2s.h INMP441 capture + VAD-gated 8 kHz PCM16 stream
                ├── buttons.h/.cpp     # Debounced short/long press for all 7 GPIOs
                ├── pir.h/.cpp         # Presence detection with hold time
                ├── rfid.h/.cpp        # MFRC522 SPI UID polling
                ├── orb_events.h/.cpp  # JSON lines emitter across Serial & TCP
                └── serial_link, net_link
```

---

## 3. Build & Flash (`ESP32-S3 N16R8`, Core `2.0.17`)

- **Core:** Espressif `esp32:esp32` **`2.0.17`** (uses legacy `#include <driver/i2s.h>` and `ledcSetup`/`ledcAttachPin`; Core `3.x` is not supported).
- **USB Port:** Connect and flash via the USB-C port labeled **`COM`** (the onboard CH343 UART bridge on UART0). Keep **`USB CDC On Boot: Disabled`** (`CDCOnBoot=default`) so `Serial` transmits directly to the **`COM`** port at `115200` baud.

Board settings in Arduino IDE 2.3.10:

| Setting | Value |
| --- | --- |
| Board | `ESP32S3 Dev Module` |
| USB CDC On Boot | **`Disabled`** (`CDCOnBoot=default` -> `Serial` on `COM` CH343 UART) |
| Flash Size | `16MB (128Mb)` |
| PSRAM | `OPI PSRAM` |
| Partition Scheme | `Default 4MB with spiffs` |
| Upload Speed | `921600` |

Libraries required: `MFRC522` (`1.4.12`), `Adafruit SSD1306` (`2.5.18`), `Adafruit GFX Library` (`2.0.1`), `Adafruit BusIO` (`1.17.4`).

CLI compile command verified locally:

```powershell
arduino-cli compile --warnings all `
  --fqbn "esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=default,CDCOnBoot=default" `
  server/app/orb/firmware/focus_orb
```

Observed output:
- `Sketch uses 765393 bytes (58%) of program storage space. Maximum is 1310720 bytes.`
- `Global variables use 92436 bytes (28%) of dynamic memory, leaving 235244 bytes for local variables.`

---

## 4. Running the Laptop Bridge

Start DopaPal's backend server (and optionally Electron client):

```powershell
uv run --project server uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### Primary Path: USB Serial Script (`scripts/orb_serial_bridge.py`)

```powershell
uv run --project server python scripts/orb_serial_bridge.py --port COM3
```

Useful flags:
- `--list-ports` — prints all detected Windows COM ports
- `--baud 115200` — matches `ORB_SERIAL_BAUD`
- `--api http://127.0.0.1:8000/api/v1` — target DopaPal API
- `--tags server/app/orb/bridge/tags.example.json` — UID-to-profile mapping
- `--ingest-unmatched` — forwards non-command spoken phrases to `POST /api/v1/orb/voice`

### Optional: FastAPI Auto-Attach (`ORB_SERIAL_PORT`)

Set `ORB_SERIAL_PORT=COM3` (and optional `ORB_SERIAL_BAUD=115200`) in `.env` or environment variables before launching Uvicorn. It is **empty/disabled by default**, and if the specified COM port is absent or unplugged, FastAPI logs a warning and continues booting normally.

### Bridge -> DopaPal API Action Mapping

Every hardware event updates both the focus/task routes and `/api/v1/orb/*` so the Desktop/Electron UI (`FocusOrbPanel` & `/ws/1`) stays synchronized:

| Hardware / Voice Trigger | DopaPal Backend Action |
| --- | --- |
| Boot / OK idle with no plan | `GET /bubble/next` -> sends `session_plan` to ESP32 OLED |
| State -> `focusing` (start / resume / next) | `POST /focus-mode/toggle` (`true`) + `POST /orb/session/start` (with `sub_block_id`) or `/resume` |
| State -> `paused` (OK while focusing / away) | `POST /focus-mode/toggle` (`false`) + `POST /orb/session/pause` |
| State -> `step_complete` (Left / `done`) | `POST /sub-blocks/{id}/complete` + `POST /orb/session/sync` (`arcade_payout`) + sends next step hint |
| State -> `session_complete` (Menu / Long OK / `end`) | `POST /focus-mode/toggle` (`false`) + `POST /orb/session/end` |
| Event `more_time` (Up / `"more time"`) | `PATCH /sub-blocks/{id}` (`+5 min`) + `POST /orb/session/extend` |
| Event `help_requested` (Down / `"help"`) | `POST /orb/session/stuck` / `/orb/session/help` (3-step split + spoken tip, fallback `/bubble/summary`) |
| Event `time_up` | `POST /orb/session/overtime` |
| `motion` (`start` / `end`) | `POST /orb/presence` |
| `tag` `<uid>` | `POST /orb/rfid-scan` + loads RFID profile plan or verifies Leave-Home item |
| Voice utterance (`voice` -> `voice_audio` -> `voice` `stop`) | Upsampled to 16 kHz WAV -> STT (EN/AR) -> `match_command` -> sends `voice_command` |

---

## 5. Controls, OLED Screens & Sound Cues

### 7-Button Map

| Button | GPIO | Action |
| --- | --- | --- |
| `OK` (short) | `42` | Idle/done -> Start; Focusing -> Pause; Paused -> Resume |
| `OK` (long `>= 700 ms`) | `42` | End session |
| `Left` | `40` | Complete current step (`done`) |
| `Right` | `41` | Next step (`next`) |
| `Up` | `39` | Add 5 minutes (`more_time`) |
| `Down` | `38` | Request help / I'm Stuck split (`help`) |
| `Menu` | `1` | End session (`end`) |
| `Back` | `2` | Return from complete screen to `idle` |

### Display UI (`128x64` SSD1306 + Round Mask)

- Content renders inside an inscribed circular bezel centered at `(64, 32)` with `r = 31` (`applyRoundMask()` blacks out exterior pixels and outlines the circle cleanly for future round-panel swaps).
- Distinct views for `idle`, `focusing` (step counter, scrolling task title, `MM:SS`, progress bar), `paused` (inverted `PAUSED` badge + pause bars), `step_complete` (checkmark + next hint), `session_complete` (total minutes focused), and `error`.
- Bottom status icon boxes inside the circle: **`M`** (mic active), **`P`** (PIR presence), **`R`** (RFID profile loaded).

### Single-Buzzer Patterns (`GPIO17`)

Distinct short non-blocking cues in `buzzer.cpp`: `ORB_CUE_START`, `ORB_CUE_PAUSE`, `ORB_CUE_RESUME`, `ORB_CUE_STEP_COMPLETE`, `ORB_CUE_NEXT`, `ORB_CUE_SESSION_END`, `ORB_CUE_HELP`, `ORB_CUE_ERROR`, `ORB_CUE_TIME_UP`, `ORB_CUE_NUDGE`.

---

## 6. Protocol & VAD-Gated Voice Streaming

One JSON object per line at `115200` baud (USB Serial) or WiFi TCP (port `8787`):

- **Device -> Laptop:** `hello`, `heartbeat` (5s), `button` (`btn`, `action`), `motion` (`start|end`), `tag` (`uid`), `state` (`state`, `from`, `reason`, `step_index`, `step_count`, `remaining_s`, `task`, `step`, `profile`), `event` (`no_plan`, `help_requested`, `more_time`, `time_up`, `nudge`), `voice` (`start|stop`, `sr`, `level`, `peak`, `duration_ms`, `bins`), and `voice_audio` (`sr: 8000`, `fmt: "pcm16"`, base64 `pcm`).
- **Laptop -> Device:** `session_plan`, `hint`, `voice_command` (`start`, `pause`, `resume`, `next`, `done`, `help`, `more_time`, `end`), `buzzer_mode` (`active: true|false`).

### Voice Activity Gate (Zero Constant 32 kB/s Flooding)

- Between utterances, `voice.cpp` transmits **0 bytes/s** of audio while maintaining only an internal `240 ms` circular pre-roll buffer in RAM.
- Crossing `VAD_START_RMS` emits `voice` `"start"`, streams pre-roll + live `8 kHz` downsampled PCM16 chunks in non-blocking ~`428 B` base64 frames paced cleanly for `115200` baud (checking `Serial.availableForWrite()`), and endpoints cleanly after `VAD_HANGOVER_MS` (`450 ms`) of trailing silence (or `VOICE_MAX_UTTERANCE_MS` = `2500 ms`), emitting `voice` `"stop"` once drained.
- On the laptop bridge, `UtteranceAudioBuffer` linearly upsamples `8 kHz` -> `16 kHz` WAV and runs `transcribe_wav_async()` -> `match_command()` supporting **English and Egyptian Arabic** across all 8 commands.

---

## 7. Verification Status (Honest Check vs Hardware Untested)

### Locally Verified & Compile-Checked
- **ESP32-S3 Firmware Compilation (`arduino-cli`):** Compiled cleanly with zero errors and zero warnings using `--warnings all` against `esp32:esp32@2.0.17` (`esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=default,CDCOnBoot=default`) with `MFRC522 1.4.12`, `Adafruit SSD1306 2.5.18`, `Adafruit GFX Library 2.0.1`, `Adafruit BusIO 1.17.4` (`765,393 B` / `58%` program flash, `92,436 B` / `28%` dynamic RAM).
- **Bridge Unit Tests:** `40` tests passing (`python -m unittest discover -s server/app/orb/bridge/tests -t server/app/orb/bridge`), covering protocol parsing, ESP32 boot chatter skipping, serial auto-reconnect, state transitions, RFID tag lookup, EN/AR Alef/Ya/Ta-Marbuta voice matching, offline STT fallback, `8 kHz -> 16 kHz` WAV upsampling, and VAD-gated audio-to-command roundtrips.
- **FastAPI Backend Suite:** `86` tests passing (`uv run --project server python -m pytest server/app/tests`), including `/orb/session/{start,pause,resume,end,complete,next,extend,help,stuck,sync}`, `/orb/door-state` + `/orb/door-event`, all 7 hardware buttons, all 8 voice commands, optional `ORB_SERIAL_PORT` safety, and `scripts/orb_serial_bridge.py` CLI checks.
- **Desktop / React Build:** `npm --prefix client run build:bundle` passes (`105` Vite modules + Electron `main.js` and `preload.js`).

### Not Yet Exercised on Live Physical Hardware
- Firmware has **not yet been flashed** onto a physical ESP32-S3 N16R8 board or tested against a real COM port on this machine.
- Live SSD1306 OLED pixel contrast/alignment, physical passive/active buzzer acoustics, PN2222 motor vibration feel, HC-SR501 PIR timing, MFRC522 tag reads, and live room-noise tuning for `VAD_START_RMS` (`900.0f`) / `VAD_STOP_RMS` (`500.0f`) require the physical hardware bench test.
