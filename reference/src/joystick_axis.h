#pragma once

// Same centering, dead zone and 3:1 smoothing approach as Descent's ESP32
// joystick_input.c, with output expressed as signed fill percentage.
class JoystickAxis {
 public:
  void calibrate(int center) {
    offset_ = -center;
    filtered_ = center;
  }

  int offset() const { return offset_; }

  int update(int raw) {
    if (raw < 0) return 0;  // Unassigned input.
    filtered_ = (filtered_ * 3 + raw) / 4;
    const int delta = filtered_ + offset_;
    const int distance = delta < 0 ? -delta : delta;
    if (distance <= kDeadZone) return 0;

    // Each side has a different range when the measured centre is off-axis.
    const int available = (delta > 0 ? 4095 + offset_ : -offset_) - kDeadZone;
    if (available <= 0) return delta > 0 ? 100 : -100;
    // Round so smoothing's last few ADC counts can still show a full box.
    int percent = ((distance - kDeadZone) * 100 + available / 2) / available;
    if (percent > 100) percent = 100;
    return delta > 0 ? percent : -percent;
  }

 private:
  static constexpr int kDeadZone = 240;
  int offset_ = -2048;
  int filtered_ = 2048;
};
