#include "buzzer.h"

#include "config.h"

namespace orb {

namespace {

struct Note {
  uint16_t freq;
  uint16_t ms;
};

// Patterns are deliberately short: nothing over half a second per note.
const Note kStart[] = {{880, 90}, {1320, 140}};
const Note kPause[] = {{660, 90}, {440, 130}};
const Note kResume[] = {{660, 70}, {880, 70}, {1100, 110}};
const Note kStepDone[] = {{1046, 80}, {1318, 80}, {1568, 160}};
const Note kNext[] = {{880, 70}, {1100, 90}};
const Note kSessionEnd[] = {{1568, 90}, {1318, 90}, {1046, 90}, {784, 200}};
const Note kHelp[] = {{740, 110}, {740, 110}};
const Note kError[] = {{220, 240}};
const Note kTimeUp[] = {{1200, 120}, {1200, 120}, {1200, 200}};
const Note kNudge[] = {{500, 90}, {500, 90}};

struct Pattern {
  const Note* notes;
  uint8_t count;
};

Pattern patternFor(OrbCue cue) {
  switch (cue) {
    case ORB_CUE_START: return {kStart, sizeof(kStart) / sizeof(kStart[0])};
    case ORB_CUE_PAUSE: return {kPause, sizeof(kPause) / sizeof(kPause[0])};
    case ORB_CUE_RESUME: return {kResume, sizeof(kResume) / sizeof(kResume[0])};
    case ORB_CUE_STEP_COMPLETE: return {kStepDone, sizeof(kStepDone) / sizeof(kStepDone[0])};
    case ORB_CUE_NEXT: return {kNext, sizeof(kNext) / sizeof(kNext[0])};
    case ORB_CUE_SESSION_END: return {kSessionEnd, sizeof(kSessionEnd) / sizeof(kSessionEnd[0])};
    case ORB_CUE_HELP: return {kHelp, sizeof(kHelp) / sizeof(kHelp[0])};
    case ORB_CUE_ERROR: return {kError, sizeof(kError) / sizeof(kError[0])};
    case ORB_CUE_TIME_UP: return {kTimeUp, sizeof(kTimeUp) / sizeof(kTimeUp[0])};
    case ORB_CUE_NUDGE: return {kNudge, sizeof(kNudge) / sizeof(kNudge[0])};
    default: return {nullptr, 0};
  }
}

Pattern g_pattern = {nullptr, 0};
uint8_t g_note_index = 0;
uint32_t g_note_ends_ms = 0;
bool g_playing = false;
bool g_active_drive = (ORB_BUZZER_ACTIVE_DRIVE != 0);

void startNote(uint16_t freq, uint16_t ms, uint32_t now_ms) {
  buzzerTone(freq, ms);
  g_note_ends_ms = now_ms + ms + 20;  // small gap between notes
}

}  // namespace

void buzzerBegin() {
  pinMode(PIN_BUZZER, OUTPUT);
  if (!g_active_drive) {
    ledcSetup(ORB_BUZZER_LEDC_CHANNEL, ORB_BUZZER_PASSIVE_FREQ, 10);
    ledcAttachPin(PIN_BUZZER, ORB_BUZZER_LEDC_CHANNEL);
    ledcWrite(ORB_BUZZER_LEDC_CHANNEL, 0);
  } else {
    digitalWrite(PIN_BUZZER, LOW);
  }
}

void buzzerSetActiveMode(bool active) {
  buzzerSilence();
  g_active_drive = active;
  if (g_active_drive) {
    ledcDetachPin(PIN_BUZZER);
    pinMode(PIN_BUZZER, OUTPUT);
    digitalWrite(PIN_BUZZER, LOW);
  } else {
    pinMode(PIN_BUZZER, OUTPUT);
    ledcSetup(ORB_BUZZER_LEDC_CHANNEL, ORB_BUZZER_PASSIVE_FREQ, 10);
    ledcAttachPin(PIN_BUZZER, ORB_BUZZER_LEDC_CHANNEL);
    ledcWrite(ORB_BUZZER_LEDC_CHANNEL, 0);
  }
}

void buzzerTone(uint16_t freq_hz, uint16_t duration_ms) {
#if !ORB_ENABLE_BUZZER
  (void)freq_hz;
  (void)duration_ms;
#else
  if (freq_hz == 0 || duration_ms == 0) {
    buzzerSilence();
    return;
  }
  if (!g_active_drive) {
    // Square wave with ~66% duty: passive buzzers play crisp pitch AND active buzzers still sound.
    ledcWriteTone(ORB_BUZZER_LEDC_CHANNEL, freq_hz);
    ledcWrite(ORB_BUZZER_LEDC_CHANNEL, ORB_BUZZER_DUAL_DUTY);
  } else {
    // Active module: internal oscillator driven by clean DC HIGH.
    (void)freq_hz;
    digitalWrite(PIN_BUZZER, HIGH);
  }
#endif
}

void buzzerSilence() {
#if ORB_ENABLE_BUZZER
  if (!g_active_drive) {
    ledcWrite(ORB_BUZZER_LEDC_CHANNEL, 0);
    ledcWriteTone(ORB_BUZZER_LEDC_CHANNEL, 0);
  } else {
    digitalWrite(PIN_BUZZER, LOW);
  }
#endif
}

void buzzerPlayCue(OrbCue cue) {
  g_pattern = patternFor(cue);
  g_note_index = 0;
  g_playing = g_pattern.count > 0;
  if (!g_playing) {
    return;
  }
  startNote(g_pattern.notes[0].freq, g_pattern.notes[0].ms, millis());
}

bool buzzerBusy() { return g_playing; }

void buzzerLoop(uint32_t now_ms) {
  if (!g_playing) {
    return;
  }
  if ((int32_t)(now_ms - g_note_ends_ms) < 0) {
    return;
  }
  ++g_note_index;
  if (g_note_index >= g_pattern.count) {
    buzzerSilence();
    g_playing = false;
    return;
  }
  startNote(g_pattern.notes[g_note_index].freq, g_pattern.notes[g_note_index].ms, now_ms);
}

}  // namespace orb
