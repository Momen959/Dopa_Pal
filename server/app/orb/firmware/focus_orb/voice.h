// INMP441 capture with voice-activity detection.
//
// The device reports when speech starts and stops, plus a coarse 8-bin energy
// envelope of the utterance. It does not understand words: matching a spoken
// command to an intent happens on the laptop (see orb/bridge/orb_bridge/voice.py),
// which sends the resulting intent back. Raw PCM streaming exists behind
// ORB_STREAM_AUDIO but is off and unverified.
#pragma once
#include <Arduino.h>

namespace orb {

void voiceBegin();
void voiceLoop(uint32_t now_ms);
float voiceLevel();
bool voiceActive();

}  // namespace orb
