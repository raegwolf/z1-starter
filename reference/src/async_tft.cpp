#include "async_tft.h"
#include "ili9488.h"
#include <cassert>
#include <cstring>
#if Z1_TFT_PSRAM_DMA
#include <esp_memory_utils.h>
#endif

void AsyncTft::transmit(const void* data, size_t bytes) {
  spi_transaction_t transaction = {};
  transaction.length = bytes * 8;
  transaction.tx_buffer = data;
  ESP_ERROR_CHECK(spi_device_polling_transmit(device_, &transaction));
}

void AsyncTft::command(uint8_t value, std::initializer_list<uint8_t> data) {
  // Commands are only sent with the asynchronous queue completely drained.
  digitalWrite(TFT_DC, LOW);
  transmit(&value, 1);
  digitalWrite(TFT_DC, HIGH);
  if (data.size()) transmit(data.begin(), data.size());
}

void AsyncTft::begin() {
  pinMode(TFT_CS, OUTPUT);
  digitalWrite(TFT_CS, HIGH);
  pinMode(TFT_DC, OUTPUT);
  digitalWrite(TFT_DC, HIGH);
  pinMode(TFT_RST, OUTPUT);
  digitalWrite(TFT_RST, LOW);
  delay(ili9488::kResetPulseMs);
  digitalWrite(TFT_RST, HIGH);
  delay(ili9488::kResetRecoveryMs);

  spi_bus_config_t bus = {};
  bus.mosi_io_num = TFT_MOSI;
  bus.miso_io_num = TFT_MISO;
  bus.sclk_io_num = TFT_SCK;
  bus.quadwp_io_num = bus.quadhd_io_num = -1;
  bus.data4_io_num = bus.data5_io_num = -1;
  bus.data6_io_num = bus.data7_io_num = -1;
  bus.max_transfer_sz = video::kBlockBytes;
#if Z1_TFT_PSRAM_DMA
  bus.max_transfer_sz = std::max(size_t(video::kBlockBytes), size_t(kDirectSegmentBytes));
#endif
  ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO));

  spi_device_interface_config_t config = {};
  config.clock_speed_hz = SPI_FREQUENCY;
  config.mode = 0;
  config.spics_io_num = -1;  // Keep CS asserted across the entire frame.
  config.queue_size = 2;
#if Z1_TFT_PSRAM_DMA
  config.queue_size = std::max(2u, unsigned(kDirectSlots));
#endif
  config.flags = SPI_DEVICE_NO_DUMMY;
  ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &config, &device_));
#if Z1_TFT_PSRAM_DMA
  int frequencyKhz = 0;
  ESP_ERROR_CHECK(spi_device_get_actual_freq(device_, &frequencyKhz));
  clockHz_ = frequencyKhz * 1000;
#else
  clockHz_ = SPI_FREQUENCY;
