# ESP-IDF component entry point. Host builds use c/ and cpp/ instead.
if(NOT ESP_PLATFORM)
    message(FATAL_ERROR
        "This is the ESP-IDF component entry point. Use `cmake -S c` or `cmake -S cpp`.")
endif()

idf_component_register(
    SRCS "c/src/adxl355.c" "embedded/esp-idf/src/adxl355_esp_idf.c"
    INCLUDE_DIRS "c/include" "cpp/include" "embedded/esp-idf/include"
    REQUIRES esp_driver_spi)
