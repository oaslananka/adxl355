#ifndef ADXL355_ESP_IDF_H
#define ADXL355_ESP_IDF_H

#include <adxl355/adxl355.h>

#include "driver/spi_master.h"
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Caller-owned adapter state. It must outlive the adxl355_t that uses it. */
typedef struct {
    spi_device_handle_t device;
} adxl355_esp_idf_t;

/**
 * Add the sensor to an SPI bus the application already initialized, and fill
 * @p bus with callbacks for adxl355_init().
 *
 * The adapter uses SPI mode 0, half duplex. FIFO reads move up to 288 bytes,
 * so initialize the bus with a DMA channel if you use them.
 */
esp_err_t adxl355_esp_idf_open(adxl355_esp_idf_t *context,
                               spi_host_device_t host,
                               int chip_select_pin,
                               int clock_hz,
                               adxl355_bus_t *bus);

/** Remove the sensor from the SPI bus. The bus itself stays initialized. */
esp_err_t adxl355_esp_idf_close(adxl355_esp_idf_t *context);

#ifdef __cplusplus
}
#endif

#endif /* ADXL355_ESP_IDF_H */
