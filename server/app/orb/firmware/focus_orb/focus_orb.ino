// Focus Orb firmware: ESP32-S3, Arduino ESP32 core 2.0.17.
//
// The device owns the session: buttons, voice commands relayed by the laptop,
// PIR presence and RFID profile tags feed one state machine (session.cpp).
// Every transition goes out over USB serial and TCP as JSON, and drives the
// OLED screen and the buzzer locally. The laptop bridge turns those events into
// DopaPal API calls and answers with a session plan.
//
// Wire table and protocol: orb/README.md.
//
// Compile-checked against esp32:esp32@2.0.17 with the legacy I2S driver. Do not
// move to core 3.x without rewriting voice.cpp.

#include "config.h"
#include "ui_state.h"

#include "buzzer.h"
#include "buttons.h"
#include "display_ssd1306.h"
#include "net_link.h"
#include "orb_events.h"
#include "pir.h"
#include "rfid.h"
#include "serial_link.h"
#include "session.h"
#include "voice.h"

// Declared from the sketch as well as from rfid.cpp: the build system resolves
// library dependencies from the sketch file, not from the .cpp files beside it.
#if ORB_ENABLE_RFID
#include <MFRC522.h>
#endif

namespace {

orb::SerialLink g_serial;
#if ORB_ENABLE_WIFI
orb::WifiLink g_wifi;
#endif
orb::OrbDisplay g_display;
orb::SessionMachine g_session;

uint32_t g_last_heartbeat_ms = 0;
uint32_t g_last_render_ms = 0;
bool g_display_dirty = true;
uint32_t g_motor_off_at_ms = 0;
bool g_motor_on = false;

// ------------------------------------------------------------- tiny JSON bits
// The device only receives a handful of small message shapes, so a full JSON
// parser would be dead weight.

bool findKey(const String& line, const char* key, int from, int& value_start) {
  String needle = "\"";
  needle += key;
  needle += "\"";
  int pos = line.indexOf(needle, from);
  if (pos < 0) {
    return false;
  }
  int colon = line.indexOf(':', pos + needle.length());
  if (colon < 0) {
    return false;
  }
  value_start = colon + 1;
  while (value_start < (int)line.length() && line[value_start] == ' ') {
    ++value_start;
  }
  return true;
}

bool jsonString(const String& line, const char* key, char* out, size_t out_len,
                int from = 0) {
  int start = 0;
  if (!findKey(line, key, from, start)) {
    return false;
  }
  if (start >= (int)line.length() || line[start] != '"') {
    return false;
  }
  int end = line.indexOf('"', start + 1);
  if (end < 0) {
    return false;
  }
  int n = end - start - 1;
  if (n < 0 || (size_t)n >= out_len) {
    return false;
  }
  for (int i = 0; i < n; ++i) {
    out[i] = line[start + 1 + i];
  }
  out[n] = '\0';
  return true;
}

bool jsonInt(const String& line, const char* key, long& out, int from = 0) {
  int start = 0;
  if (!findKey(line, key, from, start)) {
    return false;
  }
  out = line.substring(start).toInt();
  return true;
}

bool jsonBool(const String& line, const char* key, bool& out) {
  int start = 0;
  if (!findKey(line, key, 0, start)) {
    return false;
  }
  if (line.startsWith("true", start)) {
    out = true;
    return true;
  }
  if (line.startsWith("false", start)) {
    out = false;
    return true;
  }
  return false;
}

// ------------------------------------------------------------------ feedback
void pulseMotor(uint16_t ms) {
#if ORB_ENABLE_MOTOR
  digitalWrite(PIN_MOTOR, HIGH);
  g_motor_on = true;
  g_motor_off_at_ms = millis() + ms;
#else
  (void)ms;
#endif
}

void motorLoop(uint32_t now_ms) {
#if ORB_ENABLE_MOTOR
  if (g_motor_on && (int32_t)(now_ms - g_motor_off_at_ms) >= 0) {
    digitalWrite(PIN_MOTOR, LOW);
    g_motor_on = false;
  }
#else
  (void)now_ms;
#endif
}

orb::OrbCue cueForTransition(orb::OrbState to, const char* reason) {
  switch (to) {
    case orb::ORB_IDLE:
      if (strcmp(reason, "back") == 0) return orb::ORB_CUE_NEXT;
      return orb::ORB_CUE_NONE;
    case orb::ORB_FOCUSING:
      if (strcmp(reason, "start") == 0) return orb::ORB_CUE_START;
      if (strcmp(reason, "resume") == 0 || strcmp(reason, "presence") == 0) {
        return orb::ORB_CUE_RESUME;
      }
      return orb::ORB_CUE_NEXT;
    case orb::ORB_PAUSED:
      return orb::ORB_CUE_PAUSE;
    case orb::ORB_STEP_COMPLETE:
      return orb::ORB_CUE_STEP_COMPLETE;
    case orb::ORB_SESSION_COMPLETE:
      return orb::ORB_CUE_SESSION_END;
    case orb::ORB_ERROR:
      return orb::ORB_CUE_ERROR;
    default:
      return orb::ORB_CUE_NONE;
  }
}

void onTransition(orb::OrbState from, orb::OrbState to, const char* reason) {
  const orb::OrbViewModel& vm = g_session.view();
  orb::emitState(orb::stateName((uint8_t)to), orb::stateName((uint8_t)from), reason,
                 vm.step_index, vm.step_count, vm.remaining_sec, vm.task, vm.step,
                 vm.profile);
  g_display.render(vm);
  g_display_dirty = false;
  orb::OrbCue cue = cueForTransition(to, reason);
  if (cue != orb::ORB_CUE_NONE) {
    orb::buzzerPlayCue(cue);
  }
  if (to == orb::ORB_STEP_COMPLETE || to == orb::ORB_SESSION_COMPLETE) {
    pulseMotor(180);
  }
}

void onEvent(const char* name, const char* detail) {
  orb::emitNamedEvent(name, detail);
  if (strcmp(name, "help_requested") == 0) {
    orb::buzzerPlayCue(orb::ORB_CUE_HELP);
  } else if (strcmp(name, "time_up") == 0) {
    orb::buzzerPlayCue(orb::ORB_CUE_TIME_UP);
    pulseMotor(250);
  } else if (strcmp(name, "nudge") == 0) {
    orb::buzzerPlayCue(orb::ORB_CUE_NUDGE);
    pulseMotor(200);
  } else if (strcmp(name, "no_plan") == 0) {
    orb::buzzerPlayCue(orb::ORB_CUE_ERROR);
  }
  g_display_dirty = true;
}

// --------------------------------------------------------------- button map
// OK is state dependent: it starts, pauses or resumes. Left completes the step,
// Right skips to the next one, Up adds time, Down asks for help, Menu ends the
// session, Back leaves a finished screen. A long OK also ends the session.
void onTagScanned(const char* uid_hex) {
  (void)uid_hex;
  g_session.setTagSeen(true);
  orb::buzzerPlayCue(orb::ORB_CUE_NEXT);
  g_display_dirty = true;
}

void onButton(const char* btn, const char* action) {
  uint32_t now = millis();
  bool is_long = strcmp(action, "long") == 0;
  orb::OrbState state = g_session.view().state;

  if (strcmp(btn, "ok") == 0) {
    if (is_long) {
      g_session.applyIntent(orb::INTENT_END, "ok-long", now);
    } else if (state == orb::ORB_FOCUSING) {
      g_session.applyIntent(orb::INTENT_PAUSE, "ok", now);
    } else {
      g_session.applyIntent(orb::INTENT_START, "ok", now);
    }
  } else if (strcmp(btn, "left") == 0) {
    g_session.applyIntent(orb::INTENT_DONE, "left", now);
  } else if (strcmp(btn, "right") == 0) {
    g_session.applyIntent(orb::INTENT_NEXT, "right", now);
  } else if (strcmp(btn, "up") == 0) {
    g_session.applyIntent(orb::INTENT_MORE_TIME, "up", now);
  } else if (strcmp(btn, "down") == 0) {
    g_session.applyIntent(orb::INTENT_HELP, "down", now);
  } else if (strcmp(btn, "menu") == 0) {
    g_session.applyIntent(orb::INTENT_END, "menu", now);
  } else if (strcmp(btn, "back") == 0) {
    g_session.applyIntent(orb::INTENT_BACK, "back", now);
  }
  g_display_dirty = true;
}

// ------------------------------------------------------------ bridge inbound
orb::OrbIntent intentForCommand(const char* command) {
  if (strcmp(command, "start") == 0) return orb::INTENT_START;
  if (strcmp(command, "pause") == 0) return orb::INTENT_PAUSE;
  if (strcmp(command, "resume") == 0) return orb::INTENT_RESUME;
  if (strcmp(command, "next") == 0) return orb::INTENT_NEXT;
  if (strcmp(command, "done") == 0) return orb::INTENT_DONE;
  if (strcmp(command, "help") == 0) return orb::INTENT_HELP;
  if (strcmp(command, "more_time") == 0) return orb::INTENT_MORE_TIME;
  if (strcmp(command, "end") == 0) return orb::INTENT_END;
  return orb::INTENT_NONE;
}

bool parsePlan(const String& line, orb::StepSpec* steps, uint8_t& count,
               char* task, size_t task_len, char* profile, size_t profile_len,
               bool& auto_start) {
  count = 0;
  task[0] = '\0';
  profile[0] = '\0';
  auto_start = false;
  jsonString(line, "task", task, task_len);
  jsonString(line, "profile", profile, profile_len);
  jsonBool(line, "auto_start", auto_start);

  int steps_key = 0;
  if (!findKey(line, "steps", 0, steps_key)) {
    return count > 0;
  }
  int pos = line.indexOf('[', steps_key);
  if (pos < 0) {
    return false;
  }
  int cursor = pos;
  while (count < ORB_MAX_STEPS) {
    char title[24] = {0};
    if (!jsonString(line, "title", title, sizeof(title), cursor)) {
      break;
    }
    int title_pos = 0;
    findKey(line, "title", cursor, title_pos);
    long minutes = ORB_DEFAULT_STEP_MINUTES;
    if (!jsonInt(line, "minutes", minutes, title_pos)) {
      minutes = ORB_DEFAULT_STEP_MINUTES;
    }
    snprintf(steps[count].title, sizeof(steps[count].title), "%s", title);
    steps[count].minutes = minutes > 0 && minutes < 600 ? (uint16_t)minutes
                                                       : ORB_DEFAULT_STEP_MINUTES;
    ++count;
    int next = line.indexOf('{', title_pos);
    if (next < 0) {
      break;
    }
    cursor = next;
  }
  return count > 0;
}

void handleBridgeMessage(const String& line) {
  char type[20] = {0};
  if (!jsonString(line, "type", type, sizeof(type))) {
    return;
  }
  uint32_t now = millis();

  if (strcmp(type, "session_plan") == 0) {
    orb::StepSpec steps[ORB_MAX_STEPS];
    uint8_t count = 0;
    char task[24] = {0};
    char profile[12] = {0};
    bool auto_start = false;
    if (parsePlan(line, steps, count, task, sizeof(task), profile, sizeof(profile),
                  auto_start)) {
      g_session.loadPlan(task, profile, steps, count, auto_start, now);
      g_display_dirty = true;
    }
    return;
  }

  if (strcmp(type, "hint") == 0) {
    char text[24] = {0};
    if (jsonString(line, "text", text, sizeof(text))) {
      g_session.setHint(text);
      g_display_dirty = true;
    }
    return;
  }

  if (strcmp(type, "voice_command") == 0) {
    char command[16] = {0};
    if (!jsonString(line, "command", command, sizeof(command))) {
      return;
    }
    orb::OrbIntent intent = intentForCommand(command);
    if (intent != orb::INTENT_NONE) {
      g_session.applyIntent(intent, "voice", now);
      g_display_dirty = true;
    }
    return;
  }

  if (strcmp(type, "buzzer_mode") == 0) {
    bool active = false;
    if (jsonBool(line, "active", active)) {
      orb::buzzerSetActiveMode(active);
      orb::buzzerPlayCue(orb::ORB_CUE_START);
    }
    return;
  }
}

void pollLink(orb::Link* link) {
  String line;
  for (uint8_t guard = 0; guard < 6; ++guard) {
    if (!link->readLine(line)) {
      return;
    }
    handleBridgeMessage(line);
  }
}

}  // namespace

