// The one view model the display renders. Everything the screen knows about
// the session arrives through this struct, so the panel can be swapped (round
// GC9A01 later) without touching the session logic.
#pragma once
#include <stdint.h>

namespace orb {

enum OrbState : uint8_t {
  ORB_IDLE = 0,
  ORB_FOCUSING,
  ORB_PAUSED,
  ORB_STEP_COMPLETE,
  ORB_SESSION_COMPLETE,
  ORB_ERROR
};

enum OrbCue : uint8_t {
  ORB_CUE_NONE = 0,
  ORB_CUE_START,
  ORB_CUE_PAUSE,
  ORB_CUE_RESUME,
  ORB_CUE_STEP_COMPLETE,
  ORB_CUE_NEXT,
  ORB_CUE_SESSION_END,
  ORB_CUE_HELP,
  ORB_CUE_ERROR,
  ORB_CUE_TIME_UP,
  ORB_CUE_NUDGE
};

struct OrbViewModel {
  OrbState state = ORB_IDLE;
  char task[24] = {0};      // task title, truncated
  char step[24] = {0};      // current step title, truncated
  char profile[12] = {0};   // profile selected by an RFID tag, may be empty
  char hint[24] = {0};      // one-line message from the laptop, may be empty
  uint16_t remaining_sec = 0;
  uint16_t step_total_sec = 0;
  uint8_t step_index = 0;   // 1-based; 0 = none
  uint8_t step_count = 0;
  uint16_t session_minutes = 0;  // minutes completed, for the end screen
  bool presence = false;
  bool voice = false;
  bool tag_seen = false;
};

}  // namespace orb
