#include "net_link.h"

#include "config.h"

#if ORB_ENABLE_WIFI
#include <WiFi.h>
#endif

namespace orb {

#if ORB_ENABLE_WIFI

namespace {
WiFiClient g_client;
uint32_t g_next_attempt_ms = 0;
uint32_t g_backoff_ms = 1000;
bool g_wifi_started = false;
const uint32_t kMaxBackoffMs = 10000;
}  // namespace

void WifiLink::begin() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(ORB_WIFI_SSID, ORB_WIFI_PASS);
  g_wifi_started = true;
  g_next_attempt_ms = millis();
  rx_len_ = 0;
  just_connected_ = false;
}

bool WifiLink::connected() const { return g_client.connected(); }

bool WifiLink::consumeJustConnected() {
  if (!just_connected_) {
    return false;
  }
  just_connected_ = false;
  return true;
}

void WifiLink::connectIfNeeded(uint32_t now_ms) {
  if (g_client.connected()) {
    return;
  }
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }
  if ((int32_t)(now_ms - g_next_attempt_ms) < 0) {
    return;
  }
  if (g_client.connect(ORB_BRIDGE_HOST, ORB_BRIDGE_PORT)) {
    g_client.setNoDelay(true);
    g_backoff_ms = 1000;
    rx_len_ = 0;
    just_connected_ = true;
  } else {
    g_next_attempt_ms = now_ms + g_backoff_ms;
    g_backoff_ms = g_backoff_ms * 2 > kMaxBackoffMs ? kMaxBackoffMs : g_backoff_ms * 2;
  }
}

void WifiLink::loop() {
  uint32_t now = millis();
  if (!g_wifi_started) {
    return;
  }
  connectIfNeeded(now);
}

void WifiLink::sendLine(const String& line) {
  if (!g_client.connected()) {
    return;
  }
  g_client.print(line);
  g_client.print('\n');
}

bool WifiLink::readLine(String& out) {
  if (!g_client.connected()) {
    return false;
  }
  while (g_client.available() > 0) {
    int ch = g_client.read();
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
      rx_len_ = 0;
    }
  }
  return false;
}

#else

void WifiLink::begin() {}
void WifiLink::loop() {}
bool WifiLink::connected() const { return false; }
bool WifiLink::consumeJustConnected() { return false; }
void WifiLink::sendLine(const String& line) { (void)line; }
bool WifiLink::readLine(String& out) { (void)out; return false; }

#endif  // ORB_ENABLE_WIFI

}  // namespace orb
