#include "buttons.h"

#include "config.h"
#include "orb_events.h"

namespace orb {

namespace {

struct ButtonState {
  uint8_t pin;
  const char* name;
  bool stable_pressed;
  bool raw_pressed;
  uint32_t last_raw_change_ms;
  uint32_t pressed_at_ms;
  bool long_fired;
};

ButtonState g_buttons[] = {
    {PIN_BTN_UP, "up", false, false, 0, 0, false},
    {PIN_BTN_DOWN, "down", false, false, 0, 0, false},
    {PIN_BTN_LEFT, "left", false, false, 0, 0, false},
    {PIN_BTN_RIGHT, "right", false, false, 0, 0, false},
    {PIN_BTN_OK, "ok", false, false, 0, 0, false},
    {PIN_BTN_MENU, "menu", false, false, 0, 0, false},
    {PIN_BTN_BACK, "back", false, false, 0, 0, false},
};

const uint8_t kButtonCount = sizeof(g_buttons) / sizeof(g_buttons[0]);

ButtonHandler g_handler = nullptr;

}  // namespace

void buttonsBegin(ButtonHandler handler) {
  g_handler = handler;
  for (uint8_t i = 0; i < kButtonCount; ++i) {
    pinMode(g_buttons[i].pin, INPUT_PULLUP);
    // Seed the state so a button held at boot is not reported as a press.
    bool pressed = (digitalRead(g_buttons[i].pin) == LOW);
    g_buttons[i].stable_pressed = pressed;
    g_buttons[i].raw_pressed = pressed;
    g_buttons[i].last_raw_change_ms = millis();
  }
}

void buttonsLoop(uint32_t now_ms) {
  for (uint8_t i = 0; i < kButtonCount; ++i) {
    ButtonState& b = g_buttons[i];
    bool pressed = (digitalRead(b.pin) == LOW);

    if (pressed != b.raw_pressed) {
      b.raw_pressed = pressed;
      b.last_raw_change_ms = now_ms;
    }

    if (b.raw_pressed != b.stable_pressed &&
        (now_ms - b.last_raw_change_ms) >= BTN_DEBOUNCE_MS) {
      b.stable_pressed = b.raw_pressed;
      if (b.stable_pressed) {
        b.pressed_at_ms = now_ms;
        b.long_fired = false;
      } else if (!b.long_fired) {
        emitButton(b.name, "short", now_ms);
        if (g_handler != nullptr) {
          g_handler(b.name, "short");
        }
      }
    }

    if (b.stable_pressed && !b.long_fired &&
        (now_ms - b.pressed_at_ms) >= BTN_LONGPRESS_MS) {
      b.long_fired = true;
      emitButton(b.name, "long", now_ms);
      if (g_handler != nullptr) {
        g_handler(b.name, "long");
      }
    }
  }
}

}  // namespace orb
