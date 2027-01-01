cmake_minimum_required(VERSION 3.22)

# Use the driver from this checkout.
set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/../..")

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(adxl355_basic_read)
