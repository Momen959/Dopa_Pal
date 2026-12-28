// GC9A01 1.28" round LCD (240x240, SPI).
//
// STATUS: written, never run. The panel is not in the build yet, so this file
// is compile-checked only. The init sequence is the usual GC9A01 one but it has
// not been verified against a real panel, and the panel's colour order may need
// MADCTL 0x48 changed to 0x08.
//
// The whole module consumes orb::OrbUiState and nothing else, so it can be
// swapped for another driver without touching the event logic.
#pragma once
#include <Arduino.h>

#include "ui_state.h"

namespace orb {

class Gc9a01Display {
 public:
  bool begin();
  void render(const OrbUiState& state);
  void showBootScreen();

 private:
  void resetPanel();
  void initPanel();
  void writeCommand(uint8_t cmd);
  void writeData(const uint8_t* data, size_t len);
  void writeData8(uint8_t value);
  void setWindow(int16_t x0, int16_t y0, int16_t x1, int16_t y1);
  void fillRect(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t color);
  void fillScreen(uint16_t color);
  void fillCircle(int16_t cx, int16_t cy, int16_t r, uint16_t color);
  void drawArc(int16_t cx, int16_t cy, int16_t r, int16_t thickness,
               int start_deg, int end_deg, uint16_t color);
  void drawGlyph(int16_t x, int16_t y, char c, uint8_t scale, uint16_t color);
  void drawTime(int16_t cx, int16_t cy, uint16_t seconds, uint16_t color);
  void drawIcon(int16_t cx, int16_t cy, uint16_t color);
  void drawPresenceDots(int16_t cy, const OrbUiState& state);

  bool ready_ = false;
  OrbUiState last_ = {};
  bool have_last_ = false;
};

}  // namespace orb
