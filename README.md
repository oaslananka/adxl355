<div align="center">

# ADXL355

**Precision accelerometer drivers for six languages.**

A shared device contract for **C · C++ · Python · Rust · Node.js/TypeScript · Go**.

[Documentation](docs/api/README.md) · [Install](#installation) · [Quick start](#quick-start) · [Language support](#language-support) · [Hardware](#hardware-validation-status) · [Security](SECURITY.md) · [Ask DeepWiki](https://deepwiki.com/oaslananka/adxl355)

[![PyPI](https://img.shields.io/pypi/v/adxl355?label=PyPI)](https://pypi.org/project/adxl355/)
[![npm](https://img.shields.io/npm/v/%40oaslananka%2Fadxl355?label=npm)](https://www.npmjs.com/package/@oaslananka/adxl355)
[![crates.io](https://img.shields.io/crates/v/adxl355-driver?label=crates.io)](https://crates.io/crates/adxl355-driver)
[![GPL-3.0-only License](https://img.shields.io/github/license/oaslananka/adxl355?label=license)](LICENSE)

[![CI](https://img.shields.io/github/actions/workflow/status/oaslananka/adxl355/ci.yml?branch=main&label=CI)](https://github.com/oaslananka/adxl355/actions/workflows/ci.yml)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/oaslananka/adxl355/codeql.yml?branch=main&label=CodeQL)](https://github.com/oaslananka/adxl355/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/oaslananka/adxl355/badge)](https://scorecard.dev/viewer/?uri=github.com/oaslananka/adxl355)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/13419/badge)](https://www.bestpractices.dev/projects/13419)

<p align="center">
  <a href="https://pepy.tech/projects/adxl355"><img src="https://img.shields.io/pepy/dt/adxl355?label=PyPI%20total" alt="PyPI total downloads" /></a>
  <a href="https://crates.io/crates/adxl355-driver"><img src="https://img.shields.io/crates/d/adxl355-driver?label=crates.io%20total" alt="crates.io total downloads" /></a>
  <a href="https://www.npmjs.com/package/@oaslananka/adxl355"><img src="https://img.shields.io/npm/dt/%40oaslananka%2Fadxl355?label=npm%20total" alt="npm total downloads" /></a>
  <a href="https://gitgem.org/github/oaslananka/adxl355"><img src="https://gitgem.org/api/badge/github/oaslananka/adxl355.svg" alt="GitGem" /></a>
</p>

<p align="center">
  <a href="https://github.com/sponsors/oaslananka"><img src="https://img.shields.io/badge/GitHub-Sponsors-ea4aaa?logo=githubsponsors" alt="GitHub Sponsors" /></a>
  <a href="https://www.buymeacoffee.com/oaslananka"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support-ffdd00?logo=buymeacoffee&amp;logoColor=black" alt="Buy Me a Coffee" /></a>
  <a href="https://github.com/oaslananka/adxl355"><img src="https://img.shields.io/github/stars/oaslananka/adxl355?label=Stars&amp;color=8e65d3" alt="Stars" /></a>
</p>

</div>

---

## Overview

ADXL355 provides cross-platform drivers for the Analog Devices ADXL355
three-axis accelerometer. Each implementation follows the same register,
data-conversion, and probe-before-use contracts, with language-specific bus
adapters and hardware-free regression tests.

- **Consistent behavior:** 20-bit XYZ decoding, g/m/s² conversion, range and power control.
- **Flexible transports:** caller-defined SPI/I²C buses and optional Linux integrations where implemented.
- **Measured evidence:** cross-language CI, bounded Raspberry Pi 5 SPI/I²C checks, and documented supply-chain controls.

## Installation

| Language | Install | Package |
| :-- | :-- | :-- |
| **Python** | `pip install adxl355` | [PyPI](https://pypi.org/project/adxl355/) |
| **Rust** | `cargo add adxl355-driver` | [crates.io](https://crates.io/crates/adxl355-driver) |
| **Node.js** | `npm install @oaslananka/adxl355` | [npm](https://www.npmjs.com/package/@oaslananka/adxl355) |
| **Go** | `go get github.com/oaslananka/adxl355/go@v0.3.1` | [Source tag](https://github.com/oaslananka/adxl355/tree/go/v0.3.1) |
| **C / C++** | Build and install with CMake | [Source and releases](https://github.com/oaslananka/adxl355/releases) |

The current release is `0.3.1`; `0.3.0` added ESP32 and Arduino support. Releases
from `0.2.0` on are GPL-3.0-only; `0.1.0` and earlier releases stay under MIT. It did not have new paired SPI/I2C hardware
acceptance; the physical evidence listed here comes from `0.1.0-alpha.3`.
Current `main` may contain additional unreleased work; use tagged
releases when a fixed software revision is required.

## Quick start

Develop and run tests from the repository root without connected sensor hardware.
For an example, the Python implementation supports a local mock-driven read:

```bash
python3 -m pip install --no-deps -e ./python
PYTHONPATH=python/src python3 python/examples/basic_read.py
```

<details>
<summary><strong>Commands for C, C++, Python, Rust, Node.js, Go and optional Linux adapters</strong></summary>

These commands are reproducible from a clean checkout. Build, test, and
mock-driven example commands do not require real hardware; the Linux adapter
example commands called out below open kernel device nodes and need the
documented bus hardware.

### Python

```bash
python3 -m pip install --no-deps -e ./python
PYTHONPATH=python/src python3 python/examples/basic_read.py
```

### C

```bash
cmake -S c -B build/c -DADXL355_BUILD_TESTS=ON -DADXL355_BUILD_EXAMPLES=ON
cmake --build build/c
ctest --test-dir build/c --output-on-failure
./build/c/examples/basic_read
```

### C++

```bash
cmake -S c -B build/c-core -DADXL355_BUILD_TESTS=OFF -DADXL355_BUILD_EXAMPLES=OFF
cmake --build build/c-core
cmake -S cpp -B build/cpp -DADXL355_BUILD_TESTS=ON -DADXL355_BUILD_EXAMPLES=ON -DCMAKE_PREFIX_PATH="$PWD/build/c-core"
cmake --build build/cpp
ctest --test-dir build/cpp --output-on-failure
```

Installed consumers can select `adxl355::cpp` for the owning exception API or
`adxl355::cpp_noexcept` for the stack-owned `Status`/`Result<T>` API.

The representative Arduino compile fixture uses the repository's hash-locked
PlatformIO toolchain and does not require sensor hardware:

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

This compile proves only the pinned Arduino Uno/AVR package surface. It is not a
physical Arduino HIL result.

### Rust

```bash
cargo test --manifest-path rust/Cargo.toml --all-features
cargo run --manifest-path rust/Cargo.toml --example basic
```

### Node.js

```bash
cd node
npm ci --ignore-scripts
npm run build
npm test
```

### Node.js Linux adapters

The root package remains transport-agnostic. Linux hardware adapters are exposed
through `@oaslananka/adxl355/linux/spi` and `@oaslananka/adxl355/linux/i2c`.
`spi-device` and `i2c-bus` are exact optional dependencies; core-only consumers
can install with `npm install --omit=optional @oaslananka/adxl355`.

```bash
cd node
npm ci --ignore-scripts
npm rebuild spi-device i2c-bus --foreground-scripts
npm run build
node examples/linux-i2c.mjs --bus 1 --address 29 --bus-hz 100000 --samples 8
```

This example command requires the configured `/dev/i2c-*` device node and a
connected sensor; it does not run on a machine without that hardware. The
examples are finite, restore standby, and close native descriptors. Native
module build tools are required when optional adapters are installed.

### Go

```bash
cd go
go mod verify
go test ./...
go test -race ./...
go build ./...
```

The maintained `adxl355/linuxio` package supports Linux amd64 and arm64. Each
transport owns its opened device descriptor until `Close`; repeated `Close` calls
are safe. The I2C `BusHz` field records and validates the externally configured
adapter rate but does not reprogram the kernel adapter clock.

Bounded hardware examples require a connected sensor and never run indefinitely:

```bash
cd go
go run ./examples/linux_spi --bus 0 --device 0 --speed-hz 1000000 --samples 8 --timeout 10s
go run ./examples/linux_i2c --bus 1 --address 0x1D --bus-hz 400000 --samples 8 --timeout 10s
```

Both commands probe identity, read temperature, collect a finite sample count, and
restore standby before closing the descriptor. SPI and I2C were physically
verified on Raspberry Pi 5, including the paired final `v0.1.0-alpha.3` HIL runs
listed above.

</details>

## Language support

| Implementation | Supported core | Important boundaries |
| --- | --- | --- |
| **C** | Full base driver and callback bus | Extended FIFO, offsets, self-test and DRDY; Linux SPI example only |
| **C++** | C-core wrapper, exception and no-exception APIs | User-supplied bus; Arduino compile fixture is not physical validation |
| **Python** | Core driver, Linux SPI and I2C adapters | Extended FIFO, calibration, self-test and a bounded GPIO/DRDY reference |
| **Rust** | `no_std` core and optional `embedded-hal` | No public FIFO/self-test/DRDY methods or bundled Linux adapter |
| **Node.js** | Core driver, optional Linux SPI and I2C adapters | No public FIFO/self-test/DRDY methods |
| **Go** | Core driver with Linux SPI/I2C adapters | No public FIFO/self-test/DRDY methods; current `main` requires Go ≥1.26 |

## Current status

All six implementations provide the tested core device path: probe, reset,
range and power-mode control, raw XYZ reads, acceleration conversion,
temperature, status, and stateless decode/conversion helpers. Feature coverage
outside that core is intentionally language-specific.

<details>
<summary><strong>Full six-language capability and hardware-evidence matrix</strong></summary>

| Language | Core device API | ODR configuration | FIFO support | Self-test response | DRDY / event flow | Linux SPI adapter | Linux I2C adapter | embedded-hal SPI/I2C | Packaging dry run | Physical HIL evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| C | Yes | Yes | Bounded count/decode/read, caller storage | Yes, bounded measured response | Internal-clock DRDY/INT1/INT2 configuration; no GPIO loop | Example only | No | No | Yes, CMake install/export | Raspberry Pi 5 SPI response pass; C DRDY API is unit/sanitizer verified |
| C++ | Yes, C wrapper | Yes | No public method | No public wrapper | No public wrapper | User `BusInterface` | User `BusInterface` | Arduino SPI compile fixture | Yes, CMake install/export plus PlatformIO pack | [ESP32-S3 SPI smoke run](embedded/README.md#hardware-smoke-run) |
| Python | Yes | Yes | Bounded count/decode/read, typed partial results | Yes, bounded measured response | Internal-clock DRDY/INT configuration plus bounded libgpiod reference | Yes, `spidev` | Yes, `smbus2` | No | Yes, sdist/wheel | Raspberry Pi 5 I2C + dedicated DRDY/GPIO17 pass at `002173d` |
| Rust | Yes | No | No public method | No public method | No public method | No Linux-specific adapter | No Linux-specific adapter | Yes | Yes, `cargo package` | No language-specific physical pass |
| Node.js | Yes | No | No public method | No public method | No public method | Yes, optional `spi-device` adapter | Yes, optional `i2c-bus` adapter | No | Yes, `npm pack` plus core-only smoke | Raspberry Pi 5 SPI and I2C bounded example passes |
| Go | Yes | No | No public method | No public method | No public method | Yes, `adxl355/linuxio` on Linux amd64/arm64 | Yes, `adxl355/linuxio` on Linux amd64/arm64 | No | Module/build and cross-build checks | Raspberry Pi 5 SPI and I2C bounded example passes |

“User transport” means the driver exposes a bus contract but does not ship a
Linux device adapter for that language. Release `0.3.1` is available as `adxl355` on PyPI, `adxl355-driver` on crates.io (imported as `adxl355`), and `@oaslananka/adxl355` on npm. The nested Go module is discoverable through its immutable `go/v0.3.1` tag. Current `main` may contain additional unreleased work beyond those immutable package artifacts.

</details>

## Implemented and verified

<details>
<summary><strong>Implemented and verified functionality, security, and testing</strong></summary>

- Shared datasheet-derived register specification and golden test vectors.
- Exact-length transport validation and stable driver-level bus errors.
- Probe-before-use lifecycle and standby-safe range/configuration behavior.
- Raw 20-bit decode, g and m/s² conversion, temperature, and status reads.
- C/Python signed hardware-offset APIs and deterministic raw-LSB calibration helpers.
- C/Python electrostatic self-test response APIs with bounded `DATA_RDY` polling,
  exact register restoration, and optional caller-owned thresholds.
- C/Python FIFO contracts with shared marker/empty/framing vectors, bounded complete
  XYZ reads, caller-owned storage in C, and typed partial-progress errors in Python.
- C/Python internal-clock data-ready configuration that distinguishes the always-active-high dedicated DRDY pin from DATA_RDY routed to INT1/INT2, preserves unrelated register bits, and performs exact rollback on failure.
- A finite Linux Python libgpiod v2 reference flow with blocking rising-edge waits, kernel monotonic timestamps, GPIO sequence-gap accounting, timeout/overrun/transport errors, and safe cleanup; it is not a daemon or a portable-core GPIO dependency.
  The dedicated Raspberry Pi 5 fixture produced 32/32 unique I2C samples from GPIO17 with zero sequence gaps and zero FIFO overruns at exact commit `002173d0c8dae8b15261b6d00cf011011cf8db7c`; this does not claim SPI or INT1/INT2-routed interrupt validation.
- C++ ODR configuration, an owning exception API, a stack-owned `Status`/`Result<T>` no-exception API, and a hash-locked Arduino Uno PlatformIO compile fixture.
- Mock-based tests in all six languages and a required zero-skip vector gate.
- CI quality gates for sanitizers, lint/type analysis, package smoke tests,
  dependency auditing, CodeQL, race detection, and coverage reporting.
- Grouped dependency updates, immutable workflow action pins, release SBOM and
  high-severity vulnerability gates, and OIDC-backed artifact attestations.
- Manual-only Linux SPI/I2C HIL workflow with sanitized diagnostic evidence.
- Go `adxl355/linuxio` transports for 64-bit Linux spidev and i2c-dev, with explicit descriptor ownership, inspectable operation errors, exact transfer validation, and bounded SPI/I2C examples.
- Node.js Linux SPI/I2C subpath adapters with exact optional native dependencies, explicit close ownership, one-message SPI framing, exact I2C byte counts, and bounded examples.

</details>

## Explicitly not claimed

**Do not infer feature support from register constants or cross-language names.**
Physical acceptance applies only to the exact documented fixtures and revisions.

<details>
<summary><strong>Language-specific API limits and non-goals</strong></summary>

Register constants document the chip, but **Register presence does not imply a public API**. `FIFO_DATA`, offset registers, and `SELF_TEST` are represented in
the register map. Bounded FIFO count/decode/read methods are implemented only in
C and Python; C++, Rust, Node.js, and Go do not expose them. Internal-clock
data-ready configuration is implemented only in C and Python. The bounded Linux
GPIO reference is Python-only, owns no background thread, and is not an unbounded
daemon; the other language packages expose no interrupt or continuous-acquisition
method. Signed offset programming, calibration helpers, and
electrostatic self-test response measurement are implemented only in C and Python. The self-test APIs report measured response;
they do not apply undocumented factory acceptance limits or imply parity in the
other languages. The Arduino Uno fixture proves package and exception-free AVR
compilation only; it is not physical Arduino hardware evidence and does not imply
support for boards or frameworks that are not built in CI.

</details>

## Hardware validation status

The published [`v0.1.0-alpha.3`](https://github.com/oaslananka/adxl355/releases/tag/v0.1.0-alpha.3)
prerelease records paired Raspberry Pi 5 HIL evidence on exact commit
`71de69b8727a9f8eef254de586d9bce7bc8fa8ac`. SPI [run 30736413982](https://github.com/oaslananka/adxl355/actions/runs/30736413982)
and I2C [run 30736668298](https://github.com/oaslananka/adxl355/actions/runs/30736668298)
both captured 32/32 unique samples, verified identity `0xAD/0x1D/0xED` and
revision `0x01`, measured 29.1989 °C, and restored standby, ±2 g, and the default
ODR. Permanent sanitized release assets are `hil-spi-30736413982.json` and
`hil-i2c-30736668298.json`; the I2C release fixture used address `0x1D` at
100 kHz.

<details>
<summary><strong>Detailed physical validation logs and historical feature runs</strong></summary>

The manual HIL workflow has a successful Raspberry Pi 5 SPI result on `main`
([run 30725059679](https://github.com/oaslananka/adxl355/actions/runs/30725059679)): the ADXL355 returned revision `0x01` and 32 unique samples. The Go
`adxl355/linuxio` SPI example was independently exercised at 1 MHz from exact code
commit `08273bff4611a33f1b88dae6a08c92d5199eab28`. The bounded run reported
`28.0939 °C`, captured 32 nonzero samples with 29 unique XYZ tuples, and an
independent post-run register read confirmed `POWER_CTL=0x01` (standby). The
C/Python self-test implementation was also exercised over SPI on code commit
`12d6206393223439e14b8e36b97e567751e8f8bb`: two independent 64-sample runs
measured approximately 0.342 g X, 0.339 g Y, and 1.419 g Z response, and a third
run passed the Rev.D min/max windows. Every run restored `SELF_TEST`, `RANGE`,
`FILTER`, and `POWER_CTL` exactly. This is feature evidence, not final
release-candidate HIL evidence. I2C feature evidence also passed on `main` in
[run 30734635341](https://github.com/oaslananka/adxl355/actions/runs/30734635341):
the `0x1D` fixture returned revision `0x01`, 28.6464 °C, and 32 unique samples.
The exact-`main` Go I2C example independently captured 32 nonzero, unique samples
and restored `POWER_CTL=0x01`. These earlier runs remain feature-specific history;
the paired final release evidence is recorded above. Wiring, runner setup,
supported bus settings, diagnostics, and evidence requirements are documented in
[`docs/hardware-testing.md`](docs/hardware-testing.md).

</details>

## Device lifecycle contract

Creating a driver object only stores the transport; it does not verify hardware.
Call `probe()` successfully before stateful hardware operations. Stateless decode
and unit-conversion helpers remain usable without a device.

| Language | Required startup | Pre-probe error |
|---|---|---|
| C | `adxl355_init()` → `adxl355_probe()` | `ADXL355_ERR_STATE` |
| C++ | construct `Device` or `NoexceptDevice` → `probe()` | `InvalidStateError` or `Status::InvalidState` |
| Python | construct `ADXL355` → `probe()` | `DeviceStateError` |
| Rust | `Adxl355::new()` → `probe()` | `Error::InvalidState` |
| Node.js | construct `ADXL355` → `await probe()` | `DeviceStateError` |
| Go | `New()` → `Probe()` | `ErrInvalidState` |

All transports must return exactly the requested read length. Zero, truncated,
and overlong responses are rejected before indexing. C and C++ callbacks return
the exact transferred byte count on success and a negative value on failure.

## Downloads

Download badges above show the best available **source-specific** metrics:
PyPI and crates.io all-time downloads, plus npm downloads over the last
30 days. These counts are **not unique users**, may include cache, CI and
mirror traffic, and **must not be added into a project-wide total**.

GitHub's verified [release bundle and accompanying checksums/SBOMs](https://github.com/oaslananka/adxl355/releases/tag/v0.1.0-alpha.3)
are available separately. A bundle-only GitHub badge was omitted because the
provider also displayed the long asset filename instead of a clean total.
Registry counts are not summed with release-asset downloads.

## Participate and report issues

- [Contribute changes and run required tests](CONTRIBUTING.md)
- [Report bugs or request improvements](https://github.com/oaslananka/adxl355/issues)
- [Report vulnerabilities privately](SECURITY.md)
- [Browse source explanations on DeepWiki](https://deepwiki.com/oaslananka/adxl355) (third-party reference; source files remain authoritative)
- [Review OpenSSF Best Practices self-assessment](https://www.bestpractices.dev/projects/13419)
- [Inspect proposed Best Practices evidence](.bestpractices.json)

The OpenSSF Best Practices badge reports the live, independently hosted project
self-assessment. The repository evidence file only proposes answers and does not
itself award a badge. The OpenSSF Scorecard badge links to the latest external
supply-chain analysis, which is distinct from the Best Practices badge.

## Documentation

- [Generated public API references for all maintained languages](docs/api/README.md)
- [Architecture](docs/architecture.md)
- [Governance, maintainer responsibilities, and continuity limits](docs/governance.md)
- [12-month maintenance roadmap](docs/roadmap.md)
- [Security requirements, threat model, and assurance argument](docs/security/assurance-case.md)
- [Testing and CI](docs/testing.md)
- [Measured coverage and reproducible-build evidence](docs/quality-evidence.md)
- [Physical hardware validation](docs/hardware-testing.md)
- [Calibration procedure](docs/calibration.md)
- [Versioning and package names](docs/versioning.md)
- [Security and supply-chain policy](docs/security/supply-chain.md)
- [Release verification and publishing](docs/publishing.md)

## License

[GPL-3.0-only](LICENSE)
