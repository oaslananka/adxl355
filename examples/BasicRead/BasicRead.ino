/*
 * ADXL355 over SPI: probe, software reset, then print acceleration and temperature.
 *
 * Wiring with the default SPI pins (the sensor is a 3.3 V part):
 *   ESP32-S3 DevKitC-1: CS=10, MOSI=11, SCLK=12, MISO=13
 *   ESP32 DevKit:       CS=5,  MOSI=23, SCLK=18, MISO=19
 *   Arduino Uno:        CS=10, MOSI=11, SCLK=13, MISO=12 (needs 5 V to 3.3 V
 *                       level shifting)
 */
#include <ADXL355_Driver.h>
#include <SPI.h>
#include <math.h>

namespace {
constexpr uint8_t ChipSelectPin = SS;
adxl355::arduino::SpiBus bus(SPI, ChipSelectPin, 1000000UL);
adxl355::NoexceptDevice sensor(bus);
bool ready = false;

bool check(const __FlashStringHelper *step, adxl355::Status status) {
    if (status == adxl355::Status::Ok) {
        return true;
    }
    Serial.print(step);
    Serial.print(F(" failed: "));
    Serial.println(adxl355::statusString(status));
    return false;
}

bool startSensor() {
    return check(F("probe"), sensor.probe())
        && check(F("reset"), sensor.reset())
        && check(F("range"), sensor.setRange(adxl355::Range::G2))
        && check(F("odr"), sensor.setOdr(adxl355::Odr::Hz125))
        && check(F("measurement mode"),
                 sensor.setPowerMode(adxl355::PowerMode::Measurement));
}
} // namespace

void setup() {
    Serial.begin(115200);
    delay(2000); // give a USB serial port time to appear
    bus.begin();
}

void loop() {
    if (!ready) {
        ready = startSensor();
        if (ready) {
            Serial.println(F("ADXL355 ready: +/-2 g, 125 Hz"));
        }
        delay(1000);
        return;
    }

    const auto g = sensor.readG();
    const auto celsius = sensor.readTemperatureC();
    if (check(F("read"), g.status) && check(F("temperature"), celsius.status)) {
        const float x = g.value.x;
        const float y = g.value.y;
        const float z = g.value.z;
        Serial.print(F("x="));
        Serial.print(x, 4);
        Serial.print(F(" y="));
        Serial.print(y, 4);
        Serial.print(F(" z="));
        Serial.print(z, 4);
        Serial.print(F(" |g|="));
        Serial.print(sqrtf(x * x + y * y + z * z), 4);
        Serial.print(F(" temp_c="));
        Serial.println(celsius.value, 1);
    }
    delay(500);
}
