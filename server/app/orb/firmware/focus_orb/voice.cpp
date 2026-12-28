#include "voice.h"

#include <driver/i2s.h>

#include "config.h"
#include "orb_events.h"

namespace orb {

namespace {

bool g_ready = false;
bool g_active = false;
float g_level = 0.0f;
float g_peak = 0.0f;
float g_dc_prev_x = 0.0f;
float g_dc_prev_y = 0.0f;
uint32_t g_started_ms = 0;
uint32_t g_last_voice_ms = 0;
uint32_t g_envelope_slices = 0;

// Envelope: 8 time slices of the current utterance, peak amplitude per slice.
const uint8_t kBinCount = 8;
uint8_t g_bins[kBinCount] = {0};
uint32_t g_bin_index = 0;

#if ORB_STREAM_AUDIO
const size_t kPreRollSamples = (VOICE_STREAM_RATE * VOICE_PRE_ROLL_MS) / 1000;       // 1,920 samples (~3.8 KB)
const size_t kMaxCaptureSamples = (VOICE_STREAM_RATE * VOICE_MAX_UTTERANCE_MS) / 1000;  // 20,000 samples (40 KB)

int16_t g_preroll[kPreRollSamples] = {0};
size_t g_preroll_head = 0;
size_t g_preroll_filled = 0;

int16_t g_capture[kMaxCaptureSamples] = {0};
size_t g_write_pos = 0;
size_t g_drain_pos = 0;
bool g_stop_pending = false;
uint32_t g_end_duration_ms = 0;
float g_end_level = 0.0f;
float g_end_peak = 0.0f;
uint32_t g_last_tx_ms = 0;

void pushPreRoll(int16_t sample) {
  g_preroll[g_preroll_head] = sample;
  g_preroll_head = (g_preroll_head + 1) % kPreRollSamples;
  if (g_preroll_filled < kPreRollSamples) {
    ++g_preroll_filled;
  }
}

void copyPreRollToCapture() {
  g_write_pos = 0;
  g_drain_pos = 0;
  if (g_preroll_filled == 0) {
    return;
  }
  size_t start = (g_preroll_head + kPreRollSamples - g_preroll_filled) % kPreRollSamples;
  for (size_t i = 0; i < g_preroll_filled && g_write_pos < kMaxCaptureSamples; ++i) {
    g_capture[g_write_pos++] = g_preroll[(start + i) % kPreRollSamples];
  }
  g_preroll_filled = 0;
  g_preroll_head = 0;
}

void appendCaptureSample(int16_t sample) {
  if (g_write_pos < kMaxCaptureSamples) {
    g_capture[g_write_pos++] = sample;
  }
}

size_t base64Encode(const uint8_t* src, size_t len, char* dst, size_t dst_cap) {
  static const char kB64[] =
      "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  size_t i = 0;
  size_t o = 0;
  while (i + 3 <= len && (o + 4) < dst_cap) {
    uint32_t triple = ((uint32_t)src[i] << 16) | ((uint32_t)src[i + 1] << 8) | src[i + 2];
    dst[o++] = kB64[(triple >> 18) & 0x3F];
    dst[o++] = kB64[(triple >> 12) & 0x3F];
    dst[o++] = kB64[(triple >> 6) & 0x3F];
    dst[o++] = kB64[triple & 0x3F];
    i += 3;
  }
  size_t tail = len - i;
  if (tail > 0 && (o + 4) < dst_cap) {
    uint32_t triple = ((uint32_t)src[i] << 16) | (tail > 1 ? ((uint32_t)src[i + 1] << 8) : 0);
    dst[o++] = kB64[(triple >> 18) & 0x3F];
    dst[o++] = kB64[(triple >> 12) & 0x3F];
    dst[o++] = tail > 1 ? kB64[(triple >> 6) & 0x3F] : '=';
    dst[o++] = '=';
  }
  dst[o] = '\0';
  return o;
}
#endif

void resetEnvelope() {
  for (uint8_t i = 0; i < kBinCount; ++i) {
    g_bins[i] = 0;
  }
  g_bin_index = 0;
  g_envelope_slices = 0;
}

void pushBin(uint16_t amplitude) {
  uint8_t scaled = amplitude > 255 ? 255 : (uint8_t)amplitude;
  if (scaled > g_bins[g_bin_index]) {
    g_bins[g_bin_index] = scaled;
  }
  ++g_envelope_slices;
  if (g_envelope_slices % 6 == 0 && g_bin_index + 1 < kBinCount) {
    ++g_bin_index;
  }
}

String binsJson() {
  String out;
  for (uint8_t i = 0; i < kBinCount; ++i) {
    if (i > 0) {
      out += ',';
    }
    out += String(g_bins[i]);
  }
  return out;
}

inline int16_t clampInt16(int32_t v) {
  if (v > 32767) return 32767;
  if (v < -32768) return -32768;
  return (int16_t)v;
}

}  // namespace

void voiceBegin() {
  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX);
  cfg.sample_rate = MIC_SAMPLE_RATE;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;  // INMP441 L/R tied to GND
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  cfg.dma_buf_count = MIC_DMA_BUF_COUNT;
  cfg.dma_buf_len = MIC_DMA_BUF_LEN;
  cfg.use_apll = false;
  cfg.tx_desc_auto_clear = false;