#endif
#if !Z1_TFT_PSRAM_DMA
  for (auto& slot : slots_) {
    slot.bytes = static_cast<uint8_t*>(heap_caps_malloc(
        video::kBlockBytes, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
    ESP_ERROR_CHECK(slot.bytes ? ESP_OK : ESP_ERR_NO_MEM);
    slot.transaction.length = video::kBlockBytes * 8;
    slot.transaction.tx_buffer = slot.bytes;
  }

#endif

  ESP_ERROR_CHECK(spi_device_acquire_bus(device_, portMAX_DELAY));
  digitalWrite(TFT_CS, LOW);
  // Start from hardware-reset defaults. SLPOUT reloads supplier defaults;
  // establish our pixel format and orientation only after it has settled.
  // Gamma, power voltages and undocumented adjustment registers stay at reset
  // / supplier settings. No library initialization table is used here.
  command(ili9488::kDisplayOff);
  command(ili9488::kSleepOut);
  delay(ili9488::kWakeMs);
  command(ili9488::kDisplayFunction, {ili9488::kGramMode,
      ili9488::kStandardScan, ili9488::kGateLines480});
  command(ili9488::kPixelFormat, {ili9488::kRgb666});
  command(ili9488::kMemoryAccess, {ili9488::kLandscape180});
  command(ili9488::kInversionOff);
  command(ili9488::kNormalMode);
  // Keep the panel blank until poll() has delivered the first complete frame.
  digitalWrite(TFT_CS, HIGH);
  spi_device_release_bus(device_);
}

void AsyncTft::clearRgb666(video::Rgb666 color) {
  assert(!busy());
  indexed_ = nullptr;
  wire_ = nullptr;
  solid_ = color;
  start(0, 0, video::kWidth, video::kHeight);
}

void AsyncTft::presentIndexed(const uint8_t* source, const uint8_t* rgb666,
                             int stride, int x, int y, int width, int height) {
  assert(source && rgb666 && !busy() && stride >= width);
  // Clear all GRAM before the first partial update can reveal the panel.
  assert(displayEnabled_);
  wire_ = nullptr;
  indexed_ = source;
  palette_ = rgb666;
  stride_ = stride;
  start(x, y, width, height);
}

void AsyncTft::presentRgb666(const uint8_t* source, int x, int y, int width, int height) {
  assert(source && !busy());
  // A complete native frame can initialize GRAM without a separate boot clear.
  assert(displayEnabled_ || (x == 0 && y == 0 &&
      width == video::kWidth && height == video::kHeight));
#if Z1_TFT_PSRAM_DMA
  assert(esp_ptr_external_ram(source));
  assert((reinterpret_cast<uintptr_t>(source) & 63) == 0);
  assert((size_t(width) * height * 3) % 64 == 0);
  assert(size_t(width) * height * 3 <= Z1_TFT_DIRECT_MAX_BYTES);
#endif
  indexed_ = nullptr;
  wire_ = source;
  start(x, y, width, height);
}

void AsyncTft::start(int x, int y, int width, int height) {
  assert(!busy() && x >= 0 && y >= 0 && width > 0 && height > 0);
  assert(x + width <= video::kWidth && y + height <= video::kHeight);
  // Four-pixel alignment keeps every RGB666 DMA transaction word aligned.
  assert(width % 4 == 0);
  width_ = width;
  height_ = height;
  nextPixel_ = 0;
  active_ = true;
  ESP_ERROR_CHECK(spi_device_acquire_bus(device_, portMAX_DELAY));
  digitalWrite(TFT_CS, LOW);
  const int right = x + width - 1, bottom = y + height - 1;
  command(ili9488::kColumnAddress, {static_cast<uint8_t>(x >> 8), static_cast<uint8_t>(x),
      static_cast<uint8_t>(right >> 8), static_cast<uint8_t>(right)});
  command(ili9488::kPageAddress, {static_cast<uint8_t>(y >> 8), static_cast<uint8_t>(y),
      static_cast<uint8_t>(bottom >> 8), static_cast<uint8_t>(bottom)});
  command(ili9488::kMemoryWrite);
  poll();  // Raw direct mode queues the whole viewport; DMA continues after return.
}

void AsyncTft::poll() {
  if (!busy()) return;
#if Z1_TFT_PSRAM_DMA
  if (wire_) {
    if (!directPending_) {
      const size_t bytes = size_t(width_) * height_ * 3;
      directCount_ = (bytes + kDirectSegmentBytes - 1) / kDirectSegmentBytes;
      directCompleted_ = 0;
      // Queue every range now: no pixel copy and no subsequent CPU refill.
      for (unsigned i = 0; i < directCount_; ++i) {
        auto& transaction = direct_[i];
        transaction = {};
        const size_t offset = i * kDirectSegmentBytes;
        transaction.tx_buffer = wire_ + offset;
        transaction.length = std::min(size_t(kDirectSegmentBytes), bytes-offset) * 8;
        // Driver cache writeback exposes CPU writes to DMA. MANUAL forbids a
        // replacement buffer; unsupported pointer/alignment is an error.
        transaction.flags = SPI_TRANS_DMA_USE_PSRAM | SPI_TRANS_DMA_BUFFER_ALIGN_MANUAL;
        ESP_ERROR_CHECK(spi_device_queue_trans(device_, &transaction, 0));
        ++directTransfers_;
      }
      directPending_ = true;
      return;
    }
    while (directCompleted_ < directCount_) {
      spi_transaction_t* completed = nullptr;
      const esp_err_t result = spi_device_get_trans_result(device_, &completed, 0);
      if (result == ESP_ERR_TIMEOUT) return;
      ESP_ERROR_CHECK(result); // includes PSRAM DMA underflow/overflow errors
      assert(completed == &direct_[directCompleted_]);
      ++directCompleted_;
    }
    directPending_ = false;
    finish();
    return;
  }
#endif
  // A slot becomes writable only when the driver returns its descriptor.
  while (pending_) {
    spi_transaction_t* completed = nullptr;
    const esp_err_t result = spi_device_get_trans_result(device_, &completed, 0);
    if (result == ESP_ERR_TIMEOUT) break;
    ESP_ERROR_CHECK(result);
    for (auto& slot : slots_) {
      if (completed == &slot.transaction) {
        assert(slot.pending);
        slot.pending = false;
        --pending_;
        break;
      }
    }
  }
  for (auto& slot : slots_) {
    const size_t total = size_t(width_) * height_;
    if (slot.pending || nextPixel_ == total) continue;
    const size_t count = std::min(size_t(video::kBlockBytes / 3), total - nextPixel_);
#if Z1_TFT_PSRAM_DMA
    // Used only by solid fills and indexed regions, never a raw viewport.
    if (!slot.bytes) {
      slot.bytes = static_cast<uint8_t*>(heap_caps_malloc(
          video::kBlockBytes, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
      ESP_ERROR_CHECK(slot.bytes ? ESP_OK : ESP_ERR_NO_MEM);
      slot.transaction.tx_buffer = slot.bytes;
    }
#endif
    slot.transaction.length = count * 3 * 8;
    // IDF fills a zero rxlength with length, even without an RX buffer. Reset
    // that driver-mutated field when reusing a slot for a shorter region.
    slot.transaction.rxlength = 0;
    if (wire_) {
      // Exact wire bytes: no palette lookup, format conversion or row padding.
      std::memcpy(slot.bytes, wire_ + nextPixel_ * 3, count * 3);
    } else if (indexed_) {
      size_t pixel = nextPixel_, output = 0;
      while (output < count) {
        const size_t row = pixel / width_, col = pixel % width_;
        const size_t run = std::min(size_t(width_) - col, count - output);
        const uint8_t* source = indexed_ + row * stride_ + col;
        for (size_t i = 0; i < run; ++i) {
          const uint8_t* color = palette_ + (source[i] & 63) * 3;
          uint8_t* dest = slot.bytes + (output + i) * 3;
          dest[0] = color[0]; dest[1] = color[1]; dest[2] = color[2];
        }
        pixel += run; output += run;
      }
    } else {
      for (size_t i = 0; i < count; ++i) {
        slot.bytes[3*i] = solid_.r; slot.bytes[3*i+1] = solid_.g; slot.bytes[3*i+2] = solid_.b;
      }
    }
    ESP_ERROR_CHECK(spi_device_queue_trans(device_, &slot.transaction, 0));
    slot.pending = true;
    ++pending_;
    nextPixel_ += count;
  }
  if (nextPixel_ == size_t(width_) * height_ && !pending_) finish();
}

void AsyncTft::finish() {
  if (!displayEnabled_) {
    command(ili9488::kDisplayOn);
    displayEnabled_ = true;
  }
  digitalWrite(TFT_CS, HIGH);
  spi_device_release_bus(device_);
#if Z1_TFT_PSRAM_DMA
  // Boot clear has finished. Raw viewport frames need no pixel staging RAM.
  for (auto& slot : slots_) {
    if (slot.bytes) heap_caps_free(slot.bytes);
    slot.bytes = nullptr;
    slot.transaction.tx_buffer = nullptr;
  }
#endif
  indexed_ = nullptr;
  wire_ = nullptr;
  active_ = false;
}
