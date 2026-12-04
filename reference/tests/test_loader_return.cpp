#include <cassert>
#include <cstdio>
#include "../src/loader_return.h"

int main() {
  LoaderReturnGesture gesture;
  assert(!gesture.update(true, false, 0));
  assert(!gesture.update(true, true, 100));
  assert(!gesture.update(true, true, 3099));
  assert(gesture.update(true, true, 3100));
  assert(!gesture.update(true, true, 7000));
  assert(!gesture.update(false, true, 7010));
  assert(!gesture.update(true, true, 7020));
  assert(!gesture.update(true, false, 10019));
  assert(!gesture.update(true, true, 10020));
  assert(!gesture.update(true, true, 13019));
  assert(gesture.update(true, true, 13020));
  LoaderReturnGesture wrap;
  assert(!wrap.update(true, true, UINT32_MAX-999));
  assert(!wrap.update(true, true, 1999));
  assert(wrap.update(true, true, 2000));
  std::puts("PASS: 3-second dual-fire hold, release/rearm, single activation and clock wrap");
}
