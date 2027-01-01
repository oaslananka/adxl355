# Embedded integration

## ESP32 and Arduino

| You use | Start here |
| :-- | :-- |
| Arduino IDE or `arduino-cli` | Install this repository as a ZIP library, open **File > Examples > ADXL355 C and CPP Driver > BasicRead** |
| PlatformIO | `pio run -d embedded/platformio/esp32s3 -t upload` |
| ESP-IDF 5.3 or later | `idf.py -C examples/esp_idf_basic_read set-target esp32s3 build flash monitor` |

Default ESP32-S3 DevKitC-1 wiring: CS=10, MOSI=11, SCLK=12, MISO=13. The sensor
is a 3.3 V part.

`src/` is the Arduino 1.5 library layout. Each file there only includes the
authoritative source. The root `CMakeLists.txt` and `idf_component.yml` make the
checkout an ESP-IDF component; `adxl355/adxl355_esp_idf.h` adapts an already
initialized `spi_master` bus to the C core. The library is not listed in the
Arduino Library Registry or the ESP Component Registry.

### Hardware smoke run

On 2027-01-02, builds of commit `08276f5` (PR #248) ran on one ESP32-S3 board
with an ADXL355 (revision 01) over SPI at 1 MHz: the ESP-IDF 5.5.7 example, and
the Arduino example built with `arduino-cli` (arduino-esp32 3.3.13) and with
PlatformIO (arduino-esp32 4.0.0). Each passed probe and software reset
verification, then read about 25 samples with |g| of 1.026 at about 20 °C.

This did not exercise I2C, FIFO, interrupts, self-test, calibration, the
classic ESP32, ESP-IDF 6 or an Arduino Uno.

## Arduino C++ layer

The Arduino/PlatformIO layer is intentionally thin:

- `NoexceptDevice` is stack-owned, non-copyable, non-movable, and returns stable
  `Status` or `Result<T>` values. It does not allocate or throw.
- `adxl355::arduino::SpiBus` implements the existing bus contract with Arduino
  `SPIClass`, SPI Mode 0, and caller-selected chip select and clock.
- `embedded/arduino/src/adxl355_core.c` includes the authoritative
  `c/src/adxl355.c`; it does not copy register or conversion logic.
- forwarding headers preserve normal includes such as
  `<adxl355/adxl355.hpp>` while the package retains the repository layout.

The PlatformIO environment is intentionally command-scoped. It installs the
hash-locked build/pack closure but omits PlatformIO's web/server stack
(`starlette`, `uvicorn`, `wsproto`, `anyio`, and `h11`). Only `pio --version`,
`pio pkg pack`, and `pio run` are supported by the CI environment.

The representative fixture is Arduino Uno, with the AVR platform version
pinned in `embedded/platformio/uno/platformio.ini`, and is compile-only.
From a clean checkout, install the hash-locked build/pack closure into a fresh
virtual environment, then run the fixture from the repository root:

```bash
python3 -m venv .venv-platformio
. .venv-platformio/bin/activate
export PIP_CONFIG_FILE=/dev/null
export PIP_INDEX_URL=https://pypi.org/simple
export PIP_EXTRA_INDEX_URL=
python3 -m pip install --require-hashes --no-deps --only-binary=:all: \
  -r requirements/python/platformio.txt
# The core dir must not live inside the repository: the fixture's repo-root
# library would then claim the framework's SPI.h and the build would fail.
PLATFORMIO_CORE_DIR="${TMPDIR:-/tmp}/adxl355-platformio" pio run -d embedded/platformio/uno
```

This proves AVR/Arduino compilation, `-fno-exceptions` compatibility, package
layout, and the SPI adapter surface. It does not claim a physical ADXL355 test on
Arduino Uno or compatibility with unbuilt boards. Physical HIL remains the Linux
Raspberry Pi fixture documented in `docs/hardware-testing.md`.
