#include "rfid.h"

#include <SPI.h>

#include "config.h"   // must come before the guard below

#if ORB_ENABLE_RFID
#include <MFRC522.h>
#endif

#include "orb_events.h"

namespace orb {

#if ORB_ENABLE_RFID

namespace {
MFRC522 g_rfid(PIN_RFID_SDA, PIN_RFID_RST);
char g_last_uid[12] = {0};
uint32_t g_last_uid_ms = 0;
TagHandler g_tag_handler = nullptr;
}  // namespace

void rfidBegin(TagHandler handler) {
  g_tag_handler = handler;
  SPI.begin(PIN_RFID_SCK, PIN_RFID_MISO, PIN_RFID_MOSI, PIN_RFID_SDA);
  g_rfid.PCD_Init();
  g_last_uid[0] = '\0';
}

void rfidLoop(uint32_t now_ms) {
  if (!g_rfid.PICC_IsNewCardPresent()) {
    return;
  }
  if (!g_rfid.PICC_ReadCardSerial()) {
    return;
  }

  char uid[12] = {0};
  for (byte i = 0; i < g_rfid.uid.size && (i * 2) + 2 < sizeof(uid); ++i) {
    snprintf(uid + (i * 2), 3, "%02X", g_rfid.uid.uidByte[i]);
  }

  bool repeat = (strcmp(uid, g_last_uid) == 0) &&
                (now_ms - g_last_uid_ms) < RFID_SAME_TAG_MS;

  g_rfid.PICC_HaltA();
  g_rfid.PCD_StopCrypto1();

  if (repeat) {
    return;
  }

  strncpy(g_last_uid, uid, sizeof(g_last_uid) - 1);
  g_last_uid[sizeof(g_last_uid) - 1] = '\0';
  g_last_uid_ms = now_ms;

  emitTag(uid, now_ms);
  if (g_tag_handler != nullptr) {
    g_tag_handler(uid);
  }
}

#else

void rfidBegin(TagHandler handler) { (void)handler; }
void rfidLoop(uint32_t now_ms) { (void)now_ms; }

#endif  // ORB_ENABLE_RFID

}  // namespace orb
