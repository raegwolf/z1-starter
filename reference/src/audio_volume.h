#pragma once
#include <stdint.h>

// Shared z1/z1_volume preference: unsigned byte 0..10, default 10.
// Apply after mixing and before I2S. Keep a game's temporary mute independent.
namespace z1_audio {
constexpr uint8_t kDefaultVolume = 10;
inline uint8_t clampVolume(unsigned value) { return value > 10 ? 10 : value; }
inline int16_t scaleSample(int16_t sample, unsigned volume) {
  return int32_t(sample) * clampVolume(volume) / 10;
}
} // namespace z1_audio
