#include "game.h"

namespace {
void drawStick(video::Rgb666Canvas& canvas, int centerX, const Controls& input,
               video::Rgb666 color) {
  canvas.rect(centerX - 92, 68, 184, 184, video::rgb666(64, 64, 64));
  canvas.rect(centerX - 90, 70, 180, 180, video::rgb666(16, 16, 16));
  canvas.rect(centerX - 80, 159, 160, 2, video::rgb666(64, 64, 64));
  canvas.rect(centerX - 1, 80, 2, 160, video::rgb666(64, 64, 64));
  canvas.rect(centerX + input.x * 75 / 100 - 6,
              160 + input.y * 75 / 100 - 6, 12, 12, color);
  canvas.rect(centerX - 40, 270, 80, 24, input.fire ? color : video::rgb666(64, 64, 64));
}

}  // namespace

// Draw a complete frame into the reusable back buffer.
void Game::draw(video::Rgb666Canvas& canvas, uint32_t now) const {
  canvas.clear(video::rgb666(0, 0, 0));
  canvas.rect(0, 0, 160, 16, video::rgb666(252, 0, 0));
  canvas.rect(160, 0, 160, 16, video::rgb666(0, 252, 0));
  canvas.rect(320, 0, 160, 16, video::rgb666(0, 0, 252));
  canvas.rect((now / 8) % (video::kWidth - 24), 32, 24, 8, video::rgb666(252, 252, 252));
  drawStick(canvas, 120, left, video::rgb666(0, 252, 0));
  drawStick(canvas, 360, right, video::rgb666(0, 252, 252));
}
