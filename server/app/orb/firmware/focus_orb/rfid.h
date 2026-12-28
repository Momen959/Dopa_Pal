// MFRC522 tag reader. Emits "tag" with the UID as uppercase hex.
#pragma once
#include <Arduino.h>

namespace orb {
using TagHandler = void (*)(const char* uid_hex);

void rfidBegin(TagHandler handler = nullptr);
void rfidLoop(uint32_t now_ms);
}  // namespace orb
