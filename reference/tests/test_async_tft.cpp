#include <cstdlib>
#include <cstring>
#include <deque>
#include <vector>
#include <cstdio>
#include <algorithm>
#include "../src/async_tft.h"

namespace {
struct Queued {
  spi_transaction_t* descriptor;
  std::vector<uint8_t> snapshot;
};
std::deque<Queued> queued;
std::vector<uint8_t> received;
std::vector<void*> allocations;
const void* psramSource=nullptr;
unsigned rawTransactions=0;
int configuredFrequency=0, queueCapacity=2;
size_t psramBytes=0;
bool acquired = false;
int cs = HIGH, dc = HIGH, completionsAllowed = 0;
int nowMs = 0, resetLowAt = -1, resetReleasedAt = -1, awakeAt = -1;
uint8_t lastCommand = 0;
bool pixelsConfigured = false, orientationConfigured = false, gramConfigured = false;
bool normalMode = false, inversionOff = false, panelOn = false;
int displayOnCount = 0;
std::vector<uint8_t> columns, rows;
}

void pinMode(int, int) {}
void delay(int ms) { nowMs += ms; }
void digitalWrite(int pin, int value) {
  if (pin == TFT_RST) {
    if (value == LOW) resetLowAt = nowMs;
    else {
      assert(resetLowAt >= 0 && nowMs > resetLowAt); // >=10 us pulse.
      resetReleasedAt = nowMs;
    }
  }
  if (pin == TFT_CS) {
    if (value == HIGH) assert(queued.empty());
    cs = value;
  }
  if (pin == TFT_DC) {
    assert(queued.empty());
    dc = value;
  }
}
void* heap_caps_malloc(size_t bytes, int caps) {
  assert(caps == (MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
  void* p = std::malloc(bytes);
  assert(p && reinterpret_cast<uintptr_t>(p) % 4 == 0);
  allocations.push_back(p);
  return p;
}
void heap_caps_free(void* p) {
  const auto it=std::find(allocations.begin(),allocations.end(),p);
  assert(it!=allocations.end());allocations.erase(it);std::free(p);
}
bool esp_ptr_external_ram(const void* p) {return p==psramSource;}
esp_err_t spi_device_get_actual_freq(spi_device_handle_t,int* khz) {
  *khz=configuredFrequency/1000;return ESP_OK;
}
esp_err_t spi_bus_initialize(int host, const spi_bus_config_t* bus, int dma) {
  assert(host == SPI2_HOST && dma == SPI_DMA_CH_AUTO);
  assert(bus->miso_io_num == -1);
#if Z1_TFT_PSRAM_DMA
  assert(bus->max_transfer_sz == 32768);
#else
  assert(bus->max_transfer_sz == video::kBlockBytes);
#endif
  return ESP_OK;
}
esp_err_t spi_bus_add_device(int, const spi_device_interface_config_t* cfg,
                             spi_device_handle_t* handle) {
  assert(cfg->spics_io_num == -1 && cfg->mode == 0);
  queueCapacity=cfg->queue_size;
#if Z1_TFT_PSRAM_DMA
  assert(queueCapacity == (Z1_TFT_DIRECT_MAX_BYTES + 32767) / 32768);
#else
  assert(queueCapacity == 2);
#endif
  configuredFrequency=cfg->clock_speed_hz;
  *handle = reinterpret_cast<void*>(1);
  return ESP_OK;
}
esp_err_t spi_device_acquire_bus(spi_device_handle_t, int) {
  assert(!acquired && queued.empty());
  acquired = true;
  return ESP_OK;
}
void spi_device_release_bus(spi_device_handle_t) {
  assert(acquired && queued.empty() && cs == HIGH);
  acquired = false;
}
esp_err_t spi_device_polling_transmit(spi_device_handle_t, spi_transaction_t* t) {
  assert(acquired && queued.empty() && cs == LOW);
  assert(resetReleasedAt >= 0 && nowMs - resetReleasedAt >= 5);
  const auto* bytes = static_cast<const uint8_t*>(t->tx_buffer);
  const std::vector<uint8_t> data(bytes, bytes + t->length / 8);
  if (dc == LOW) {
    assert(data.size() == 1);
    lastCommand = data[0];
    if (awakeAt >= 0) assert(nowMs - awakeAt >= 5);
    switch (lastCommand) {
      case 0x28: panelOn = false; break;
      case 0x11:
        assert(nowMs - resetReleasedAt >= 120);
        awakeAt = nowMs;
        break;
      case 0x13: normalMode = true; break;
      case 0x20: inversionOff = true; break;
      case 0x29:
        // The panel must not reveal random reset GRAM or a partly sent frame.
        assert(received.size() == video::kPixels * 3);
        assert(pixelsConfigured && orientationConfigured && gramConfigured);
        assert(normalMode && inversionOff);
        panelOn = true;
        ++displayOnCount;
        break;
      case 0x2C:
        assert(columns.size()==4 && rows.size()==4);
        break;
      case 0x2A: case 0x2B: case 0x36: case 0x3A: case 0xB6: break;
      default: assert(false && "Unexpected panel tuning / undocumented command");
    }
  } else {
    assert(awakeAt >= 0 && nowMs - awakeAt >= 5);
    switch (lastCommand) {
      case 0x3A:
        assert((data == std::vector<uint8_t>{0x06}));
        pixelsConfigured = true;
        break;
      case 0x36:
        assert((data == std::vector<uint8_t>{0xE8}));
        orientationConfigured = true;
        break;
      case 0xB6:
        assert((data == std::vector<uint8_t>{0x02,0x02,0x3B}));
        gramConfigured = true;
        break;
      case 0x2A: columns = data; break;
      case 0x2B: rows = data; break;
      default: assert(false && "Unexpected command parameters");
    }
  }
  return ESP_OK;
}
esp_err_t spi_device_queue_trans(spi_device_handle_t, spi_transaction_t* t, int wait) {
  assert(wait == 0 && acquired && cs == LOW && dc == HIGH);
  assert(lastCommand == 0x2C && pixelsConfigured && orientationConfigured);
  assert(queued.size() < unsigned(queueCapacity) && t->length > 0 && t->length % 32 == 0);
#if Z1_TFT_PSRAM_DMA
  if(t->flags & SPI_TRANS_DMA_USE_PSRAM) {
    assert(t->tx_buffer==static_cast<const uint8_t*>(psramSource)+queued.size()*32768);
    const size_t remaining=psramBytes-queued.size()*32768;
    assert(t->length==std::min(size_t(32768),remaining)*8);
    assert(t->flags & SPI_TRANS_DMA_BUFFER_ALIGN_MANUAL);
    assert((reinterpret_cast<uintptr_t>(t->tx_buffer)&63)==0);
    assert(t->length<=32768*8 && t->length>0);
    assert(allocations.empty()); // no pixel staging survives the boot clear
    ++rawTransactions;
  } else
#endif
    assert(t->length<=video::kBlockBytes*8);
  // IDF's full-duplex validation fills this default in the caller's descriptor.
  // Reusing it for a smaller region must not retain the previous receive length.
  assert(t->rxlength <= t->length);
  if (!t->rxlength) t->rxlength = t->length;
  for (const auto& q : queued) {
    assert(q.descriptor != t && q.descriptor->tx_buffer != t->tx_buffer);
  }
  const auto* data = static_cast<const uint8_t*>(t->tx_buffer);
  queued.push_back({t, std::vector<uint8_t>(data, data + t->length / 8)});
  return ESP_OK;
}
esp_err_t spi_device_get_trans_result(spi_device_handle_t, spi_transaction_t** t, int wait) {
  assert(wait == 0);  // poll() must never wait for an unfinished DMA transfer.
  if (!completionsAllowed || queued.empty()) return ESP_ERR_TIMEOUT;
  --completionsAllowed;
  const auto q = queued.front();
  // Detect early staging-buffer reuse and descriptor mutation before completion.
  assert(q.descriptor->length == q.snapshot.size() * 8);
  assert(std::memcmp(q.descriptor->tx_buffer, q.snapshot.data(), q.snapshot.size()) == 0);
  received.insert(received.end(), q.snapshot.begin(), q.snapshot.end());
  *t = q.descriptor;
  queued.pop_front();
  return ESP_OK;
}

int main() {
  AsyncTft tft;
  tft.begin();
  assert(!tft.busy() && !acquired);
  assert(tft.clockHz()==SPI_FREQUENCY);
  assert(!panelOn && pixelsConfigured && orientationConfigured && gramConfigured);
#if Z1_TFT_PSRAM_DMA && Z1_TFT_DIRECT_MAX_BYTES >= 460800
  // Starter path: first frame initializes GRAM directly. Queue every range
  // before returning, render the other buffer while stalled, and exchange only
  // after the final completion. Repeat to cover descriptor reuse.
  alignas(64) static uint8_t nativeFrames[2][video::kFrameBytes];
  for (unsigned frame = 0; frame < 3; ++frame) {
    auto* source = static_cast<uint8_t*>(nativeFrames[frame % 2]);
    auto* backBuffer = static_cast<uint8_t*>(nativeFrames[(frame + 1) % 2]);
    video::Rgb666Canvas canvas{source};
    canvas.clear(video::rgb666(252, frame * 40, 128));
    const std::vector<uint8_t> expected(source, source + video::kFrameBytes);
    psramSource = source; psramBytes = video::kFrameBytes;
    received.clear(); completionsAllowed = 0;
    const auto before = rawTransactions;
    tft.presentRgb666(source, 0, 0, video::kWidth, video::kHeight);
    assert(tft.busy() && queued.size() == 15 && rawTransactions == before + 15);
    assert(queued.back().descriptor->length == 2048 * 8);
    if (!frame) assert(!panelOn);
    video::Rgb666Canvas other{backBuffer};
    other.clear(video::rgb666(0, 252, 0));
    for (unsigned i = 0; i < 5; ++i) tft.poll();
    assert(tft.busy() && received.empty());
    completionsAllowed = 14; tft.poll();
    assert(tft.busy() && queued.size() == 1 && cs == LOW && acquired);
    if (!frame) assert(!panelOn);
    completionsAllowed = 1; tft.poll();
    assert(!tft.busy() && queued.empty() && cs == HIGH && !acquired);
    assert(panelOn && displayOnCount == 1 && received == expected);
    assert(allocations.empty());
  }
  psramSource = nullptr;
#endif
  received.clear();
  tft.clearRgb666(video::rgb666(252, 128, 4));
  for (unsigned polls = 0; tft.busy(); ++polls) {
    completionsAllowed = polls % 3;
    tft.poll();
    assert(polls < 100);
  }
  assert(panelOn && displayOnCount == 1 && received.size() == video::kFrameBytes);
  for (size_t i = 0; i < received.size(); i += 3)
    assert(received[i] == 252 && received[i+1] == 128 && received[i+2] == 4);
  // Nonzero origin, source stride, a partial last DMA block and RGB666 lookup.
  uint8_t palette[64*3];
  for (unsigned i=0;i<sizeof palette;++i) palette[i]=(i*17)&0xfc;
  std::vector<uint8_t> indexed(256*240);
  for (unsigned i=0;i<indexed.size();++i) indexed[i]=i%64;
  received.clear(); completionsAllowed=0;
  tft.presentIndexed(indexed.data()+9*256+16, palette, 256, 128,49,48,91);
  assert((columns==std::vector<uint8_t>{0,128,0,175}));
  assert((rows==std::vector<uint8_t>{0,49,0,139}));
  for (unsigned i=0;tft.busy();++i) {
    completionsAllowed=i%3; tft.poll(); assert(i<100);
  }
  assert(received.size()==48*91*3);
  for (unsigned y=0;y<91;++y) for (unsigned x=0;x<48;++x)
    assert(!std::memcmp(&received[(y*48+x)*3],palette+indexed[(y+9)*256+x+16]*3,3));
  received.clear(); tft.clearRgb666();
  while(tft.busy()) {completionsAllowed=2;tft.poll();}
  assert(received.size()==video::kPixels*3);
  for(auto byte:received) assert(byte==0);
  // A single raw viewport submission transmits exact packed bytes. Exercise
  // both the full Mario viewport and a final short DMA block after a stall.
  for(unsigned h : {240u, 239u}) {
    std::vector<uint8_t> wire(256*h*3);
    for(unsigned i=0;i<wire.size();++i) wire[i]=(i*37+i/769)&0xfc;
    received.clear(); completionsAllowed=0;
    alignas(64) static uint8_t aligned[256 * 240 * 3];
    std::memcpy(aligned,wire.data(),wire.size());psramSource=aligned;psramBytes=wire.size();
    const auto queuedBefore=rawTransactions;
    tft.presentRgb666(static_cast<const uint8_t*>(aligned),112,40,256,h);
#if Z1_TFT_PSRAM_DMA
    assert(rawTransactions==queuedBefore+6 && queued.size()==6);
#else
    assert(rawTransactions==queuedBefore);
#endif
    assert((columns==std::vector<uint8_t>{0,112,1,111}));
    assert((rows==std::vector<uint8_t>{0,40,uint8_t((39+h)>>8),uint8_t(39+h)}));
    for(unsigned i=0;i<5;++i) tft.poll();
    assert(tft.busy() && received.empty());
    while(tft.busy()) { completionsAllowed=1; tft.poll(); }
    assert(received==wire && queued.empty() && !acquired);
#if Z1_TFT_PSRAM_DMA
    assert(rawTransactions==queuedBefore+6 && tft.directTransfers()==rawTransactions);
#endif
    psramSource=nullptr;
  }
  for (void* p : allocations) std::free(p);
  puts("Panel startup/timing, first-frame blanking and async SPI ownership passed");
}
