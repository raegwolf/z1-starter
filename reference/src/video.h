#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>

namespace video {
constexpr int kWidth = 480;
constexpr int kHeight = 320;
constexpr int kBlockRows = 8;
constexpr size_t kPixels = kWidth * kHeight;
constexpr size_t kFrameBytes = kPixels * 3;
constexpr size_t kBlockBytes = kWidth * kBlockRows * 3;
static_assert(kHeight % kBlockRows == 0, "Use whole blocks");
static_assert(kBlockBytes % 4 == 0, "DMA lengths must be word aligned");

// Native ILI9488 wire colour: six significant high bits per channel.
struct Rgb666 {
  uint8_t r, g, b;
};
constexpr Rgb666 rgb666(uint8_t r, uint8_t g, uint8_t b) {
  return {uint8_t(r & 0xfc), uint8_t(g & 0xfc), uint8_t(b & 0xfc)};
}

// Render straight into a packed RGB666 back buffer; no conversion at present.
struct Rgb666Canvas {
  uint8_t* pixels;

  void clear(Rgb666 color) { rect(0, 0, kWidth, kHeight, color); }

  void rect(int x, int y, int width, int height, Rgb666 color) {
    const int right = std::min(kWidth, x + width);
    const int bottom = std::min(kHeight, y + height);
    const int left = std::max(0, x);
    if (right <= left) return;
    for (int row = std::max(0, y); row < bottom; ++row) {
      uint8_t* dest = pixels + (row * kWidth + left) * 3;
      for (int col = left; col < right; ++col) {
        *dest++ = color.r; *dest++ = color.g; *dest++ = color.b;
      }
    }
  }
};

}  // namespace video
