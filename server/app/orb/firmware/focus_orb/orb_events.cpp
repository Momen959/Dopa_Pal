#include "orb_events.h"

#include "config.h"

namespace orb {

namespace {
const uint8_t kMaxLinks = 4;
Link* g_links[kMaxLinks] = {nullptr, nullptr, nullptr, nullptr};
uint8_t g_link_count = 0;
}  // namespace

void addLink(Link* link) {
  if (g_link_count < kMaxLinks && link != nullptr) {
    g_links[g_link_count++] = link;
  }
}

void emitEvent(const char* type, const String& fields) {
  String line = "{\"v\":1,\"type\":\"";
  line += type;
  line += "\",\"t\":";
  line += String(millis());
  if (fields.length() > 0) {
    line += ',';
    line += fields;
  }
  line += '}';
  for (uint8_t i = 0; i < g_link_count; ++i) {
    if (g_links[i] != nullptr) {
      g_links[i]->sendLine(line);
    }
  }
}

void emitBoot() {
  String f = "\"fw\":\"";
  f += ORB_FW_VERSION;
  f += "\",\"board\":\"esp32s3\"";
  emitEvent("hello", f);
}

void emitButton(const char* btn, const char* action, uint32_t now_ms) {
  (void)now_ms;
  String f = "\"btn\":\"";
  f += btn;
  f += "\",\"action\":\"";
  f += action;
  f += '"';
  emitEvent("button", f);
}

void emitMotion(const char* state, uint32_t now_ms) {
  (void)now_ms;
  String f = "\"state\":\"";
  f += state;
  f += '"';
  emitEvent("motion", f);
}

void emitTag(const char* uid_hex, uint32_t now_ms) {
  (void)now_ms;
  String f = "\"uid\":\"";
  f += uid_hex;
  f += '"';
  emitEvent("tag", f);
}

void emitVoice(const char* state, float level, float peak, uint32_t dur_ms, uint32_t now_ms) {
  (void)now_ms;
  String f = "\"state\":\"";
  f += state;
  f += "\",\"sr\":";
  f += String(VOICE_STREAM_RATE);
  f += ",\"level\":";
  f += String(level, 1);
  f += ",\"peak\":";
  f += String(peak, 1);
  f += ",\"duration_ms\":";
  f += String(dur_ms);
  emitEvent("voice", f);
}

void emitVoiceAudio(uint16_t sample_rate, const char* base64_pcm) {
  String f = "\"sr\":";
  f += String(sample_rate);
  f += ",\"fmt\":\"pcm16\",\"pcm\":\"";
  f += base64_pcm;
  f += '"';
  emitEvent("voice_audio", f);
}

void emitVoiceEnvelope(const char* state, float level, float peak, uint32_t dur_ms,
                       const String& bins_csv, uint32_t now_ms) {
  (void)now_ms;
  String f = "\"state\":\"";
  f += state;
  f += "\",\"sr\":";
  f += String(VOICE_STREAM_RATE);
  f += ",\"level\":";
  f += String(level, 1);
  f += ",\"peak\":";
  f += String(peak, 1);
  f += ",\"duration_ms\":";
  f += String(dur_ms);
  f += ",\"bins\":[";
  f += bins_csv;
  f += ']';
  emitEvent("voice", f);
}

void emitState(const char* state, const char* from, const char* reason,
               uint8_t step_index, uint8_t step_count, uint16_t remaining_sec,
               const char* task, const char* step, const char* profile) {
  String f = "\"state\":\"";
  f += state;
  f += "\",\"from\":\"";
  f += from;
  f += "\",\"reason\":\"";
  f += reason;
  f += "\",\"step_index\":";
  f += String(step_index);
  f += ",\"step_count\":";
  f += String(step_count);
  f += ",\"remaining_s\":";
  f += String(remaining_sec);
  f += ",\"task\":\"";
  f += task;
  f += "\",\"step\":\"";
  f += step;
  f += "\",\"profile\":\"";
  f += profile;
  f += '"';
  emitEvent("state", f);
}

void emitNamedEvent(const char* name, const char* detail) {
  String f = "\"name\":\"";
  f += name;
  f += "\",\"detail\":\"";
  f += detail;
  f += '"';
  emitEvent("event", f);
}

const char* stateName(uint8_t state) {
  switch (state) {
    case 0: return "idle";
    case 1: return "focusing";
    case 2: return "paused";
    case 3: return "step_complete";
    case 4: return "session_complete";
    default: return "error";
  }
}

void emitHeartbeat(uint32_t now_ms) {
  (void)now_ms;
  emitEvent("heartbeat", "");
}

}  // namespace orb
