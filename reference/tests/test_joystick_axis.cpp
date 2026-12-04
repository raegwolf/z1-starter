#include <cassert>
#include <cstdio>
#include <initializer_list>
#include "../src/joystick_axis.h"

static int settle(JoystickAxis& axis, int raw) {
  int value = 0;
  for (int i = 0; i < 80; ++i) value = axis.update(raw);
  return value;
}

int main() {
  for (int center : {1700, 1900, 2250, 2400}) {
    JoystickAxis axis;
    axis.calibrate(center);
    assert(axis.offset() == -center);
    assert(settle(axis, center) == 0);
    assert(settle(axis, center - 240) == 0);
    assert(settle(axis, center + 240) == 0);
    assert(settle(axis, 0) == -100);
    assert(settle(axis, 4095) == 100);
    assert(settle(axis, center) == 0);

    // Half the usable travel on either side must give the same fill despite
    // a biased centre and unequal positive/negative travel.
    assert(settle(axis, center + 240 + (4095 - center - 240) / 2) == 50);
    assert(settle(axis, (center - 240) / 2) == -50);
    int previous = -100;
    for (int raw = 0; raw <= 4095; raw += 13) {
      const int value = settle(axis, raw);
      assert(value >= previous && value >= -100 && value <= 100);
      previous = value;
    }
    axis.calibrate(center);
    const int first = axis.update(4095);
    assert(first > 0 && first < 100);  // Filtering softens a sudden step.
    assert(axis.update(-1) == 0);
  }
  // Extreme neutral readings must not divide by zero or overflow.
  JoystickAxis axis;
  axis.calibrate(0);
  assert(settle(axis, 0) == 0 && settle(axis, 4095) == 100);
  axis.calibrate(4095);
  assert(settle(axis, 4095) == 0 && settle(axis, 0) == -100);
  std::puts("PASS: biased centres, dead zone, progressive fill, endpoints and smoothing");
}
