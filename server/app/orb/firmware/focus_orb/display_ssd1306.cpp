#include "display_ssd1306.h"

#include <math.h>

#include "config.h"

namespace orb {

namespace {

const int kCx = 64;
const int kCy = 32;
const int kMaskRadius = 31;

void copyTrunc(char* dst, size_t dst_len, const char* src, size_t max_chars) {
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

bool OrbDisplay::begin() {
#if !ORB_ENABLE_DISPLAY
  return false;
#else
  Wire.begin(PIN_OLED_SDA, PIN_OLED_SCL);
  Wire.setClock(400000);
  if (!oled_.begin(SSD1306_SWITCHCAPVCC, ORB_OLED_ADDR)) {
    ready_ = false;
    return false;
  }
  oled_.setTextColor(SSD1306_WHITE);
  oled_.cp437(true);
  oled_.clearDisplay();
  oled_.display();
  ready_ = true;
  return true;
#endif
}

void OrbDisplay::printLeft(const char* text, int x, int y, uint8_t size) {
  oled_.setTextSize(size);
  oled_.setCursor(x, y);
  oled_.print(text);
}

void OrbDisplay::printCentered(const char* text, int y, uint8_t size) {
  int width = (int)strlen(text) * 6 * size;
  int x = kCx - width / 2;
  if (x < 0) {
    x = 0;
  }
  printLeft(text, x, y, size);
}

void OrbDisplay::printScrollInside(const char* text, int y, uint8_t max_chars) {
  if (text == nullptr || text[0] == '\0') {
    return;
  }
  size_t len = strlen(text);
  char buf[24];
  if (len <= max_chars) {
    copyTrunc(buf, sizeof(buf), text, max_chars);
    printCentered(buf, y, 1);
    return;
  }
  // Gentle circular marquee every 450 ms inside the round chord.
  uint32_t step = (millis() / 450UL) % (len - max_chars + 3);
  size_t offset = step > (len - max_chars) ? 0 : step;
  copyTrunc(buf, sizeof(buf), text + offset, max_chars);
  printCentered(buf, y, 1);
}

void OrbDisplay::drawCheck(int cx, int cy) {
  for (int i = 0; i < 8; ++i) {
    int x = cx - 12 + i;
    int y = cy - 1 + i / 2;
    oled_.drawPixel(x, y, SSD1306_WHITE);
    oled_.drawPixel(x, y + 1, SSD1306_WHITE);
  }
  for (int i = 0; i < 12; ++i) {
    int x = cx - 4 + i;
    int y = cy + 3 - i;
    oled_.drawPixel(x, y, SSD1306_WHITE);
    oled_.drawPixel(x, y + 1, SSD1306_WHITE);
  }
}

void OrbDisplay::drawPauseBars(int cx, int cy) {
  oled_.fillRect(cx - 10, cy - 6, 6, 12, SSD1306_WHITE);
  oled_.fillRect(cx + 4, cy - 6, 6, 12, SSD1306_WHITE);
}

void OrbDisplay::drawProgress(uint16_t done, uint16_t total) {
  const int x = 39;
  const int y = 41;
  const int w = 50;
  const int h = 5;
  oled_.drawRect(x, y, w, h, SSD1306_WHITE);
  if (total == 0) {
    return;
  }
  int filled = (int)((uint32_t)done * (uint32_t)(w - 2) / (uint32_t)total);
  if (filled < 0) {
    filled = 0;
  }
  if (filled > w - 2) {
    filled = w - 2;
  }
  if (filled > 0) {
    oled_.fillRect(x + 1, y + 1, filled, h - 2, SSD1306_WHITE);
  }
}

void OrbDisplay::drawStatusIcons(const OrbViewModel& vm) {
  const int y = 48;
  const int box = 8;
  char label[2] = {0, 0};
  struct Icon {
    int x;
    char letter;
    bool on;
  };
  const bool tag_on = vm.tag_seen || vm.profile[0] != '\0';
  const Icon icons[3] = {
      {49, 'M', vm.voice},
      {60, 'P', vm.presence},
      {71, 'R', tag_on},
  };
  for (uint8_t i = 0; i < 3; ++i) {
    if (icons[i].on) {
      oled_.fillRect(icons[i].x, y, box, box, SSD1306_WHITE);
      oled_.setTextColor(SSD1306_BLACK);
    } else {
      oled_.drawRect(icons[i].x, y, box, box, SSD1306_WHITE);
      oled_.setTextColor(SSD1306_WHITE);
    }
    label[0] = icons[i].letter;
    printLeft(label, icons[i].x + 1, y + 1, 1);
    oled_.setTextColor(SSD1306_WHITE);
  }
}

void OrbDisplay::applyRoundMask() {
  // Mask out pixels outside radius kMaskRadius so the layout maps cleanly onto a round display.
  for (int y = 0; y < ORB_OLED_HEIGHT; ++y) {
    int dy = y - kCy;
    int r2 = kMaskRadius * kMaskRadius - dy * dy;
    if (r2 <= 0) {
      oled_.fillRect(0, y, ORB_OLED_WIDTH, 1, SSD1306_BLACK);
      continue;
    }
    int half = (int)floorf(sqrtf((float)r2));
    int left_end = kCx - half;
    int right_start = kCx + half + 1;
    if (left_end > 0) {
      oled_.fillRect(0, y, left_end, 1, SSD1306_BLACK);
    }
    if (right_start < ORB_OLED_WIDTH) {
      oled_.fillRect(right_start, y, ORB_OLED_WIDTH - right_start, 1, SSD1306_BLACK);
    }
  }
  oled_.drawCircle(kCx, kCy, kMaskRadius, SSD1306_WHITE);
}

void OrbDisplay::render(const OrbViewModel& vm) {
  if (!ready_) {
    return;
  }

  oled_.clearDisplay();
  oled_.setTextColor(SSD1306_WHITE);

  char line[24];

  switch (vm.state) {
    case ORB_IDLE: {
      oled_.fillRect(42, 7, 44, 10, SSD1306_WHITE);
      oled_.setTextColor(SSD1306_BLACK);
      printCentered("DOPAPAL", 8, 1);
      oled_.setTextColor(SSD1306_WHITE);
      printCentered("OK:START", 20, 1);
      if (vm.profile[0] != '\0') {
        printScrollInside(vm.profile, 30, 9);
      } else {
        printCentered("TAP TAG", 30, 1);
      }
      printCentered("IDLE", 40, 1);
      drawStatusIcons(vm);
      break;
    }

    case ORB_FOCUSING: {
      snprintf(line, sizeof(line), "FOC %u/%u", (unsigned)vm.step_index,
               (unsigned)vm.step_count);
      printCentered(line, 6, 1);
      printScrollInside(vm.task[0] != '\0' ? vm.task : vm.step, 15, 9);

      snprintf(line, sizeof(line), "%02u:%02u", (unsigned)(vm.remaining_sec / 60),
               (unsigned)(vm.remaining_sec % 60));
      printCentered(line, 25, 2);

      uint16_t done_sec = vm.step_total_sec > vm.remaining_sec ? (uint16_t)(vm.step_total_sec - vm.remaining_sec) : 0;
      drawProgress(done_sec, vm.step_total_sec);
      drawStatusIcons(vm);
      break;
    }

    case ORB_PAUSED: {
      oled_.fillRect(43, 6, 42, 10, SSD1306_WHITE);
      oled_.setTextColor(SSD1306_BLACK);
      printCentered("PAUSED", 7, 1);
      oled_.setTextColor(SSD1306_WHITE);

      drawPauseBars(kCx, 24);
      snprintf(line, sizeof(line), "%02u:%02u", (unsigned)(vm.remaining_sec / 60),
               (unsigned)(vm.remaining_sec % 60));
      printCentered(line, 33, 1);
      printScrollInside(vm.step, 41, 8);
      drawStatusIcons(vm);
      break;
    }

    case ORB_STEP_COMPLETE: {
      drawCheck(kCx, 18);
      printCentered("STEP DONE", 29, 1);
      printScrollInside(vm.hint[0] != '\0' ? vm.hint : vm.step, 39, 9);
      drawStatusIcons(vm);
      break;
    }

    case ORB_SESSION_COMPLETE: {
      drawCheck(kCx, 16);
      printCentered("DONE!", 28, 1);
      snprintf(line, sizeof(line), "%u MIN", (unsigned)vm.session_minutes);
      printCentered(line, 38, 1);
      drawStatusIcons(vm);
      break;
    }

    case ORB_ERROR:
    default: {
      oled_.fillRect(kCx - 2, 9, 5, 16, SSD1306_WHITE);
      oled_.fillRect(kCx - 2, 28, 5, 4, SSD1306_WHITE);
      printCentered("LINK ERR", 36, 1);
      printScrollInside(vm.hint, 45, 8);
      break;
    }
  }

  applyRoundMask();
  oled_.display();
}

}  // namespace orb
