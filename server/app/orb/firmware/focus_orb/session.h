// The session state machine: the one place that decides what the device is
// doing. Buttons, the voice commands forwarded by the laptop, PIR presence and
// RFID tag reads all arrive here as intents and sensor facts; every state
// change and every noteworthy moment is reported through the callbacks so the
// sketch can emit it to the laptop and trigger the matching screen and sound.
//
// States: idle, focusing, paused, step-complete, session-complete (+ error,
// used when the laptop link drops mid-session).
#pragma once
#include <Arduino.h>

#include "config.h"
#include "ui_state.h"

namespace orb {

enum OrbIntent : uint8_t {
  INTENT_NONE = 0,
  INTENT_START,
  INTENT_PAUSE,
  INTENT_RESUME,
  INTENT_NEXT,
  INTENT_DONE,
  INTENT_HELP,
  INTENT_MORE_TIME,
  INTENT_END,
  INTENT_BACK
};

struct StepSpec {
  char title[24];
  uint16_t minutes;
};

class SessionMachine {
 public:
  using TransitionFn = void (*)(OrbState from, OrbState to, const char* reason);
  using EventFn = void (*)(const char* name, const char* detail);

  void begin(uint32_t now_ms);

  void onTransition(TransitionFn fn) { transition_fn_ = fn; }
  void onEvent(EventFn fn) { event_fn_ = fn; }

  bool loadPlan(const char* task, const char* profile, const StepSpec* steps,
                uint8_t count, bool auto_start, uint32_t now_ms);
  void applyIntent(OrbIntent intent, const char* source, uint32_t now_ms);
  void setPresence(bool present, uint32_t now_ms);
  void setVoice(bool active, uint32_t now_ms);
  void setTagSeen(bool seen);
  void setHint(const char* hint);

  void loop(uint32_t now_ms);
  const OrbViewModel& view() const { return vm_; }

 private:
  void transition(OrbState to, const char* reason, uint32_t now_ms);
  void fireEvent(const char* name, const char* detail);
  void startStep(uint8_t index, uint32_t now_ms);
  void advanceStep(const char* reason, uint32_t now_ms);
  void finishSession(const char* reason, uint32_t now_ms);
  uint16_t remainingSeconds(uint32_t now_ms) const;
  void updateViewModel(uint32_t now_ms);

  OrbViewModel vm_;
  StepSpec steps_[ORB_MAX_STEPS] = {};
  uint8_t step_count_ = 0;
  uint8_t step_index_ = 0;          // 0-based internally
  uint32_t step_ends_ms_ = 0;
  uint32_t paused_remaining_ms_ = 0;
  uint32_t step_total_ms_ = 0;
  uint32_t step_done_until_ms_ = 0;
  uint32_t focused_ms_ = 0;
  uint32_t focus_started_ms_ = 0;
  uint32_t last_voice_ms_ = 0;
  uint32_t presence_lost_ms_ = 0;
  bool time_up_fired_ = false;
  bool paused_by_presence_ = false;

  TransitionFn transition_fn_ = nullptr;
  EventFn event_fn_ = nullptr;
};

}  // namespace orb
