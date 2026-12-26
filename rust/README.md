# adxl355

Rust driver for the Analog Devices ADXL355 accelerometer. The crate is
distributed as `adxl355-driver` on crates.io and imported as `adxl355`
(`use adxl355::...`). It supports `std` and `no_std` builds, with optional
`embedded-hal` transports behind the `hal` feature, and shares the register and
conversion behavior of the other maintained implementations in this repository.

See the repository root documentation for API status, hardware wiring, and
cross-language verification details.

## Features

`Cargo.toml` defines three features:

- `std` is enabled by default and provides the `std::error::Error`
  implementations.
- With `default-features = false`, the crate builds as a `no_std` library. It
  still uses `alloc` for transport payload buffers.
- `hal` enables the optional `embedded-hal` 1.0 dependency and the SPI/I2C
  adapters in `adxl355::hal`. Core-only users do not need `embedded-hal`.

```toml
[dependencies]
adxl355 = { package = "adxl355-driver", version = "0.1.0", default-features = false }

# Optional embedded-hal SPI/I2C adapters:
# adxl355 = { package = "adxl355-driver", version = "0.1.0", features = ["hal"] }
```

## Quick start

Run the mock-transport example and the feature test suites from the repository
root; no sensor hardware is required:

```bash
cargo run --manifest-path rust/Cargo.toml --example basic
cargo test --manifest-path rust/Cargo.toml --all-features
cargo test --manifest-path rust/Cargo.toml --no-default-features
```

## Device behavior

- `probe` validates `DEVID_AD` (`0xAD`), `DEVID_MST` (`0x1D`), and `PARTID`
  (`0xED`), synchronizes the cached range from `RANGE`, and rejects reserved
  range encodings.
- `Adxl355::new` caches `Range::G2`; `Range::G2`, `Range::G4`, and `Range::G8`
  select ±2g, ±4g, and ±8g with scale factors of 3.9, 7.8, and 15.6 µg/LSB.
- `read_g`/`raw_to_g` convert to g; `read_mps2`/`raw_to_mps2` convert to m/s²
  using 9.80665 m/s² per g.
- `read_temperature_c` uses the nominal conversion
  `T(°C) = 25.0 + (raw - 1885.0) / -9.05`. `read_temperature_raw` reads
  `TEMP2`/`TEMP1` coherently and returns `Error::NotReady` if three attempts do
  not stabilize.
- `reset` writes `0x52` and restores the cached range to `Range::G2`.
- Stateful operations require a successful `probe` first; stateless conversion
  helpers remain usable without a device. The core does not expose FIFO,
  self-test, offset, or public ODR/interrupt configuration methods.

## Typed error handling

The transport trait exposes an associated backend error type. Driver methods
return `Error<T::Error>`, preserving the original transport cause without heap
allocation and distinguishing identity, exact-length, lifecycle, configuration,
not-ready, timeout, unsupported, and restore failures.

The following complete example maps every `Error` variant after a raw read:

```rust
use adxl355::registers::{id, reg};
use adxl355::{Adxl355, Error, Range, StateRequirement, Transport};
use core::convert::Infallible;

struct MockBus {
    registers: [u8; 128],
}

impl Transport for MockBus {
    type Error = Infallible;

    fn read_register(&mut self, register: u8, len: u8) -> Result<Vec<u8>, Self::Error> {
        let start = register as usize;
        let end = start + len as usize;
        Ok(self.registers[start..end].to_vec())
    }

    fn write_register(&mut self, register: u8, data: &[u8]) -> Result<(), Self::Error> {
        let start = register as usize;
        self.registers[start..start + data.len()].copy_from_slice(data);
        Ok(())
    }

    fn delay_ms(&mut self, _ms: u32) {}
}

fn main() {
    let mut bus = MockBus {
        registers: [0; 128],
    };
    bus.registers[reg::DEVID_AD as usize] = id::DEVID_AD;
    bus.registers[reg::DEVID_MST as usize] = id::DEVID_MST;
    bus.registers[reg::PARTID as usize] = id::PARTID;
    bus.registers[reg::RANGE as usize] = Range::G2.to_register();

    let mut device = Adxl355::new(bus);
    if let Err(error) = device.probe() {
        eprintln!("probe failed: {error}");
        return;
    }

    match device.read_raw() {
        Ok(sample) => {
            println!("raw: x={} y={} z={}", sample.x, sample.y, sample.z);
        }
        Err(Error::Transport(source)) => {
            eprintln!("transport failure: {source}");
        }
        Err(Error::InvalidIdentity {
            devid_ad,
            devid_mst,
            partid,
        }) => {
            eprintln!(
                "unexpected identity: DEVID_AD=0x{devid_ad:02X}, DEVID_MST=0x{devid_mst:02X}, PARTID=0x{partid:02X}"
            );
        }
        Err(Error::InvalidResponseLength {
            register,
            expected,
            actual,
        }) => {
            eprintln!("register 0x{register:02X}: expected {expected} bytes, received {actual}");
        }
        Err(Error::InvalidState { required }) => match required {
            StateRequirement::Probed => {
                eprintln!("operation requires a successful probe first");
            }
        },
        Err(Error::InvalidConfiguration { register, value }) => {
            eprintln!("register 0x{register:02X} has unsupported value 0x{value:02X}");
        }
        Err(Error::NotReady) => {
            eprintln!("no coherent sample is ready");
        }
        Err(Error::Timeout) => {
            eprintln!("operation timed out");
        }
        Err(Error::Unsupported) => {
            eprintln!("operation is not supported");
        }
        Err(Error::Restore(source)) => {
            eprintln!("failed to restore device state: {source}");
        }
    }
}
```

This associated-error API is an alpha-stage breaking change from the earlier
string-like/coarse bus error model. Custom transports implement
`type Error = MyBackendError` and return that cause directly.

## Project links

- [Repository](https://github.com/oaslananka/adxl355)
- [Changelog](https://github.com/oaslananka/adxl355/blob/main/CHANGELOG.md)
- [Security policy](https://github.com/oaslananka/adxl355/security/policy)
- [GPL-3.0-only license](https://github.com/oaslananka/adxl355/blob/main/LICENSE)