void setup() {
  pinMode(PIN_MOTOR, OUTPUT);
  digitalWrite(PIN_MOTOR, LOW);

  g_serial.begin();
  orb::addLink(&g_serial);
  orb::emitBoot();

  orb::buzzerBegin();
  orb::buttonsBegin(onButton);
  orb::pirBegin();
  orb::rfidBegin(onTagScanned);
  orb::voiceBegin();

  g_session.onTransition(onTransition);
  g_session.onEvent(onEvent);
  g_session.begin(millis());

  if (!g_display.begin()) {
    // No panel connected is expected until the borrowed OLED is wired.
  } else {
    g_display.render(g_session.view());
  }

#if ORB_ENABLE_WIFI
  orb::addLink(&g_wifi);
  g_wifi.begin();
#endif

  g_last_heartbeat_ms = millis();
  g_last_render_ms = millis();
}

void loop() {
  uint32_t now = millis();

  g_serial.loop();
#if ORB_ENABLE_WIFI
  g_wifi.loop();
  if (g_wifi.consumeJustConnected()) {
    const orb::OrbViewModel& vm = g_session.view();
    orb::emitBoot();
    orb::emitState(orb::stateName((uint8_t)vm.state), orb::stateName((uint8_t)vm.state),
                   "wifi_sync", vm.step_index, vm.step_count, vm.remaining_sec,
                   vm.task, vm.step, vm.profile);
  }
#endif

  orb::buttonsLoop(now);
  orb::pirLoop(now);
  orb::rfidLoop(now);
  orb::voiceLoop(now);
  orb::buzzerLoop(now);
  motorLoop(now);

  pollLink(&g_serial);
#if ORB_ENABLE_WIFI
  pollLink(&g_wifi);
#endif

  g_session.setPresence(orb::pirPresence(), now);
  g_session.setVoice(orb::voiceActive(), now);
  g_session.loop(now);

  // Re-render at 4 Hz, plus immediately on any transition.
  if (g_display_dirty || (now - g_last_render_ms) >= 250) {
    g_display.render(g_session.view());
    g_display_dirty = false;
    g_last_render_ms = now;
  }

  if ((now - g_last_heartbeat_ms) >= HEARTBEAT_MS) {
    g_last_heartbeat_ms = now;
    orb::emitHeartbeat(now);
  }

  delay(2);
}
