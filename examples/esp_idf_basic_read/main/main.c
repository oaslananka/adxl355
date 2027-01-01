/* ADXL355 over SPI: probe, software reset, then print acceleration and temperature. */
#include <math.h>
#include <stdio.h>

#include "adxl355/adxl355_esp_idf.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"

#if CONFIG_IDF_TARGET_ESP32
#define PIN_SCLK 18
#define PIN_MOSI 23
#define PIN_MISO 19
#define PIN_CS 5
#else /* ESP32-S3 DevKitC-1 default SPI2 pins */
#define PIN_SCLK 12
#define PIN_MOSI 11
#define PIN_MISO 13
#define PIN_CS 10
#endif

static adxl355_status_t start_sensor(adxl355_t *sensor, const adxl355_bus_t *bus)
{
    adxl355_status_t status = adxl355_init(sensor, bus);
    if (status == ADXL355_OK) {
        status = adxl355_probe(sensor);
    }
    if (status == ADXL355_OK) {
        status = adxl355_reset(sensor);
    }
    if (status == ADXL355_OK) {
        status = adxl355_set_range(sensor, ADXL355_RANGE_2G);
    }
    if (status == ADXL355_OK) {
        status = adxl355_set_odr(sensor, ADXL355_ODR_125_HZ);
    }
    if (status == ADXL355_OK) {
        status = adxl355_set_power_mode(sensor, ADXL355_POWER_MEASUREMENT);
    }
    return status;
}

void app_main(void)
{
    const spi_bus_config_t spi = {
        .sclk_io_num = PIN_SCLK,
        .mosi_io_num = PIN_MOSI,
        .miso_io_num = PIN_MISO,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
    };
    ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &spi, SPI_DMA_CH_AUTO));

    static adxl355_esp_idf_t adapter;
    adxl355_bus_t bus;
    ESP_ERROR_CHECK(adxl355_esp_idf_open(&adapter, SPI2_HOST, PIN_CS, 1000000, &bus));

    vTaskDelay(pdMS_TO_TICKS(2000)); /* give a USB serial port time to appear */

    static adxl355_t sensor;
    adxl355_status_t status = start_sensor(&sensor, &bus);
    while (status != ADXL355_OK) {
        printf("start failed: %s\n", adxl355_status_string(status));
        vTaskDelay(pdMS_TO_TICKS(1000));
        status = start_sensor(&sensor, &bus);
    }
    printf("ADXL355 ready: +/-2 g, 125 Hz\n");

    for (;;) {
        adxl355_float_xyz_t g;
        float celsius = 0.0F;
        status = adxl355_read_g(&sensor, &g);
        if (status == ADXL355_OK) {
            status = adxl355_read_temperature_c(&sensor, &celsius);
        }
        if (status == ADXL355_OK) {
            printf("x=%.4f y=%.4f z=%.4f |g|=%.4f temp_c=%.1f\n",
                   (double)g.x, (double)g.y, (double)g.z,
                   (double)sqrtf(g.x * g.x + g.y * g.y + g.z * g.z), (double)celsius);
        } else {
            printf("read failed: %s\n", adxl355_status_string(status));
        }
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}
