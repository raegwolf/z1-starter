#pragma once
#include <Arduino.h>

using spi_device_handle_t = void*;
constexpr int SPI2_HOST = 2, SPI_DMA_CH_AUTO = 3, SPI_DEVICE_NO_DUMMY = 4;
#define SPI_TRANS_DMA_USE_PSRAM (1u<<12)
#define SPI_TRANS_DMA_BUFFER_ALIGN_MANUAL (1u<<11)
struct spi_transaction_t {
  uint32_t flags = 0;
  size_t length = 0;
  size_t rxlength = 0;
  const void* tx_buffer = nullptr;
};
struct spi_bus_config_t {
  int mosi_io_num, miso_io_num, sclk_io_num, quadwp_io_num, quadhd_io_num;
  int data4_io_num, data5_io_num, data6_io_num, data7_io_num;
  size_t max_transfer_sz;
};
struct spi_device_interface_config_t {
  int clock_speed_hz, mode, spics_io_num, queue_size, flags;
};
esp_err_t spi_bus_initialize(int, const spi_bus_config_t*, int);
esp_err_t spi_bus_add_device(int, const spi_device_interface_config_t*, spi_device_handle_t*);
esp_err_t spi_device_acquire_bus(spi_device_handle_t, int);
void spi_device_release_bus(spi_device_handle_t);
esp_err_t spi_device_polling_transmit(spi_device_handle_t, spi_transaction_t*);
esp_err_t spi_device_queue_trans(spi_device_handle_t, spi_transaction_t*, int);
esp_err_t spi_device_get_trans_result(spi_device_handle_t, spi_transaction_t**, int);

esp_err_t spi_device_get_actual_freq(spi_device_handle_t, int*);
