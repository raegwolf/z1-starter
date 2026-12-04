#pragma once
#include <stdint.h>

// A continuous three-second hold of BOTH logical fire buttons. Release either
// button to reset/rearm; unsigned elapsed time also handles millis() wrapping.
class LoaderReturnGesture {
 public:
  bool update(bool left, bool right, uint32_t now) {
    if (!left || !right) {
      holding_ = fired_ = false;
      return false;
    }
    if (!holding_) {
      holding_ = true;
      started_ = now;
    }
    if (fired_ || uint32_t(now - started_) < 3000) return false;
    fired_ = true;
    return true;
  }
 private:
  bool holding_ = false, fired_ = false;
  uint32_t started_ = 0;
};
