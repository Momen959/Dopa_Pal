// Event plumbing: discrete events out to every attached link (USB serial and,
// when WiFi is up, the laptop bridge over TCP). One JSON object per line.
#pragma once
#include <Arduino.h>

namespace orb {

class Link {
 public:
  virtual ~Link() {}
  virtual void begin() {}
  virtual void loop() {}
  virtual bool connected() const { return true; }
  virtual void sendLine(const String& line) = 0;
  // Bridge-to-device traffic (ui / cue messages). Default: nothing to read.
  virtual bool readLine(String& out) { (void)out; return false; }
};

void addLink(Link* link);
void emitEvent(const char* type, const String& fields);
void emitBoot();

void emitButton(const char* btn, const char* action, uint32_t now_ms);
void emitMotion(const char* state, uint32_t now_ms);
void emitTag(const char* uid_hex, uint32_t now_ms);
void emitVoice(const char* state, float level, float peak, uint32_t dur_ms, uint32_t now_ms);
void emitVoiceAudio(uint16_t sample_rate, const char* base64_pcm);
void emitVoiceEnvelope(const char* state, float level, float peak, uint32_t dur_ms,
                       const String& bins_csv, uint32_t now_ms);
void emitHeartbeat(uint32_t now_ms);

// Session traffic. These are what the laptop bridge maps onto DopaPal calls.
void emitState(const char* state, const char* from, const char* reason,
               uint8_t step_index, uint8_t step_count, uint16_t remaining_sec,
               const char* task, const char* step, const char* profile);
void emitNamedEvent(const char* name, const char* detail);
const char* stateName(uint8_t state);

}  // namespace orb
