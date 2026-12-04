#include <Arduino.h>
#include <esp_heap_caps.h>
#include <esp_ota_ops.h>
#include <esp_system.h>
#include <Preferences.h>
#include "audio_volume.h"
#include "async_tft.h"
#include "controls.h"
#include "loader_return.h"

namespace {
AsyncTft display;
uint8_t* frames[2] = {};
unsigned back = 0;
bool frameReady = false;
JoystickAxis axes[4];
constexpr int kAxisPins[] = {JOYSTICK_LEFT_X, JOYSTICK_LEFT_Y,
                             JOYSTICK_RIGHT_X, JOYSTICK_RIGHT_Y};
Controls left = {}, right = {};
LoaderReturnGesture returnGesture;
uint8_t masterVolume = z1_audio::kDefaultVolume;

void setupControls() {
  analogReadResolution(12);
  for (int pin : kAxisPins) {
    pinMode(pin, INPUT);
    analogSetPinAttenuation(pin, ADC_11db);
  }
  pinMode(FIRE_LEFT, INPUT_PULLUP);
  pinMode(FIRE_LEFT_ALT, INPUT_PULLUP);
  pinMode(FIRE_RIGHT, INPUT_PULLUP);
  pinMode(FIRE_RIGHT_ALT, INPUT_PULLUP);
  Serial.println("[input] Leave both sticks released during calibration");
  uint32_t totals[4] = {};
  for (int sample = 0; sample < 32; ++sample) {
    for (int axis = 0; axis < 4; ++axis)
      totals[axis] += analogRead(kAxisPins[axis]);
    delay(2);
  }
  for (int axis = 0; axis < 4; ++axis)
    axes[axis].calibrate(totals[axis] / 32);
}

void updateControls() {
  int physical[4];
  for (int axis = 0; axis < 4; ++axis)
    physical[axis] = axes[axis].update(analogRead(kAxisPins[axis]));
  left = screenControls(physical[0], physical[1],
      digitalRead(FIRE_LEFT) == LOW || digitalRead(FIRE_LEFT_ALT) == LOW);
  right = screenControls(physical[2], physical[3],
      digitalRead(FIRE_RIGHT) == LOW || digitalRead(FIRE_RIGHT_ALT) == LOW);
}

void checkReturnToLoader(uint32_t now) {
  if (!returnGesture.update(left.fire, right.fire, now)) return;
  const auto* loader = esp_partition_find_first(ESP_PARTITION_TYPE_APP,
      ESP_PARTITION_SUBTYPE_APP_OTA_0, nullptr);
  // The OTA API validates the loader image before changing the boot choice.
  const esp_err_t result = loader ? esp_ota_set_boot_partition(loader) : ESP_ERR_NOT_FOUND;
  if (result != ESP_OK) {
    Serial.printf("[loader] Cannot select OTA0: %s; release both fire buttons to retry\n",
                  esp_err_to_name(result));
    return;
  }
  Serial.println("[loader] Both fire buttons held for 3 seconds; restarting into OTA0");
  Serial.flush();
  esp_restart();
}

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

// Replace this with your game's renderer. Even clear() only touches RAM.
void drawFrame(video::Rgb666Canvas& canvas, uint32_t now) {
  canvas.clear(video::rgb666(0, 0, 0));
  canvas.rect(0, 0, 160, 16, video::rgb666(252, 0, 0));
  canvas.rect(160, 0, 160, 16, video::rgb666(0, 252, 0));
  canvas.rect(320, 0, 160, 16, video::rgb666(0, 0, 252));
  canvas.rect((now / 8) % (video::kWidth - 24), 32, 24, 8, video::rgb666(252, 252, 252));
  drawStick(canvas, 120, left, video::rgb666(0, 252, 0));
  drawStick(canvas, 360, right, video::rgb666(0, 252, 252));
}
}  // namespace

void setup() {
  Serial.begin(115200);
  Serial.println("\nz1 reference: 480x320, rotation 3, RGB666 + direct PSRAM DMA");
  Preferences preferences;
  if (preferences.begin("z1", true)) {
    masterVolume = z1_audio::clampVolume(preferences.getUChar("z1_volume", z1_audio::kDefaultVolume));
    preferences.end();
  }
  // This starter has no audio track. Games must pass final PCM samples through
  // z1_audio::scaleSample(sample, masterVolume) before writing to I2S.
  Serial.printf("[audio] Master volume: %u/10 (0 is muted)\n", masterVolume);
  for (auto& frame : frames) {
    frame = static_cast<uint8_t*>(heap_caps_aligned_alloc(
        64, video::kFrameBytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    ESP_ERROR_CHECK(frame ? ESP_OK : ESP_ERR_NO_MEM);
  }
  setupControls();
  display.begin();
}

void loop() {
  static uint32_t lastInput = 0;
  const uint32_t now = millis();
  display.poll();
  if (now - lastInput >= 10) {
    lastInput = now;
    updateControls();  // Game simulation/input need not wait for a full refresh.
    checkReturnToLoader(now);
  }
  if (!frameReady) {
    video::Rgb666Canvas canvas{frames[back]};
    drawFrame(canvas, now);  // Draw next frame while previous frame transfers.
    frameReady = true;
  }
  if (!display.busy()) {
    // Queue all 15 PSRAM ranges now; reuse this buffer only after completion.
    display.presentRgb666(frames[back], 0, 0, video::kWidth, video::kHeight);
    back ^= 1;
    frameReady = false;
  }
  delay(1);  // Yield; never busy-wait for DMA or rewrite an in-flight frame.
}
