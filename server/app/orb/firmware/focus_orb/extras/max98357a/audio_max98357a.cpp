#include "audio_max98357a.h"

#include <driver/i2s.h>

#include "config.h"

#if ORB_ENABLE_AUDIO

namespace orb {

namespace {

const int kSampleRate = 22050;

struct ToneStep {
  float freq_hz;
  uint16_t ms;
};

// Cue patterns. Short, quiet, distinguishable; nothing that needs a file.
struct CuePattern {
  OrbCue cue;
  const ToneStep* steps;
  uint8_t count;
};

const ToneStep kStart[] = {{660.0f, 80}, {880.0f, 140}};
const ToneStep kPause[] = {{440.0f, 90}, {330.0f, 130}};
const ToneStep kResume[] = {{440.0f, 70}, {660.0f, 70}, {880.0f, 130}};
const ToneStep kComplete[] = {{880.0f, 90}, {1174.0f, 90}, {1568.0f, 170}};
const ToneStep kNext[] = {{660.0f, 70}, {880.0f, 70}};
const ToneStep kHelp[] = {{523.0f, 120}, {523.0f, 120}};
const ToneStep kError[] = {{220.0f, 220}};
const ToneStep kTimeUp[] = {{988.0f, 120}, {988.0f, 120}, {988.0f, 220}};
const ToneStep kNudge[] = {{392.0f, 90}, {392.0f, 90}};

const CuePattern kPatterns[] = {
    {ORB_CUE_START, kStart, sizeof(kStart) / sizeof(kStart[0])},
    {ORB_CUE_PAUSE, kPause, sizeof(kPause) / sizeof(kPause[0])},
    {ORB_CUE_RESUME, kResume, sizeof(kResume) / sizeof(kResume[0])},
    {ORB_CUE_COMPLETE, kComplete, sizeof(kComplete) / sizeof(kComplete[0])},
    {ORB_CUE_NEXT, kNext, sizeof(kNext) / sizeof(kNext[0])},
    {ORB_CUE_HELP, kHelp, sizeof(kHelp) / sizeof(kHelp[0])},
    {ORB_CUE_ERROR, kError, sizeof(kError) / sizeof(kError[0])},
    {ORB_CUE_TIME_UP, kTimeUp, sizeof(kTimeUp) / sizeof(kTimeUp[0])},
    {ORB_CUE_NUDGE, kNudge, sizeof(kNudge) / sizeof(kNudge[0])},
};

}  // namespace

bool Max98357aAudio::begin() {
  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX);
  cfg.sample_rate = kSampleRate;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;  // MAX98357A is mono
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  cfg.dma_buf_count = 8;
  cfg.dma_buf_len = 256;
  cfg.use_apll = false;
  cfg.tx_desc_auto_clear = true;

  if (i2s_driver_install(I2S_NUM_1, &cfg, 0, nullptr) != ESP_OK) {
    return false;
  }

  i2s_pin_config_t pins = {};
  pins.bck_io_num = PIN_AMP_BCLK;
  pins.ws_io_num = PIN_AMP_LRC;
  pins.data_out_num = PIN_AMP_DIN;
  pins.data_in_num = I2S_PIN_NO_CHANGE;
  if (i2s_set_pin(I2S_NUM_1, &pins) != ESP_OK) {
    return false;
  }

  i2s_zero_dma_buffer(I2S_NUM_1);
  ready_ = true;
  return true;
}

void Max98357aAudio::writeSilence(uint16_t duration_ms) {
  if (!ready_) {
    return;
  }
  const int frames = (kSampleRate * duration_ms) / 1000;
  int16_t block[128] = {0};
  int remaining = frames;
  while (remaining > 0) {
    int chunk = remaining > 128 ? 128 : remaining;
    size_t written = 0;
    i2s_write(I2S_NUM_1, block, chunk * sizeof(int16_t), &written, portMAX_DELAY);
    remaining -= chunk;
  }
}

void Max98357aAudio::writeTone(float freq_hz, uint16_t duration_ms, float gain) {
  if (!ready_) {
    return;
  }
  const int total = (kSampleRate * duration_ms) / 1000;
  const float two_pi = 6.2831853f;
  const float step = two_pi * freq_hz / (float)kSampleRate;
  // 5 ms fade in/out keeps the speaker from clicking.
  const int fade = (kSampleRate * 5) / 1000;

  int16_t block[128];
  float phase = 0.0f;
  int produced = 0;
  while (produced < total) {
    int chunk = total - produced > 128 ? 128 : total - produced;
    for (int i = 0; i < chunk; ++i) {
      float env = 1.0f;
      int pos = produced + i;
      if (pos < fade) {
        env = (float)pos / (float)fade;
      } else if (pos > total - fade) {
        env = (float)(total - pos) / (float)fade;
      }
      block[i] = (int16_t)(sinf(phase) * env * gain * 32767.0f);
      phase += step;
      if (phase > two_pi) {
        phase -= two_pi;
      }
    }
    size_t written = 0;
    i2s_write(I2S_NUM_1, block, chunk * sizeof(int16_t), &written, portMAX_DELAY);
    produced += chunk;
  }
}

void Max98357aAudio::play(OrbCue cue) {
  if (!ready_ || cue == ORB_CUE_NONE) {
    return;
  }
  pending_ = cue;
  busy_ = true;
}

void Max98357aAudio::loop() {
  if (!busy_ || pending_ == ORB_CUE_NONE) {
    return;
  }
  const CuePattern* pattern = nullptr;
  for (size_t i = 0; i < sizeof(kPatterns) / sizeof(kPatterns[0]); ++i) {
    if (kPatterns[i].cue == pending_) {
      pattern = &kPatterns[i];
      break;
    }
  }
  pending_ = ORB_CUE_NONE;
  busy_ = false;
  if (pattern == nullptr) {
    return;
  }
  for (uint8_t i = 0; i < pattern->count; ++i) {
    writeTone(pattern->steps[i].freq_hz, pattern->steps[i].ms, 0.18f);
    writeSilence(20);
  }
}

}  // namespace orb

#else  // ORB_ENABLE_AUDIO

namespace orb {
bool Max98357aAudio::begin() { return false; }
void Max98357aAudio::play(OrbCue cue) { (void)cue; }
void Max98357aAudio::loop() {}
void Max98357aAudio::writeTone(float freq_hz, uint16_t duration_ms, float gain) {
  (void)freq_hz; (void)duration_ms; (void)gain;
}
void Max98357aAudio::writeSilence(uint16_t duration_ms) { (void)duration_ms; }
}  // namespace orb

#endif  // ORB_ENABLE_AUDIO