  if (i2s_driver_install(I2S_NUM_0, &cfg, 0, nullptr) != ESP_OK) {
    return;
  }

  i2s_pin_config_t pins = {};
  pins.bck_io_num = PIN_MIC_SCK;
  pins.ws_io_num = PIN_MIC_WS;
  pins.data_out_num = I2S_PIN_NO_CHANGE;
  pins.data_in_num = PIN_MIC_SD;
  if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) {
    return;
  }

  i2s_zero_dma_buffer(I2S_NUM_0);
  resetEnvelope();
  g_started_ms = millis();
  g_last_voice_ms = g_started_ms;
  g_ready = true;
}

void voiceLoop(uint32_t now_ms) {
  if (!g_ready) {
    return;
  }

  static int32_t raw_samples[128];
  static int32_t samples[128];
  for (uint8_t reads = 0; reads < 4; ++reads) {
    size_t bytes_read = 0;
    if (i2s_read(I2S_NUM_0, raw_samples, sizeof(raw_samples), &bytes_read, 0) != ESP_OK) {
      break;
    }
    const size_t count = bytes_read / sizeof(int32_t);
    if (count == 0) {
      break;
    }

    double sum_sq = 0.0;
    int32_t peak = 0;
    for (size_t i = 0; i < count; ++i) {
      float x = (float)(raw_samples[i] >> 14);  // 24-bit INMP441 sample scaled to 16-bit range
      float y = x - g_dc_prev_x + 0.995f * g_dc_prev_y;  // 1st-order DC blocker removes MEMS offset
      g_dc_prev_x = x;
      g_dc_prev_y = y;
      int32_t s = (int32_t)y;
      samples[i] = s;
      sum_sq += (double)s * (double)s;
      int32_t mag = s < 0 ? -s : s;
      if (mag > peak) {
        peak = mag;
      }
    }

    float rms = (float)sqrt(sum_sq / (double)count);
    g_level = (g_level * 0.7f) + (rms * 0.3f);
    if ((float)peak > g_peak) {
      g_peak = (float)peak;
    }

#if ORB_STREAM_AUDIO
    // Downsample 16 kHz -> 8 kHz with 2-sample boxcar average, only stored in RAM until VAD fires.
    for (size_t i = 0; i + 1 < count; i += 2) {
      int16_t pcm8 = clampInt16((samples[i] + samples[i + 1]) >> 1);
      if (g_active) {
        appendCaptureSample(pcm8);
      } else if (!g_stop_pending) {
        pushPreRoll(pcm8);
      }
    }

    if (!g_active && !g_stop_pending && g_level >= VAD_START_RMS) {
      g_active = true;
      g_started_ms = now_ms;
      g_last_voice_ms = now_ms;
      g_peak = (float)peak;
      resetEnvelope();
      copyPreRollToCapture();
      emitVoice("start", g_level, g_peak, 0, now_ms);
    } else if (g_active) {
      pushBin((uint16_t)(peak >> 6));
      if (g_level >= VAD_STOP_RMS) {
        g_last_voice_ms = now_ms;
      }
      uint32_t elapsed = now_ms - g_started_ms;
      bool silence_ended = (now_ms - g_last_voice_ms) >= VAD_HANGOVER_MS;
      bool cap_reached = (elapsed >= VOICE_MAX_UTTERANCE_MS) || (g_write_pos >= kMaxCaptureSamples);
      if (silence_ended || cap_reached) {
        g_active = false;
        if (elapsed < VAD_MIN_SPEECH_MS) {
          g_write_pos = 0;
          g_drain_pos = 0;
          g_stop_pending = false;
          g_peak = 0.0f;
          resetEnvelope();
        } else {
          g_stop_pending = true;
          g_end_duration_ms = elapsed;
          g_end_level = g_level;
          g_end_peak = g_peak;
        }
      }
    }
#else
    if (!g_active && g_level >= VAD_START_RMS) {
      g_active = true;
      g_started_ms = now_ms;
      g_last_voice_ms = now_ms;
      g_peak = (float)peak;
      resetEnvelope();
      emitVoice("start", g_level, g_peak, 0, now_ms);
    } else if (g_active) {
      pushBin((uint16_t)(peak >> 6));
      if (g_level >= VAD_STOP_RMS) {
        g_last_voice_ms = now_ms;
      } else if ((now_ms - g_last_voice_ms) >= VAD_HANGOVER_MS) {
        uint32_t duration = now_ms - g_started_ms;
        g_active = false;
        if (duration >= VAD_MIN_SPEECH_MS) {
          emitVoiceEnvelope("stop", g_level, g_peak, duration, binsJson(), now_ms);
        }
        g_peak = 0.0f;
        resetEnvelope();
      }
    }
#endif
  }

#if ORB_STREAM_AUDIO
  // Non-blocking chunked drain of VAD-gated audio frames (zero traffic when silent).
  // Drain if UART FIFO has room OR after fallback interval so WiFi-only setups never stall.
  if (g_drain_pos < g_write_pos && (now_ms - g_last_tx_ms) >= VOICE_TX_PACE_MS) {
    if (Serial.availableForWrite() >= 64 || (now_ms - g_last_tx_ms) >= (VOICE_TX_PACE_MS * 2)) {
      size_t remain = g_write_pos - g_drain_pos;
      size_t batch = remain > VOICE_CHUNK_SAMPLES ? VOICE_CHUNK_SAMPLES : remain;
      static char b64_buf[((VOICE_CHUNK_SAMPLES * 2 + 2) / 3) * 4 + 4];
      base64Encode(reinterpret_cast<const uint8_t*>(&g_capture[g_drain_pos]),
                   batch * sizeof(int16_t), b64_buf, sizeof(b64_buf));
      emitVoiceAudio(VOICE_STREAM_RATE, b64_buf);
      g_drain_pos += batch;
      g_last_tx_ms = now_ms;
    }
  }

  if (g_stop_pending && g_drain_pos >= g_write_pos) {
    g_stop_pending = false;
    g_write_pos = 0;
    g_drain_pos = 0;
    emitVoiceEnvelope("stop", g_end_level, g_end_peak, g_end_duration_ms, binsJson(), now_ms);
    g_peak = 0.0f;
    resetEnvelope();
  }
#endif
}

float voiceLevel() { return g_level; }

bool voiceActive() { return g_active; }

}  // namespace orb
