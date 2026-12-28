#include "display_gc9a01.h"

#include <SPI.h>

#include "config.h"

#if ORB_ENABLE_DISPLAY

namespace orb {

namespace {

// 240 x 240 panel. Palette is RGB565.
const uint16_t kBlack = 0x0000;
const uint16_t kTrack = 0x2104;      // dim grey ring
const uint16_t kAccent = 0xFD20;     // amber
const uint16_t kCalm = 0x05FF;       // cyan
const uint16_t kDone = 0x07E0;       // green
const uint16_t kError = 0xF800;      // red
const uint16_t kText = 0xFFFF;

const int16_t kCx = 120;
const int16_t kCy = 120;

// 3x5 digit glyphs, one byte per row, low 3 bits used. Index 0..9, 10 = ':'.
const uint8_t kGlyphs[11][5] = {
    {0b111, 0b101, 0b101, 0b101, 0b111},  // 0
    {0b010, 0b110, 0b010, 0b010, 0b111},  // 1
    {0b111, 0b001, 0b111, 0b100, 0b111},  // 2
    {0b111, 0b001, 0b111, 0b001, 0b111},  // 3
    {0b101, 0b101, 0b111, 0b001, 0b001},  // 4
    {0b111, 0b100, 0b111, 0b001, 0b111},  // 5
    {0b111, 0b100, 0b111, 0b101, 0b111},  // 6
    {0b111, 0b001, 0b001, 0b001, 0b001},  // 7
    {0b111, 0b101, 0b111, 0b101, 0b111},  // 8
    {0b111, 0b101, 0b111, 0b001, 0b111},  // 9
    {0b000, 0b010, 0b000, 0b010, 0b000},  // ':'
};

}  // namespace

void Gc9a01Display::writeCommand(uint8_t cmd) {
  digitalWrite(PIN_LCD_DC, LOW);
  digitalWrite(PIN_LCD_CS, LOW);
  SPI.transfer(cmd);
  digitalWrite(PIN_LCD_CS, HIGH);
}

void Gc9a01Display::writeData(const uint8_t* data, size_t len) {
  digitalWrite(PIN_LCD_DC, HIGH);
  digitalWrite(PIN_LCD_CS, LOW);
  SPI.writeBytes(data, len);
  digitalWrite(PIN_LCD_CS, HIGH);
}

void Gc9a01Display::writeData8(uint8_t value) { writeData(&value, 1); }

void Gc9a01Display::resetPanel() {
  digitalWrite(PIN_LCD_RST, HIGH);
  delay(10);
  digitalWrite(PIN_LCD_RST, LOW);
  delay(10);
  digitalWrite(PIN_LCD_RST, HIGH);
  delay(120);
}

void Gc9a01Display::initPanel() {
  writeCommand(0xEF);
  writeCommand(0xEB); writeData8(0x14);
  writeCommand(0xFE);
  writeCommand(0xEF);
  writeCommand(0xEB); writeData8(0x14);
  writeCommand(0x84); writeData8(0x40);
  writeCommand(0x85); writeData8(0xFF);
  writeCommand(0x86); writeData8(0xFF);
  writeCommand(0x87); writeData8(0xFF);
  writeCommand(0x88); writeData8(0x0A);
  writeCommand(0x89); writeData8(0x21);
  writeCommand(0x8A); writeData8(0x00);
  writeCommand(0x8B); writeData8(0x80);
  writeCommand(0x8C); writeData8(0x01);
  writeCommand(0x8D); writeData8(0x01);
  writeCommand(0x8E); writeData8(0x01);
  writeCommand(0x8F); writeData8(0x01);
  writeCommand(0xB6); { const uint8_t d[] = {0x00, 0x00}; writeData(d, 2); }
  writeCommand(0x36); writeData8(0x48);   // MADCTL: BGR panel, no mirror
  writeCommand(0x3A); writeData8(0x05);   // 16 bits per pixel
  writeCommand(0x90); { const uint8_t d[] = {0x08, 0x08, 0x08, 0x08}; writeData(d, 4); }
  writeCommand(0xBD); writeData8(0x06);
  writeCommand(0xBC); writeData8(0x00);
  writeCommand(0xFF); { const uint8_t d[] = {0x60, 0x01, 0x04}; writeData(d, 3); }
  writeCommand(0xC3); writeData8(0x13);
  writeCommand(0xC4); writeData8(0x13);
  writeCommand(0xC9); writeData8(0x22);
  writeCommand(0xBE); writeData8(0x11);
  writeCommand(0xE1); { const uint8_t d[] = {0x10, 0x0E}; writeData(d, 2); }
  writeCommand(0xDF); { const uint8_t d[] = {0x21, 0x0C, 0x02}; writeData(d, 3); }
  writeCommand(0xC2); writeData8(0x01);
  writeCommand(0xC5); { const uint8_t d[] = {0x00, 0x0E}; writeData(d, 2); }
  writeCommand(0xB1); { const uint8_t d[] = {0x40, 0x08, 0x08, 0x08, 0x08}; writeData(d, 5); }
  writeCommand(0xB4); writeData8(0x02);
  writeCommand(0xB7); writeData8(0x3F);
  writeCommand(0xE0); {
    const uint8_t d[] = {0x00, 0x1F, 0x21, 0x26, 0x1B, 0x0F, 0x0B, 0x0E,
                         0x08, 0x0C, 0x0E, 0x12, 0x13, 0x0F, 0x10, 0x11};
    writeData(d, sizeof(d));
  }
  writeCommand(0xE1); {
    const uint8_t d[] = {0x00, 0x1E, 0x1F, 0x25, 0x1A, 0x0E, 0x0A, 0x0D,
                         0x07, 0x0B, 0x0D, 0x11, 0x12, 0x0E, 0x0F, 0x10};
    writeData(d, sizeof(d));
  }
  writeCommand(0xF0); writeData8(0x03);
  writeCommand(0xF1); { const uint8_t d[] = {0x01, 0x05, 0x07, 0x03}; writeData(d, 4); }
  writeCommand(0xF2); { const uint8_t d[] = {0x0E, 0x0B, 0x07, 0x03}; writeData(d, 4); }
  writeCommand(0xF3); writeData8(0x00);
  writeCommand(0xF4); { const uint8_t d[] = {0x07, 0x02, 0x03, 0x04}; writeData(d, 4); }
  writeCommand(0xF5); { const uint8_t d[] = {0x00, 0x01, 0x02, 0x03}; writeData(d, 4); }

  writeCommand(0x11);  // sleep out
  delay(120);
  writeCommand(0x29);  // display on
  delay(20);
}

bool Gc9a01Display::begin() {
  pinMode(PIN_LCD_CS, OUTPUT);
  pinMode(PIN_LCD_DC, OUTPUT);
  pinMode(PIN_LCD_RST, OUTPUT);
  digitalWrite(PIN_LCD_CS, HIGH);
  digitalWrite(PIN_LCD_DC, HIGH);
  digitalWrite(PIN_LCD_RST, HIGH);

  SPI.begin(PIN_LCD_SCL, -1, PIN_LCD_SDA, PIN_LCD_CS);
  SPI.beginTransaction(SPISettings(40000000, MSBFIRST, SPI_MODE0));

  resetPanel();
  initPanel();
  fillScreen(kBlack);
  ready_ = true;
  return ready_;
}

void Gc9a01Display::setWindow(int16_t x0, int16_t y0, int16_t x1, int16_t y1) {
  writeCommand(0x2A);
  const uint8_t xd[] = {(uint8_t)(x0 >> 8), (uint8_t)(x0 & 0xFF),
                        (uint8_t)(x1 >> 8), (uint8_t)(x1 & 0xFF)};
  writeData(xd, 4);
  writeCommand(0x2B);
  const uint8_t yd[] = {(uint8_t)(y0 >> 8), (uint8_t)(y0 & 0xFF),
                        (uint8_t)(y1 >> 8), (uint8_t)(y1 & 0xFF)};
  writeData(yd, 4);
  writeCommand(0x2C);
}

void Gc9a01Display::fillRect(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t color) {
  if (w <= 0 || h <= 0) {
    return;
  }
  if (x < 0) { w += x; x = 0; }
  if (y < 0) { h += y; y = 0; }
  if (x + w > 240) { w = 240 - x; }
  if (y + h > 240) { h = 240 - y; }
  if (w <= 0 || h <= 0) {
    return;
  }

  setWindow(x, y, x + w - 1, y + h - 1);
  digitalWrite(PIN_LCD_DC, HIGH);
  digitalWrite(PIN_LCD_CS, LOW);
  uint8_t buf[64];
  for (int i = 0; i < 64; i += 2) {
    buf[i] = (uint8_t)(color >> 8);
    buf[i + 1] = (uint8_t)(color & 0xFF);
  }
  uint32_t remaining = (uint32_t)w * (uint32_t)h * 2u;
  while (remaining > 0) {
    size_t chunk = remaining > sizeof(buf) ? sizeof(buf) : remaining;
    SPI.writeBytes(buf, chunk);
    remaining -= chunk;
  }
  digitalWrite(PIN_LCD_CS, HIGH);
}

void Gc9a01Display::fillScreen(uint16_t color) { fillRect(0, 0, 240, 240, color); }

void Gc9a01Display::fillCircle(int16_t cx, int16_t cy, int16_t r, uint16_t color) {
  for (int16_t dy = -r; dy <= r; ++dy) {
    int16_t dx = (int16_t)sqrt((float)(r * r - dy * dy));
    fillRect(cx - dx, cy + dy, (int16_t)(2 * dx + 1), 1, color);
  }
}

void Gc9a01Display::drawArc(int16_t cx, int16_t cy, int16_t r, int16_t thickness,
                            int start_deg, int end_deg, uint16_t color) {
  if (end_deg < start_deg) {
    return;
  }
  int16_t half = thickness / 2 < 1 ? 1 : thickness / 2;
  for (int deg = start_deg; deg <= end_deg; deg += 2) {
    float rad = (float)deg * 0.0174532925f;
    int16_t x = (int16_t)(cx + cos(rad) * r);
    int16_t y = (int16_t)(cy + sin(rad) * r);
    fillCircle(x, y, half, color);
  }
}

void Gc9a01Display::drawGlyph(int16_t x, int16_t y, char c, uint8_t scale, uint16_t color) {
  int idx = -1;
  if (c >= '0' && c <= '9') {
    idx = c - '0';
  } else if (c == ':') {
    idx = 10;
  }
  if (idx < 0) {
    return;
  }
  for (uint8_t row = 0; row < 5; ++row) {
    uint8_t bits = kGlyphs[idx][row];
    for (uint8_t col = 0; col < 3; ++col) {
      if (bits & (1 << (2 - col))) {
        fillRect(x + col * scale, y + row * scale, scale, scale, color);
      }
    }
  }
}

void Gc9a01Display::drawTime(int16_t cx, int16_t cy, uint16_t seconds, uint16_t color) {
  uint16_t minutes = seconds / 60;
  if (minutes > 99) {
    minutes = 99;
  }
  char text[6];
  snprintf(text, sizeof(text), "%02u:%02u", minutes, (unsigned)(seconds % 60));
  const uint8_t scale = 7;
  const int16_t glyph_w = 3 * scale;
  const int16_t gap = scale * 2;
  int16_t total = (4 * glyph_w) + (3 * gap);
  int16_t x = cx - total / 2;
  int16_t y = cy - (5 * scale) / 2;
  for (uint8_t i = 0; i < 5; ++i) {
    drawGlyph(x, y, text[i], scale, color);
    x += glyph_w + gap;
  }
}

void Gc9a01Display::drawIcon(int16_t cx, int16_t cy, uint16_t color) {
  switch (last_.mode) {
    case ORB_MODE_RUNNING:
      fillCircle(cx - 6, cy, 5, color);
      fillCircle(cx + 6, cy, 5, color);
      break;
    case ORB_MODE_PAUSED:
      fillRect(cx - 10, cy - 7, 6, 14, color);
      fillRect(cx + 4, cy - 7, 6, 14, color);
      break;
    case ORB_MODE_DONE: {
      // Simple tick: two rotated bars approximated with short thick lines.
      for (int i = 0; i < 10; ++i) {
        fillCircle(cx - 12 + i, cy + i / 2, 2, color);
        fillCircle(cx - 2 + i, cy + 4 - i, 2, color);
      }
      break;
    }
    case ORB_MODE_ERROR:
      fillRect(cx - 2, cy - 10, 4, 14, color);
      fillRect(cx - 2, cy + 6, 4, 4, color);
      break;
    case ORB_MODE_IDLE:
    default:
      fillCircle(cx, cy, 4, color);
      break;
  }
}

void Gc9a01Display::drawPresenceDots(int16_t cy, const OrbUiState& state) {
  fillCircle(100, cy, 3, state.presence ? kDone : kTrack);
  fillCircle(140, cy, 3, state.voice_active ? kCalm : kTrack);
}

void Gc9a01Display::showBootScreen() {
  if (!ready_) {
    return;
  }
  fillScreen(kBlack);
  drawArc(kCx, kCy, 100, 4, 0, 359, kTrack);
  drawIcon(kCx, kCy - 6, kText);
}

void Gc9a01Display::render(const OrbUiState& state) {
  if (!ready_) {
    return;
  }

  bool same = have_last_ &&
              state.mode == last_.mode &&
              state.remaining_sec == last_.remaining_sec &&
              state.step_index == last_.step_index &&
              state.step_count == last_.step_count &&
              state.presence == last_.presence &&
              state.voice_active == last_.voice_active;
  if (same) {
    return;
  }
  last_ = state;
  have_last_ = true;

  uint16_t accent = kAccent;
  if (state.mode == ORB_MODE_PAUSED) {
    accent = kCalm;
  } else if (state.mode == ORB_MODE_DONE) {
    accent = kDone;
  } else if (state.mode == ORB_MODE_ERROR) {
    accent = kError;
  } else if (state.mode == ORB_MODE_IDLE) {
    accent = kTrack;
  }

  fillScreen(kBlack);
  drawArc(kCx, kCy, 104, 8, 0, 359, kTrack);

  if (state.mode == ORB_MODE_RUNNING || state.mode == ORB_MODE_PAUSED) {
    int progress = 0;
    if (state.step_total_sec > 0) {
      progress = (int)((uint32_t)(state.step_total_sec - state.remaining_sec) * 359u /
                       state.step_total_sec);
    }
    if (progress > 0) {
      drawArc(kCx, kCy, 104, 8, -90, -90 + progress, accent);
    }
    drawTime(kCx, kCy + 4, state.remaining_sec, kText);
  }

  drawIcon(kCx, kCy - 62, accent);
  drawPresenceDots(kCy + 62, state);
}

}  // namespace orb

