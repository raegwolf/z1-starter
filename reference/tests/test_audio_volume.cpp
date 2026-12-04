#include "../src/audio_volume.h"
#include <cassert>
#include <cstdio>
int main() {
  using namespace z1_audio;
  assert(kDefaultVolume == 10);
  for (int level = 0; level <= 10; ++level) {
    assert(scaleSample(30000, level) == 3000 * level);
    assert(scaleSample(-30000, level) == -3000 * level);
    assert(scaleSample(0, level) == 0);
  }
  assert(scaleSample(INT16_MIN, 10) == INT16_MIN);
  assert(scaleSample(INT16_MAX, 10) == INT16_MAX);
  assert(scaleSample(INT16_MIN, 0) == 0);
  assert(scaleSample(INT16_MAX, 0) == 0);
  assert(clampVolume(255) == 10);
  assert(scaleSample(INT16_MIN, 255) == INT16_MIN);
  puts("PASS: master volume endpoints, mute, linear gain, signed PCM and invalid-value clamp");
}
