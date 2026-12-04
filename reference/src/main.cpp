#if defined(ARDUINO_ARCH_ESP32)
#include <Arduino.h>
#include <esp_heap_caps.h>
#include <esp_ota_ops.h>
#include <esp_system.h>
#include <Preferences.h>
#include "audio_volume.h"
#include "async_tft.h"
#include "game/game.h"
#include "loader_return.h"

namespace {
Game game;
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
    updateControls();  // Game simulation/input need not wait for a full refresh.
    checkReturnToLoader(now);
    game.update(left, right, now - lastInput);
    lastInput = now;
  }
  if (!frameReady) {
    video::Rgb666Canvas canvas{frames[back]};
    game.draw(canvas, now);  // Draw next frame while previous frame transfers.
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
#endif
