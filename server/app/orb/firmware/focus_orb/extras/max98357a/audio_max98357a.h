// MAX98357A I2S amplifier driving a passive speaker, playing short generated
// tones for each session cue.
//
// STATUS: written, never run. The amp and the speaker are not in the build yet,
// so this file is compile-checked only and no tone has been heard.
#pragma once
#include <Arduino.h>

#include "ui_state.h"

namespace orb {

class Max98357aAudio {
 public:
  bool begin();
  void play(OrbCue cue);
  bool busy() const { return busy_; }
  void loop();   // advances a queued cue; call from the main loop

 private:
  void writeTone(float freq_hz, uint16_t duration_ms, float gain);
  void writeSilence(uint16_t duration_ms);

  bool ready_ = false;
  bool busy_ = false;
  OrbCue pending_ = ORB_CUE_NONE;
};

}  // namespace orb
