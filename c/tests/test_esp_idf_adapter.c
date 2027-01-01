/* The ESP-IDF adapter against stand-in SPI and FreeRTOS calls. */
#include <stdio.h>
#include <stdlib.h>

#include "adxl355/adxl355_esp_idf.h"
#include "freertos/task.h"

#define CHECK(condition)                                                      \
    do {                                                                      \
        if (!(condition)) {                                                   \
            fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #condition);   \
            exit(1);                                                          \
        }                                                                     \
    } while (0)

static int fake_device;
static spi_device_interface_config_t added_config;
static spi_transaction_t last_transaction;
static TickType_t last_delay;
static esp_err_t add_result = ESP_OK;
static esp_err_t remove_result = ESP_OK;
static esp_err_t transmit_result = ESP_OK;

esp_err_t spi_bus_add_device(spi_host_device_t host,
                             const spi_device_interface_config_t *config,
                             spi_device_handle_t *handle)
{
    (void)host;
    added_config = *config;
    if (add_result == ESP_OK) {
        *handle = (spi_device_handle_t)&fake_device;
    }
    return add_result;
}

esp_err_t spi_bus_remove_device(spi_device_handle_t handle)
{
    (void)handle;
    return remove_result;
}

esp_err_t spi_device_transmit(spi_device_handle_t handle, spi_transaction_t *transaction)
{
    CHECK(handle == (spi_device_handle_t)&fake_device);
    last_transaction = *transaction;
    if (transaction->rx_buffer != NULL && transmit_result == ESP_OK) {
        uint8_t *received = transaction->rx_buffer;
        for (size_t i = 0U; i < transaction->rxlength / 8U; i++) {
            received[i] = 0xA5U;
        }
    }
    return transmit_result;
}

void vTaskDelay(TickType_t ticks)
{
    last_delay = ticks;
}

int main(void)
{
    adxl355_esp_idf_t context = {0};
    adxl355_bus_t bus;
    uint8_t data[3] = {0x11, 0x22, 0x33};

    CHECK(adxl355_esp_idf_open(NULL, 1, 10, 1000000, &bus) == ESP_ERR_INVALID_ARG);
    CHECK(adxl355_esp_idf_open(&context, 1, 10, 1000000, NULL) == ESP_ERR_INVALID_ARG);
    CHECK(adxl355_esp_idf_open(&context, 1, -1, 1000000, &bus) == ESP_ERR_INVALID_ARG);
    CHECK(adxl355_esp_idf_open(&context, 1, 10, 0, &bus) == ESP_ERR_INVALID_ARG);
    CHECK(adxl355_esp_idf_close(&context) == ESP_ERR_INVALID_ARG);
    CHECK(adxl355_esp_idf_close(NULL) == ESP_ERR_INVALID_ARG);
    add_result = ESP_FAIL;
    CHECK(adxl355_esp_idf_open(&context, 1, 10, 1000000, &bus) == ESP_FAIL);
    add_result = ESP_OK;

    CHECK(adxl355_esp_idf_open(&context, 1, 10, 1000000, &bus) == ESP_OK);
    CHECK(added_config.mode == 0 && added_config.command_bits == 8);
    CHECK(added_config.spics_io_num == 10 && added_config.clock_speed_hz == 1000000);
    CHECK((added_config.flags & SPI_DEVICE_HALFDUPLEX) != 0U);
    CHECK(bus.ctx == &context);

    CHECK(bus.read(bus.ctx, 0x08, data, sizeof(data)) == 3);
    CHECK(last_transaction.cmd == 0x11); /* (0x08 << 1) | read bit */
    CHECK(last_transaction.rxlength == 24U && last_transaction.length == 0U);
    CHECK(data[0] == 0xA5 && data[2] == 0xA5);

    CHECK(bus.write(bus.ctx, 0x2D, data, 1U) == 1);
    CHECK(last_transaction.cmd == 0x5A); /* 0x2D << 1, write */
    CHECK(last_transaction.length == 8U && last_transaction.tx_buffer == data);

    CHECK(bus.read(bus.ctx, 0x00, NULL, 1U) == -1);
    CHECK(bus.read(bus.ctx, 0x00, data, 0U) == -1);
    CHECK(bus.read(NULL, 0x00, data, 1U) == -1);
    CHECK(bus.write(bus.ctx, 0x00, NULL, 1U) == -1);
    CHECK(bus.write(bus.ctx, 0x00, data, 0U) == -1);
    CHECK(bus.write(NULL, 0x00, data, 1U) == -1);
    transmit_result = ESP_FAIL;
    CHECK(bus.read(bus.ctx, 0x00, data, 1U) == -1);
    CHECK(bus.write(bus.ctx, 0x00, data, 1U) == -1);

    /* 10 ms at a 10 ms tick: one tick for the time, one for the early return. */
    bus.delay_ms(bus.ctx, 10U);
    CHECK(last_delay == 2U);
    bus.delay_ms(bus.ctx, 11U);
    CHECK(last_delay == 3U);

    remove_result = ESP_FAIL;
    CHECK(adxl355_esp_idf_close(&context) == ESP_FAIL && context.device != NULL);
    remove_result = ESP_OK;
    CHECK(adxl355_esp_idf_close(&context) == ESP_OK && context.device == NULL);
    return 0;
}
