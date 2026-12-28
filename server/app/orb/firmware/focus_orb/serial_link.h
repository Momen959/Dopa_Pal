// USB serial link: one JSON object per line at 115200. Non-blocking line reader.
#pragma once
#include <Arduino.h>

#include "orb_events.h"

namespace orb {

class SerialLink : public Link {
 public:
  void begin() override;
  void sendLine(const String& line) override;
  bool readLine(String& out) override;

 private:
  static const size_t kRxCap = 512;
  char rx_buf_[kRxCap] = {0};
  size_t rx_len_ = 0;
};

}  // namespace orb
