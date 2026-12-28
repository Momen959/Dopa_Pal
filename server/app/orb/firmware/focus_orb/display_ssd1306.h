// SSD1306 0.96" 128x64 monochrome OLED (I2C 0x3C) with the session UI.
//
// Every screen is drawn from orb::OrbViewModel: idle, focusing with task name,
// countdown and progress bar, a distinct paused screen, a step-complete
// transition, session complete, and an error screen. Status icons show mic,
// PIR and RFID state.
//
// The composition is kept inside a circle of radius 30 so the same layout still
// reads if the panel is later replaced by the round GC9A01.
//
// STATUS: compile-checked against Adafruit SSD1306 + Adafruit GFX. Not yet run
// on a panel; the borrowed OLED is the first real test.
#pragma once
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Wire.h>

#include "config.h"
#include "ui_state.h"

namespace orb {

class OrbDisplay {
 public:
  bool begin();
  void render(const OrbViewModel& vm);

 private:
  void drawStatusIcons(const OrbViewModel& vm);
  void drawProgress(uint16_t done, uint16_t total);
  void drawCheck(int cx, int cy);
  void drawPauseBars(int cx, int cy);
  void applyRoundMask();
  void printCentered(const char* text, int y, uint8_t size);
  void printScrollInside(const char* text, int y, uint8_t max_chars);
  void printLeft(const char* text, int x, int y, uint8_t size);

  Adafruit_SSD1306 oled_{ORB_OLED_WIDTH, ORB_OLED_HEIGHT, &Wire, -1};
  bool ready_ = false;
};

}  // namespace orb
