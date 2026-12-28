#include "session.h"

#include "config.h"

namespace orb {

namespace {

const char* kIdleReason = "boot";

void copyText(char* dst, size_t dst_len, const char* src, size_t max_chars) {
  if (dst_len == 0) {
    return;
  }
  size_t n = 0;
  if (src != nullptr) {
    while (src[n] != '\0' && n < max_chars && n + 1 < dst_len) {
      dst[n] = src[n];
      ++n;
    }
  }
  dst[n] = '\0';
}

}  // namespace

void SessionMachine::begin(uint32_t now_ms) {
  vm_ = OrbViewModel();
  step_count_ = 0;
  step_index_ = 0;
  focused_ms_ = 0;
  last_voice_ms_ = now_ms;
  presence_lost_ms_ = 0;
  time_up_fired_ = false;
  paused_by_presence_ = false;
  transition(ORB_IDLE, kIdleReason, now_ms);
}

void SessionMachine::fireEvent(const char* name, const char* detail) {
  if (event_fn_ != nullptr) {
    event_fn_(name, detail);
  }
}

void SessionMachine::transition(OrbState to, const char* reason, uint32_t now_ms) {
  OrbState from = vm_.state;
  vm_.state = to;
  updateViewModel(now_ms);
  if (transition_fn_ != nullptr) {
    transition_fn_(from, to, reason);
  }
}

bool SessionMachine::loadPlan(const char* task, const char* profile,
                              const StepSpec* steps, uint8_t count,
                              bool auto_start, uint32_t now_ms) {
  if (steps == nullptr || count == 0 || count > ORB_MAX_STEPS) {
    return false;
  }
  copyText(vm_.task, sizeof(vm_.task), task, sizeof(vm_.task) - 2);
  copyText(vm_.profile, sizeof(vm_.profile), profile, sizeof(vm_.profile) - 2);
  step_count_ = count;
  for (uint8_t i = 0; i < count; ++i) {
    copyText(steps_[i].title, sizeof(steps_[i].title), steps[i].title,
             sizeof(steps_[i].title) - 2);
    steps_[i].minutes = steps[i].minutes == 0 ? ORB_DEFAULT_STEP_MINUTES : steps[i].minutes;
  }
  step_index_ = 0;
  focused_ms_ = 0;
  updateViewModel(now_ms);
  if (auto_start && vm_.state == ORB_IDLE) {
    applyIntent(INTENT_START, "plan", now_ms);
  }
  return true;
}

void SessionMachine::startStep(uint8_t index, uint32_t now_ms) {
  if (index >= step_count_) {
    return;
  }
  step_index_ = index;
  step_total_ms_ = (uint32_t)steps_[index].minutes * 60000UL;
  step_ends_ms_ = now_ms + step_total_ms_;
  paused_remaining_ms_ = 0;
  time_up_fired_ = false;
  last_voice_ms_ = now_ms;
  focus_started_ms_ = now_ms;
  copyText(vm_.step, sizeof(vm_.step), steps_[index].title, sizeof(vm_.step) - 2);
  copyText(vm_.hint, sizeof(vm_.hint), "", 0);
}

void SessionMachine::applyIntent(OrbIntent intent, const char* source,
                                 uint32_t now_ms) {
  (void)source;
  switch (intent) {
    case INTENT_START: {
      if (vm_.state == ORB_IDLE || vm_.state == ORB_SESSION_COMPLETE) {
        if (step_count_ == 0) {
          fireEvent("no_plan", "");
          return;
        }
        focused_ms_ = 0;
        startStep(0, now_ms);
        transition(ORB_FOCUSING, "start", now_ms);
      } else if (vm_.state == ORB_PAUSED) {
        applyIntent(INTENT_RESUME, source, now_ms);
      } else if (vm_.state == ORB_STEP_COMPLETE) {
        advanceStep("start", now_ms);
      }
      break;
    }

    case INTENT_PAUSE: {
      if (vm_.state != ORB_FOCUSING) {
        return;
      }
      paused_remaining_ms_ = step_ends_ms_ > now_ms ? step_ends_ms_ - now_ms : 0;
      focused_ms_ += now_ms - focus_started_ms_;
      paused_by_presence_ = false;
      transition(ORB_PAUSED, "pause", now_ms);
      break;
    }

    case INTENT_RESUME: {
      if (vm_.state != ORB_PAUSED) {
        return;
      }
      step_ends_ms_ = now_ms + paused_remaining_ms_;
      focus_started_ms_ = now_ms;
      paused_by_presence_ = false;
      transition(ORB_FOCUSING, "resume", now_ms);
      break;
    }

    case INTENT_DONE: {
      if (vm_.state == ORB_FOCUSING) {
        focused_ms_ += now_ms - focus_started_ms_;
        step_done_until_ms_ = now_ms + ORB_STEP_DONE_DWELL_MS;
        transition(ORB_STEP_COMPLETE, "done", now_ms);
      } else if (vm_.state == ORB_STEP_COMPLETE) {
        advanceStep("done", now_ms);
      }
      break;
    }

    case INTENT_NEXT: {
      if (vm_.state == ORB_FOCUSING || vm_.state == ORB_PAUSED ||
          vm_.state == ORB_STEP_COMPLETE) {
        if (vm_.state == ORB_FOCUSING) {
          focused_ms_ += now_ms - focus_started_ms_;
        }
        advanceStep("next", now_ms);
      }
      break;
    }

    case INTENT_MORE_TIME: {
      if (vm_.state == ORB_FOCUSING || vm_.state == ORB_PAUSED) {
        uint32_t extra = (uint32_t)ORB_MORE_TIME_MINUTES * 60000UL;
        step_total_ms_ += extra;
        if (vm_.state == ORB_FOCUSING) {
          step_ends_ms_ += extra;
        } else {
          paused_remaining_ms_ += extra;
        }
        time_up_fired_ = false;
        fireEvent("more_time", vm_.step);
      }
      break;
    }

    case INTENT_HELP: {
      if (vm_.state == ORB_FOCUSING || vm_.state == ORB_PAUSED) {
        fireEvent("help_requested", vm_.step);
      }
      break;
    }

    case INTENT_END: {
      if (vm_.state == ORB_FOCUSING) {
        focused_ms_ += now_ms - focus_started_ms_;
      }
      if (vm_.state != ORB_IDLE && vm_.state != ORB_SESSION_COMPLETE) {
        finishSession("end", now_ms);
      }
      break;
    }

    case INTENT_BACK: {
      if (vm_.state == ORB_STEP_COMPLETE || vm_.state == ORB_SESSION_COMPLETE) {
        transition(ORB_IDLE, "back", now_ms);
      }
      break;
    }

    default:
      break;
  }
  updateViewModel(now_ms);
}

void SessionMachine::advanceStep(const char* reason, uint32_t now_ms) {
  if ((uint8_t)(step_index_ + 1) < step_count_) {
    startStep((uint8_t)(step_index_ + 1), now_ms);
    transition(ORB_FOCUSING, reason, now_ms);
  } else {
    finishSession(reason, now_ms);
  }
}

void SessionMachine::finishSession(const char* reason, uint32_t now_ms) {
  vm_.session_minutes = (uint16_t)(focused_ms_ / 60000UL);
  step_index_ = step_count_ == 0 ? 0 : step_count_ - 1;
  transition(ORB_SESSION_COMPLETE, reason, now_ms);
}

void SessionMachine::setPresence(bool present, uint32_t now_ms) {
  if (present == vm_.presence) {
    return;
  }
  vm_.presence = present;
  if (present) {
    presence_lost_ms_ = 0;
    if (vm_.state == ORB_PAUSED && paused_by_presence_) {
      applyIntent(INTENT_RESUME, "presence", now_ms);
    }
    return;
  }
  presence_lost_ms_ = now_ms;
}

void SessionMachine::setVoice(bool active, uint32_t now_ms) {
  vm_.voice = active;
  if (active) {
    last_voice_ms_ = now_ms;
  }
}

void SessionMachine::setTagSeen(bool seen) { vm_.tag_seen = seen; }

void SessionMachine::setHint(const char* hint) {
  copyText(vm_.hint, sizeof(vm_.hint), hint, sizeof(vm_.hint) - 2);
}

uint16_t SessionMachine::remainingSeconds(uint32_t now_ms) const {
  uint32_t ms = 0;
  if (vm_.state == ORB_PAUSED) {
    ms = paused_remaining_ms_;
  } else if (vm_.state == ORB_FOCUSING) {
    ms = step_ends_ms_ > now_ms ? step_ends_ms_ - now_ms : 0;
  }
  return (uint16_t)((ms + 999UL) / 1000UL);
}

void SessionMachine::updateViewModel(uint32_t now_ms) {
  vm_.remaining_sec = remainingSeconds(now_ms);
  vm_.step_total_sec = (uint16_t)(step_total_ms_ / 1000UL);
  vm_.step_index = step_count_ == 0 ? 0 : (uint8_t)(step_index_ + 1);
  vm_.step_count = step_count_;
}

void SessionMachine::loop(uint32_t now_ms) {
  updateViewModel(now_ms);

  if (vm_.state == ORB_FOCUSING) {
    if (!time_up_fired_ && step_ends_ms_ != 0 &&
        (int32_t)(now_ms - step_ends_ms_) >= 0) {
      time_up_fired_ = true;
      fireEvent("time_up", vm_.step);
    }
    if (presence_lost_ms_ != 0 &&
        (now_ms - presence_lost_ms_) >= ORB_PRESENCE_GRACE_MS) {
      paused_remaining_ms_ = step_ends_ms_ > now_ms ? step_ends_ms_ - now_ms : 0;
      focused_ms_ += now_ms - focus_started_ms_;
      paused_by_presence_ = true;
      transition(ORB_PAUSED, "presence_lost", now_ms);
      presence_lost_ms_ = 0;
      return;
    }
    if ((now_ms - last_voice_ms_) >= ORB_NUDGE_AFTER_MS) {
      last_voice_ms_ = now_ms;
      fireEvent("nudge", vm_.step);
    }
  }

  if (vm_.state == ORB_STEP_COMPLETE &&
      (int32_t)(now_ms - step_done_until_ms_) >= 0) {
    advanceStep("dwell", now_ms);
  }
}

}  // namespace orb
