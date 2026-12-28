#include "pir.h"

#include "config.h"
#include "orb_events.h"

namespace orb {

namespace {
bool g_present = false;
uint32_t g_last_high_ms = 0;
}  // namespace

void pirBegin() {
  pinMode(PIN_PIR, INPUT);
  g_present = false;
  g_last_high_ms = millis();
}

void pirLoop(uint32_t now_ms) {
  bool high = (digitalRead(PIN_PIR) == HIGH);

  if (high) {
    g_last_high_ms = now_ms;
    if (!g_present) {
      g_present = true;
      emitMotion("start", now_ms);
    }
    return;
  }

  if (g_present && (now_ms - g_last_high_ms) >= PIR_HOLD_MS) {
    g_present = false;
    emitMotion("end", now_ms);
  }
}

bool pirPresence() { return g_present; }

}  // namespace orb
