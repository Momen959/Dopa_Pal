// HC-SR501 presence sensor. Emits "motion" start/end with a hold time so a
// person sitting still is not reported as gone.
#pragma once
#include <Arduino.h>

namespace orb {
void pirBegin();
void pirLoop(uint32_t now_ms);
bool pirPresence();
}  // namespace orb
