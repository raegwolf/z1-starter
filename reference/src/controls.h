#pragma once

#include "joystick_axis.h"

struct Controls {
  int x;
  int y;
  bool fire;
};

// Input is calibrated/filtered in physical VRX/VRY order first.
inline Controls screenControls(int vrx, int vry, bool fire) {
  return {vry, -vrx, fire};
}
