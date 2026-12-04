#pragma once
#include <cstddef>
#include <cstdint>
#include <cassert>

constexpr int OUTPUT = 1, HIGH = 1, LOW = 0;
constexpr int portMAX_DELAY = -1;
using esp_err_t = int;
constexpr esp_err_t ESP_OK = 0, ESP_ERR_TIMEOUT = 1, ESP_ERR_NO_MEM = 2;
#define ESP_ERROR_CHECK(value) assert((value) == ESP_OK)
void pinMode(int, int);
void digitalWrite(int, int);
void delay(int);
