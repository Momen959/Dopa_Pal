#include "serial_link.h"

#include "config.h"

namespace orb {

void SerialLink::begin() {
  Serial.begin(ORB_SERIAL_BAUD);
  rx_len_ = 0;
}

void SerialLink::sendLine(const String& line) {
  Serial.println(line);
}

bool SerialLink::readLine(String& out) {
  while (Serial.available() > 0) {
    int ch = Serial.read();
    if (ch < 0) {
      break;
    }
    if (ch == '\r') {
      continue;
    }
    if (ch == '\n') {
      if (rx_len_ == 0) {
        continue;
      }
      rx_buf_[rx_len_] = '\0';
      out = String(rx_buf_);
      out.trim();
      rx_len_ = 0;
      return out.length() > 0;
    }
    if (rx_len_ + 1 < kRxCap) {
      rx_buf_[rx_len_++] = (char)ch;
    } else {
      // Drop overlong corrupt line and wait cleanly for the next newline.
      rx_len_ = 0;
    }
  }
  return false;
}

}  // namespace orb
