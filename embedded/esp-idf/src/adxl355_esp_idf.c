#include "adxl355/adxl355_esp_idf.h"

#include <limits.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static int bus_read(void *ctx, uint8_t reg, uint8_t *data, size_t length)
{
    adxl355_esp_idf_t *context = (adxl355_esp_idf_t *)ctx;
    if (context == NULL || data == NULL || length == 0U || length > (size_t)(INT_MAX / 8)) {
        return -1;
    }
    spi_transaction_t transaction;
    memset(&transaction, 0, sizeof(transaction));
    transaction.cmd = (uint16_t)(((unsigned)reg << 1U) | 0x01U);
    transaction.rxlength = length * 8U;
    transaction.rx_buffer = data;
    if (spi_device_transmit(context->device, &transaction) != ESP_OK) {
        return -1;
    }
    return (int)length;
}

static int bus_write(void *ctx, uint8_t reg, const uint8_t *data, size_t length)
{
    adxl355_esp_idf_t *context = (adxl355_esp_idf_t *)ctx;
    if (context == NULL || data == NULL || length == 0U || length > (size_t)(INT_MAX / 8)) {
        return -1;
    }
    spi_transaction_t transaction;
    memset(&transaction, 0, sizeof(transaction));
    transaction.cmd = (uint16_t)((unsigned)reg << 1U);
    transaction.length = length * 8U;
    transaction.tx_buffer = data;
    if (spi_device_transmit(context->device, &transaction) != ESP_OK) {
        return -1;
    }
    return (int)length;
}

static void bus_delay_ms(void *ctx, uint32_t milliseconds)
{
    (void)ctx;
    /* vTaskDelay(n) can return up to one tick early, so round up and add one. */
    vTaskDelay((TickType_t)((milliseconds + portTICK_PERIOD_MS - 1U) / portTICK_PERIOD_MS + 1U));
}

esp_err_t adxl355_esp_idf_open(adxl355_esp_idf_t *context,
                               spi_host_device_t host,
                               int chip_select_pin,
                               int clock_hz,
                               adxl355_bus_t *bus)
{
    if (context == NULL || bus == NULL || chip_select_pin < 0 || clock_hz <= 0) {
        return ESP_ERR_INVALID_ARG;
    }
    spi_device_interface_config_t config;
    memset(&config, 0, sizeof(config));
    config.command_bits = 8;
    config.mode = 0;
    config.clock_speed_hz = clock_hz;
    config.spics_io_num = chip_select_pin;
    config.queue_size = 1;
    config.flags = SPI_DEVICE_HALFDUPLEX;

    const esp_err_t error = spi_bus_add_device(host, &config, &context->device);
    if (error != ESP_OK) {
        return error;
    }
    memset(bus, 0, sizeof(*bus));
    bus->read = bus_read;
    bus->write = bus_write;
    bus->delay_ms = bus_delay_ms;
    bus->ctx = context;
    return ESP_OK;
}

esp_err_t adxl355_esp_idf_close(adxl355_esp_idf_t *context)
{
    if (context == NULL || context->device == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    const esp_err_t error = spi_bus_remove_device(context->device);
    if (error == ESP_OK) {
        context->device = NULL;
    }
    return error;
}
