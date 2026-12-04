#include <cassert>
#include <cstdio>
#include <vector>
#include "../src/video.h"
#include "../src/controls.h"

int main() {
  // Native packed RGB666 clipping, channel order and low-bit masking.
  std::vector<uint8_t> wire(video::kFrameBytes + 2, 0xAB);
  video::Rgb666Canvas native{wire.data() + 1};
  native.clear(video::rgb666(0, 0, 0));
  native.rect(-5, -5, 10, 10, video::rgb666(255, 131, 7));
  native.rect(478, 318, 10, 10, video::rgb666(3, 254, 129));
  native.rect(500, 10, 4, 4, video::rgb666(255, 255, 255));
  native.rect(-100, 10, 4, 4, video::rgb666(255, 255, 255));
  native.rect(10, 400, 4, 4, video::rgb666(255, 255, 255));
  native.rect(10, -100, 4, 4, video::rgb666(255, 255, 255));
  native.rect(10, 10, 0, 2, video::rgb666(255, 255, 255));
  for (int y = 0; y < video::kHeight; ++y)
    for (int x = 0; x < video::kWidth; ++x) {
      const auto expected = x < 5 && y < 5 ? video::rgb666(252, 128, 4) :
          x >= 478 && y >= 318 ? video::rgb666(0, 252, 128) : video::rgb666(0, 0, 0);
      const auto* pixel = native.pixels + (y * video::kWidth + x) * 3;
      assert(pixel[0] == expected.r && pixel[1] == expected.g && pixel[2] == expected.b);
    }
  assert(wire.front() == 0xAB && wire.back() == 0xAB);

  // All directions, centre, diagonals and fire on each installed stick.
  for (int stick = 0; stick < 2; ++stick) {
    const int physical[][2] = {{0,100}, {0,-100}, {-100,0}, {100,0}, {0,0}, {-50,75}};
    const int screen[][2] = {{100,0}, {-100,0}, {0,100}, {0,-100}, {0,0}, {75,50}};
    for (int i = 0; i < 6; ++i) {
      const auto state = screenControls(physical[i][0], physical[i][1], stick == 1);
      assert(state.x == screen[i][0] && state.y == screen[i][1]);
      assert(state.fire == (stick == 1));
    }
  }
  puts("Video bounds, wire colors and screen controls passed");
}
