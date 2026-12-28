// One buzzer on one pin, type unknown. buzzerTone() is the single place that
// decides how the pin is driven, so switching between a passive and an active
// module is one line in config.h.
#pragma once
#include <Arduino.h>

#include "ui_state.h"

namespace orb {

void buzzerBegin();
void buzzerSetActiveMode(bool active);
void buzzerTone(uint16_t freq_hz, uint16_t duration_ms);  // 0 Hz = silence
void buzzerSilence();
void buzzerPlayCue(OrbCue cue);   // queues a short pattern
void buzzerLoop(uint32_t now_ms); // advances the queued pattern
bool buzzerBusy();

}  // namespace orb
