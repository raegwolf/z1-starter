#pragma once
#include "../controls.h"
#include "../video.h"

// One instance per play session on the console and laptop.
class Game {
 public:
  void update(Controls leftStick, Controls rightStick, uint32_t elapsedMs) {
    (void)elapsedMs;
    left = leftStick;
    right = rightStick;
  }
  void draw(video::Rgb666Canvas& canvas, uint32_t now) const;

 private:
  Controls left{}, right{};
};
