// WiFi link to the laptop bridge: one JSON object per line over TCP.
// Non-blocking line reader + connect/reconnect notification.
#pragma once
#include <Arduino.h>

#include "orb_events.h"

namespace orb {

class WifiLink : public Link {
 public:
  void begin() override;
  void loop() override;
  bool connected() const override;
  bool consumeJustConnected();
  void sendLine(const String& line) override;
  bool readLine(String& out) override;

 private:
  void connectIfNeeded(uint32_t now_ms);

  static const size_t kRxCap = 512;
  char rx_buf_[kRxCap] = {0};
  size_t rx_len_ = 0;
  bool just_connected_ = false;
};

}  // namespace orb
