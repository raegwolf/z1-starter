#pragma once

#include <cstdint>

// Controller protocol, defined from the ILI Technology ILI9488 datasheet v100.
// Section/page references below refer to the printed datasheet page numbers.
// https://files.waveshare.com/upload/2/2d/ILI9488_Data_Sheet.pdf
namespace ili9488 {
constexpr uint8_t kSleepOut = 0x11;       // 5.2.13, p166
constexpr uint8_t kNormalMode = 0x13;     // 5.2.15, p168
constexpr uint8_t kInversionOff = 0x20;   // 5.2.16, p169
constexpr uint8_t kDisplayOff = 0x28;     // 5.2.20, p173
constexpr uint8_t kDisplayOn = 0x29;      // 5.2.21, p174
constexpr uint8_t kColumnAddress = 0x2A;  // 5.2.22, p175
constexpr uint8_t kPageAddress = 0x2B;    // 5.2.23, p177
constexpr uint8_t kMemoryWrite = 0x2C;    // 5.2.24, p179
constexpr uint8_t kMemoryAccess = 0x36;   // 5.2.30, p192
constexpr uint8_t kPixelFormat = 0x3A;    // 5.2.34, p200
constexpr uint8_t kDisplayFunction = 0xB6; // 5.3.7, p228-231

constexpr uint8_t kMirrorY = 1u << 7;
constexpr uint8_t kMirrorX = 1u << 6;
constexpr uint8_t kExchangeAxes = 1u << 5;
constexpr uint8_t kBgr = 1u << 3;
constexpr uint8_t kLandscape180 = kMirrorY | kMirrorX | kExchangeAxes | kBgr;
// COLMOD: DBI bits [2:0], 0b110 = 18 bits per pixel. DPI is unused (SPI).
constexpr uint8_t kRgb666 = 6u;
// DISCTRL: internal-clock GRAM mode, standard scan direction, 480 gate lines.
constexpr uint8_t kGramMode = 0x02;
constexpr uint8_t kStandardScan = 0x02;
constexpr uint8_t kGateLines480 = 480 / 8 - 1;

// Section 13.4, p308-309: RESX low >=10 us; allow 120 ms after release
// before SLPOUT, including when resetting a controller that was already awake.
constexpr int kResetPulseMs = 10;
constexpr int kResetRecoveryMs = 120;
// Section 5.2.13 requires >=5 ms after SLPOUT. Allow 120 ms for startup.
constexpr int kWakeMs = 120;
}  // namespace ili9488