#else  // ORB_ENABLE_DISPLAY

namespace orb {
bool Gc9a01Display::begin() { return false; }
void Gc9a01Display::render(const OrbUiState& state) { (void)state; }
void Gc9a01Display::showBootScreen() {}
void Gc9a01Display::resetPanel() {}
void Gc9a01Display::initPanel() {}
void Gc9a01Display::writeCommand(uint8_t cmd) { (void)cmd; }
void Gc9a01Display::writeData(const uint8_t* data, size_t len) { (void)data; (void)len; }
void Gc9a01Display::writeData8(uint8_t value) { (void)value; }
void Gc9a01Display::setWindow(int16_t x0, int16_t y0, int16_t x1, int16_t y1) {
  (void)x0; (void)y0; (void)x1; (void)y1;
}
void Gc9a01Display::fillRect(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t color) {
  (void)x; (void)y; (void)w; (void)h; (void)color;
}
void Gc9a01Display::fillScreen(uint16_t color) { (void)color; }
void Gc9a01Display::fillCircle(int16_t cx, int16_t cy, int16_t r, uint16_t color) {
  (void)cx; (void)cy; (void)r; (void)color;
}
void Gc9a01Display::drawArc(int16_t cx, int16_t cy, int16_t r, int16_t thickness,
                            int start_deg, int end_deg, uint16_t color) {
  (void)cx; (void)cy; (void)r; (void)thickness; (void)start_deg; (void)end_deg; (void)color;
}
void Gc9a01Display::drawGlyph(int16_t x, int16_t y, char c, uint8_t scale, uint16_t color) {
  (void)x; (void)y; (void)c; (void)scale; (void)color;
}
void Gc9a01Display::drawTime(int16_t cx, int16_t cy, uint16_t seconds, uint16_t color) {
  (void)cx; (void)cy; (void)seconds; (void)color;
}
void Gc9a01Display::drawIcon(int16_t cx, int16_t cy, uint16_t color) {
  (void)cx; (void)cy; (void)color;
}
void Gc9a01Display::drawPresenceDots(int16_t cy, const OrbUiState& state) {
  (void)cy; (void)state;
}
}  // namespace orb

#endif  // ORB_ENABLE_DISPLAY
