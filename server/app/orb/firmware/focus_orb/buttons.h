// Seven debounced buttons on internal pull-ups. Emits "button" events with a
// short press on release and a long press once the hold threshold passes.
#pragma once
#include <Arduino.h>

namespace orb {

// Called for every debounced press: name is "up"/"down"/... and action is
// "short" or "long".
using ButtonHandler = void (*)(const char* name, const char* action);

void buttonsBegin(ButtonHandler handler);
void buttonsLoop(uint32_t now_ms);

}  // namespace orb  // namespace orb
