/* Host stand-in for the parts of ESP-IDF's spi_master the adapter uses. */
#ifndef ADXL355_STUB_SPI_MASTER_H
#define ADXL355_STUB_SPI_MASTER_H
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

#define SPI_DEVICE_HALFDUPLEX (1U << 4)

typedef int spi_host_device_t;
typedef struct spi_device_t *spi_device_handle_t;

typedef struct {
    uint8_t command_bits;
    uint8_t mode;
    int clock_speed_hz;
    int spics_io_num;
    uint32_t flags;
    int queue_size;
} spi_device_interface_config_t;

typedef struct {
    uint16_t cmd;
    size_t length;
    size_t rxlength;
    const void *tx_buffer;
    void *rx_buffer;
} spi_transaction_t;

esp_err_t spi_bus_add_device(spi_host_device_t host,
                             const spi_device_interface_config_t *config,
                             spi_device_handle_t *handle);
esp_err_t spi_bus_remove_device(spi_device_handle_t handle);
esp_err_t spi_device_transmit(spi_device_handle_t handle, spi_transaction_t *transaction);
#endif
