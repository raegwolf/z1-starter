#pragma once

#include <Arduino.h>
#include <driver/spi_master.h>
#include <esp_heap_caps.h>
#include <initializer_list>
#include "video.h"
#ifndef Z1_TFT_PSRAM_DMA
#define Z1_TFT_PSRAM_DMA 0
#endif
#if Z1_TFT_PSRAM_DMA
#ifndef SPI_TRANS_DMA_USE_PSRAM
#error "Direct PSRAM DMA requires an ESP-IDF SPI driver with SPI_TRANS_DMA_USE_PSRAM"
#endif
#ifndef Z1_TFT_DIRECT_MAX_BYTES
#define Z1_TFT_DIRECT_MAX_BYTES (256 * 240 * 3)
#endif
#endif

// One task owns every call and the dedicated SPI2 bus; no direct game drawing.
// Transaction descriptors and staging buffers outlive every queued transfer.
class AsyncTft {
 public:
  void begin();
  unsigned clockHz() const { return clockHz_; }
  unsigned directTransfers() const { return directTransfers_; }
  bool busy() const { return active_; }
  // Source and palette remain immutable until busy() becomes false. Regions
  // use panel coordinates; source points at their top-left pixel.
  void presentIndexed(const uint8_t* source, const uint8_t* rgb666,
                      int stride, int x, int y, int width, int height);
  // Packed, screen-ready R/G/B bytes (top six bits per channel). One async
  // viewport submission. With Z1_TFT_PSRAM_DMA this queues the original PSRAM
  // pointer ranges in prequeued DMA transactions; alignment failures never copy.
  // Otherwise the older SDK copies unchanged bytes into internal DMA chunks.
  // The first submission must cover the full panel, or follow a completed clear.
  void presentRgb666(const uint8_t* source, int x, int y, int width, int height);
  // Native solid fill, including startup borders.
  void clearRgb666(video::Rgb666 color = {});
  void poll();

 private:
  void command(uint8_t value, std::initializer_list<uint8_t> data = {});
  void transmit(const void* data, size_t bytes);
  void start(int x, int y, int width, int height);
  void finish();
  unsigned clockHz_ = 0, directTransfers_ = 0;
#if Z1_TFT_PSRAM_DMA
  // S3's 18-bit SPI length field caps each hardware transaction at 32 KiB.
  static constexpr unsigned kDirectSegmentBytes = 32768;
  static constexpr unsigned kDirectSlots = (Z1_TFT_DIRECT_MAX_BYTES + kDirectSegmentBytes - 1) / kDirectSegmentBytes;
  spi_transaction_t direct_[kDirectSlots] = {};
  unsigned directCount_ = 0, directCompleted_ = 0;
  bool directPending_ = false;
#endif
  spi_device_handle_t device_ = nullptr;
  struct Slot {
    uint8_t* bytes = nullptr;
    spi_transaction_t transaction = {};
    bool pending = false;
  } slots_[2];
  const uint8_t* indexed_ = nullptr;
  const uint8_t* palette_ = nullptr;
  const uint8_t* wire_ = nullptr;
  bool active_ = false;
  video::Rgb666 solid_ = {};
  int width_ = video::kWidth, height_ = video::kHeight, stride_ = video::kWidth;
  size_t nextPixel_ = 0;
  int pending_ = 0;
  bool displayEnabled_ = false;
};
