# Testing

## Overview

This project uses a dual testing strategy:

1. **Hardware-free tests** (default, mandatory)
2. **Hardware-in-the-loop tests** (manual-only, separated)

For current statement-coverage measurements, limits, and opt-in independent
package reproduction, see [quality evidence](quality-evidence.md).

## C Tests

### Prerequisites

```bash
# CMake >= 3.14, C99 compiler
cmake -S c -B c/build -DADXL355_BUILD_TESTS=ON -DADXL355_BUILD_EXAMPLES=ON
cmake --build c/build
ctest --test-dir c/build --output-on-failure
```

### Test Structure

Tests use a minimal custom test framework (no external dependency):
- `tests/test_adxl355.c` — main test suite
- `tests/test_mock_bus.c` / `test_mock_bus.h` — mock transport

### What's Tested

- `decode_raw20` with zero, positive max, negative min, negative one
- `raw_to_g` at 2g/4g/8g ranges
- `raw_to_mps2` conversion
- Null pointer handling in public API
- Probe success and failure
- Register write verification (range writes to correct register)
- Read raw reads 9 bytes
- Status string mapping
- Power mode transitions
- Software reset

## Python Tests

### Prerequisites

```bash
python -m pip install --no-deps -e ./python
python -m pip install pytest ruff mypy
```

### Running

```bash
PYTHONPATH=python/src python -m pytest python/tests -v
```

### What's Tested

- Register/range/power enum correctness
- 20-bit raw decode (5 shared test vectors + parametrized)
- Raw-to-g and raw-to-m/s² conversion
- Mock transport probe (success and failure)
- Set/get range
- Set power mode
- Read raw data via mock
- Temperature readout
- Status register
- Software reset
- Invalid configuration handling
- Dedicated DRDY versus DATA_RDY-to-INT1/INT2 configuration, internal-sync rejection, unrelated-bit preservation, exact rollback, and no STATUS clear during configuration
- Bounded libgpiod event acquisition with kernel timestamps, sequence-gap accounting, timeout, overrun, transport failure, and cleanup behavior using fake event sources

## Rust Tests

### Prerequisites

```bash
# Rust toolchain (rustc, cargo)
```

### Running

```bash
cd rust
cargo test
```

### What's Tested

- 20-bit raw decode vectors
- Raw-to-g conversion
- Raw-to-m/s² conversion
- Device probe via mock transport
- Set range via mock
- Power mode via mock
- Software reset

## Node.js Tests

### Prerequisites

```bash
# Node.js 22, 24, or 26
cd node
npm ci --ignore-scripts
```

### Running

```bash
cd node
npm test
```

### What's Tested

- 20-bit raw decode vectors
- Raw-to-g conversion
- Raw-to-m/s² conversion
- Device probe via mock transport
- Read raw via mock
- Set/get range via mock
- Power mode via mock

## Go Tests

### Prerequisites

```bash
# Go >= 1.26 (CI tests the oldest supported version and the current one)
```

### Running

```bash
cd go
go mod verify
go vet ./...
go test -race ./...
go test -covermode=atomic -coverprofile=coverage.out ./...
go tool cover -func=coverage.out
go build ./...
GOOS=linux GOARCH=arm64 go build ./...
GOOS=linux GOARCH=arm go build ./...
GOOS=windows GOARCH=amd64 go build ./...
GOOS=darwin GOARCH=arm64 go build ./...
```

### What's Tested

- shared raw decode, conversion, lifecycle, temperature, and transport-contract behavior;
- Linux SPI Mode 0 framing, 100 kHz–10 MHz bounds, exact ioctl byte counts, open/configure cleanup, idempotent close, and errno preservation;
- Linux I2C address/rate validation, adapter capability checks, combined `I2C_RDWR` register reads, exact message counts, and close ownership;
- kernel ioctl structure sizes and request encoding on the supported 64-bit Linux ABI;
- bounded example cancellation, data-ready timeout, output failure, sample limits, and standby restoration; and
- non-Linux and unsupported Linux architecture stubs through cross-builds.

The public Linux implementation is compiled only for Linux amd64 and arm64. Other
platforms retain the portable `Transport` interface and receive an inspectable
`linuxio.ErrUnsupported` from the maintained constructors. The I2C `BusHz` value
is a declared external adapter setting; the package does not silently alter global
kernel bus timing.

## Cross-Language State Contract Tests

All language suites verify the same device-state behavior:

- pre-probe hardware operations fail without transport access;
- successful probe synchronizes range and leaves the sensor in standby;
- range and supported ODR/filter changes enter and restore measurement mode;
- already-standby configuration avoids redundant power writes;
- target-write failures restore the prior mode without changing cached state; and
- restore failures leave cached configuration consistent with the successful
  hardware write.

## Shared Negative Transport Checklist

`spec/transport_contract.json` defines the required malformed-response cases:

| IDs | Requested bytes | Invalid responses |
|---|---:|---:|
| `TR-1-ZERO`, `TR-1-OVERLONG` | 1 | 0, 2 |
| `TR-2-ZERO`, `TR-2-TRUNCATED` | 2 | 0, 1 |
| `TR-9-ZERO`, `TR-9-TRUNCATED` | 9 | 0, 8 |

C, Python, Rust, Node.js, and Go execute the same behavioral checklist. C++ verifies
the C core mapping through both the owning exception wrapper and the stack-owned
no-exception wrapper. Tests additionally inject native read/write failures and
require the stable driver-level bus error/status rather than an index exception,
panic, or fabricated numeric result.

## Data-ready and continuous-acquisition verification

C sanitizer tests and Python unit tests verify the same internal-clock contract:

- dedicated DRDY enable is independent from `DATA_RDY` routing to INT1/INT2;
- dedicated DRDY remains active high while `RANGE.INT_POL` controls only INT1/INT2;
- `SYNC` external-clock/synchronization modes are rejected before any write;
- unrelated `INT_MAP`, `RANGE`, and `POWER_CTL` bits survive configuration;
- measurement mode is restored, target failures roll back exact saved bytes, and
  rollback failures use a distinct restore error; and
- configuration never reads `STATUS` and therefore does not clear DATA_RDY.

The Linux acquisition tests inject a fake libgpiod v2 request and event source.
They require blocking `wait_edge_events`, rising-edge detection, monotonic kernel
timestamps, line sequence numbers, finite sample/deadline bounds, no `while True`
or sleep-based GPIO polling, explicit missed-event and FIFO-overrun reporting,
partial-result transport errors, and unconditional GPIO/bus closure. The physical GPIO17/DRDY result is separate HIL evidence: commit `002173d0c8dae8b15261b6d00cf011011cf8db7c` passed 32/32 unique I2C samples with zero gaps/overruns and safe restoration; it is not inferred from unit tests and does not cover SPI or INT1/INT2 routing.

Local deterministic commands:

```bash
PYTHONPATH=python/src python -m pytest \
  python/tests/test_data_ready.py python/tests/test_drdy_acquisition.py -v
cmake -S c -B build/c-drdy -DADXL355_BUILD_TESTS=ON \
  -DADXL355_ENABLE_SANITIZERS=ON -DADXL355_WARNINGS_AS_ERRORS=ON
cmake --build build/c-drdy && ctest --test-dir build/c-drdy --output-on-failure
```

## Generated API references

Compact references for C, C++, Python, Rust, Node.js/TypeScript, and Go are
committed below `docs/api/`. They are generated from the same normalized public
surface used by the additive compatibility gate, so documentation drift cannot be
hidden by manually editing signatures.

```bash
python scripts/generate_api_reference.py
python scripts/generate_api_reference.py --verify
```

The required `Cross-language Consistency` job runs verification. Native HTML or
terminal documentation remains transient: use each reference page's documented
`cargo doc`, `pydoc`, TypeScript build, CMake, or `go doc` command when richer
language-native output is needed.

## Embedded C++ compile gate

`Embedded (Arduino Uno)` is a required GitHub-hosted job. It installs PlatformIO
Core from `requirements/python/platformio.txt` with SHA-256 enforcement, packs the
root Arduino library, checks that only reviewed source/package files are exported,
and compiles `embedded/platformio/uno` with exceptions disabled.

The fixture pins the AVR platform version in `embedded/platformio/uno/platformio.ini`,
Arduino Uno, and the Arduino framework. It proves
package layout, the thin Mode 0 SPI adapter, AVR C++11 compatibility, and reuse of
the authoritative C core. Its reviewed PlatformIO environment deliberately
omits the web/server dependency stack and supports only version, pack,
and build commands. It does not access the Raspberry Pi HIL runner, secrets, or
physical hardware, and it does not claim compatibility for unbuilt boards,
frameworks, PlatformIO Home, or remote/server commands.

Local reproduction:

```bash
python3 -m venv .venv-platformio
. .venv-platformio/bin/activate
export PIP_CONFIG_FILE=/dev/null
export PIP_INDEX_URL=https://pypi.org/simple
export PIP_EXTRA_INDEX_URL=
python -m pip install --require-hashes --no-deps --only-binary=:all: \
  -r requirements/python/platformio.txt
PLATFORMIO_CORE_DIR="${TMPDIR:-/tmp}/adxl355-platformio" pio pkg pack . \
  --output /tmp/adxl355-arduino.tar.gz
PLATFORMIO_CORE_DIR="${TMPDIR:-/tmp}/adxl355-platformio" pio run -d embedded/platformio/uno
```

## ESP32 compile gates

`arduino-esp32` compiles `examples/BasicRead` with `arduino-cli` for ESP32-S3
(arduino-esp32 3.3.13) and Arduino Uno. `platformio-esp32` compiles the same
sketch with the pinned `espressif32` platform. `esp-idf` builds
`examples/esp_idf_basic_read` with ESP-IDF 5.5.7 (ESP32-S3 and ESP32) and 6.1.1
(ESP32-S3). The C tests build the ESP-IDF SPI adapter against stand-in headers.
These are compile and mock evidence, not physical HIL. The one manual ESP32-S3
run is recorded in [embedded/README.md](../embedded/README.md).

## Required CI Quality Gates

The primary workflow keeps stable language job names while enforcing more than
unit-test success:

- **C/C++:** warnings as errors, AddressSanitizer, UndefinedBehaviorSanitizer,
  and independent installed-package consumer builds through
  `scripts/smoke_cmake_packages.sh`.
- **Python:** 3.11/3.12/3.13/3.14/3.15 tests, Ruff, strict mypy for the package and public
  examples, sdist/wheel construction, isolated wheel installation, and example
  smoke execution.
- **Rust:** rustfmt, all-feature and optional-HAL clippy, all-feature and
  no-default-feature tests, documentation tests, and `cargo package` verification.
- **Node.js:** supported Node 22/24/26 tests, TypeScript build/type checking,
  exact optional native-module rebuild/load checks, allow-listed npm package
  contents, a core-only clean-install smoke, and an audit gate at moderate
  severity. The bounded I2C example has a Raspberry Pi 5 physical pass at `0x1D`;
  the Node SPI physical example remains pending.
- **Go:** gofmt, vet, the race detector, and a full coverage profile plus
  function report. Coverage is reported as evidence and is not reduced to an
  arbitrary pass/fail percentage.

Run the native package smoke locally with:

```bash
./scripts/smoke_cmake_packages.sh
```

### SonarQube Cloud analysis in GitHub Actions

`.github/workflows/sonar.yml` performs the repository's SonarQube Cloud analysis
from GitHub Actions. SonarQube Cloud Automatic Analysis must remain disabled so a
commit is not analyzed by two competing methods. The workflow uses full Git
history, a merged C/C++ compilation database, the Go coverage profile, and a
branch-coverage report for the tested Sonar summary helper. The
official scanner action is pinned to an immutable commit and authenticates with
the repository's `SONAR_TOKEN` secret; no token value belongs in the repository
or workflow logs.

For each trusted same-repository pull request and each relevant `main` change:

- the **SonarQube Cloud** Actions job contains scanner configuration, language,
  coverage-import, parse, and upload diagnostics;
- the run's **Job Summary** contains the Quality Gate conditions, bounded project
  measures, and a limited list of non-security issues with file and line context;
- SonarQube Cloud's GitHub check supplies pull-request decoration and the final
  Quality Gate result; and
- security-related issue details are deliberately omitted from public logs and
  summaries. Their count and dashboard link remain visible for private triage.

The Sonar job is initially supplemental rather than a required merge check while
the inherited Quality Gate findings are being reproduced and corrected. Promote
it to a required ruleset context only after successful pull-request and `main`
runs are stable and the Quality Gate is green without suppressing confirmed
findings.

## Bounded fuzzing

The required `Fuzz smoke` job runs only on a GitHub-hosted Ubuntu runner. It never
uses the Raspberry Pi HIL runner, registry credentials, Doppler configuration, or
production secrets. `Cross-language Consistency` depends on this job, so a fuzz
failure blocks merge through the existing stable required check.

The C target uses Clang libFuzzer with AddressSanitizer and
UndefinedBehaviorSanitizer. It mutates raw decode inputs and exact, zero, partial,
overlong, and failed transport responses across probe, raw XYZ, temperature,
configuration, offset, and reset paths. Pull-request execution is bounded to
10,000 runs or 30 seconds, a two-second per-input timeout, 1,024 MiB RSS, and
1,024-byte inputs.

The Python target uses a fixed seed to mutate raw 20-bit decode, exact-length
transport responses, and release archive member/path classification. It requires
both accepted and rejected paths in every CI run and writes one minimal JSON
reproducer only when an unexpected failure occurs.

Local deterministic commands:

```bash
# Python and release-tool boundary mutations
PYTHONPATH=python/src python scripts/fuzz_python_boundaries.py   --iterations 10000 --seed 355 --artifact-dir artifacts/fuzz

# Clang/libFuzzer target
cmake -S c -B build/fuzz   -DCMAKE_C_COMPILER=clang   -DADXL355_BUILD_FUZZERS=ON   -DADXL355_ENABLE_SANITIZERS=ON   -DADXL355_WARNINGS_AS_ERRORS=ON
cmake --build build/fuzz --target fuzz_adxl355
build/fuzz/fuzz/fuzz_adxl355   -runs=10000 -max_total_time=30 -timeout=2 -rss_limit_mb=1024   -max_len=1024 scripts/fuzz_corpus/raw
```

The small committed corpus contains only reviewed seed inputs. Generated corpora,
coverage profiles, and raw service dumps are not committed. A confirmed crash is
reduced to the smallest useful reproducer, fixed, and preserved as a normal
regression test. CI uploads crash reproducers only on failure and retains them for
five days. Continuous-service enrollment such as OSS-Fuzz remains a separate
maintainer decision after target ownership and signal quality are stable.


### Required status-check lifecycle

The active `main` ruleset requires the repository-owned C, C++, Python, Rust,
Node.js, Go, cross-language consistency, dependency-review, and primary CodeQL
job contexts. Physical HIL and optional third-party SaaS checks are intentionally
not required on every pull request.

A required job must never be renamed or removed in one step. Use this sequence:

1. add the replacement job/context while the old context still exists;
2. verify both contexts complete on a pull request;
3. update the live ruleset to require the replacement context while retaining
   the old context until the workflow change is merged;
4. merge the workflow rename/removal and verify the replacement on both a pull
   request and `main`;
5. remove the retired context from the ruleset and re-read the ruleset through
   the GitHub API.

Before every ruleset mutation, export the current ruleset JSON. If a valid pull
request cannot satisfy the new gate, restore that captured required-check set
and investigate the workflow/context mismatch without bypassing CI.

## Verified native build matrix

The portable C and C++ surfaces are required to build, test, install, and pass
downstream CMake consumer smoke checks on these GitHub-hosted environments (the
runner labels configured in `.github/workflows/ci.yml`):

| Environment | Compiler / architecture | Verification |
|---|---|---|
| Linux x64 | GCC | warnings, ASan/UBSan, unit tests, install/export |
| Linux x64 | Clang | warnings, ASan/UBSan, unit tests, install/export |
| Linux ARM64 | GCC / AArch64 | native unit tests and install/export |
| macOS ARM64 | AppleClang | native unit tests and install/export |
| Windows x64 | MSVC | native unit tests and install/export |

The Linux `spidev` example is built only when `CMAKE_SYSTEM_NAME` is `Linux`.
Platform jobs validate portable library behavior; they are not physical sensor
validation. Only the manual HIL workflow may establish SPI/I2C hardware evidence.
All native platform jobs are dependencies of the required
`Cross-language Consistency` check, so a platform failure blocks merge without
adding unstable matrix-generated ruleset context names.

Run the Windows package consumer smoke locally from PowerShell with:

```powershell
./scripts/smoke_cmake_packages.ps1
```

## Public API compatibility baseline

`spec/compatibility/public-api.json` is generated from the maintained C/C++
headers, Python exports and signatures, Rust public declarations, TypeScript
exports, and Go exported declarations. The required `Cross-language Consistency`
job verifies that every baseline declaration still exists with the same
normalized signature. Additive API entries do not fail the check.

Refresh the baseline only after reviewing the generated diff:

```bash
python scripts/check_public_api.py --write
python scripts/check_public_api.py
```

An additive baseline expansion needs normal tests and documentation. Removing or
changing a baseline declaration requires an intentional baseline edit and a
changed `CHANGELOG.md` entry with an explicit `**Breaking (<surface>):**`
marker. Pull-request CI compares the new baseline with the base commit and rejects
a removal/signature change without that evidence. Do not edit declarations in
the JSON by hand to hide a compatibility failure.

The source-based extractors are compatibility tripwires, not full language ABI
proofs. C/C++ binary ABI, Python behavioral compatibility, Rust SemVer legality,
TypeScript structural typing, and Go module compatibility still require the
language-specific package and consumer tests. New language features that cannot
be normalized safely must document that limitation and add an independent
consumer fixture before baseline coverage is weakened.

## Package and release size budgets

`spec/compatibility/package-size-budgets.json` records reviewed compressed-size
budgets for Python wheel/sdist, Rust crate, npm tarball, Go module archive,
native C/C++ archive, and the aggregate release bundle. Release jobs write a
`SIZE_REPORT.json` beside each package; the final bundle writes
`RELEASE_SIZE_REPORT.json`. Missing, duplicate, or oversized artifacts fail the
release gate.

Measure a local artifact directory without enforcing a budget:

```bash
python scripts/check_package_sizes.py --directory /path/to/artifacts --measure
```

A budget increase requires a clean-checkout before/after measurement, an
explanation of the added package content, and review of whether generated files,
tests, maps, debug symbols, or unrelated assets leaked into the archive. Do not
raise a limit merely to make CI green. Size budgets are regression signals, not
claims about memory use, runtime allocation, or embedded flash/RAM suitability.

## Local performance benchmarks

The standalone C and Rust benchmark suites measure driver CPU overhead using
in-memory mock register files only. They do not exercise physical hardware and
do not establish sensor timing or bus performance. Benchmarks run on demand;
normal CI continues to validate functional behavior and compatibility.
These standalone projects are not part of any published package.

```bash
# C core (Google Benchmark)
cmake -S benchmarks/c -B build/bench-c
cmake --build build/bench-c --parallel
./build/bench-c/adxl355_c_bench --benchmark_min_time=0.1s

# Rust (Divan)
cd benchmarks/rust
cargo bench --locked
```

## Hardware-in-the-Loop Tests

Physical validation is implemented as the explicit CLI
`scripts/hil_runner.py` and the manual-only `.github/workflows/hil.yml`
workflow. Neither is part of default unit-test discovery or pull-request CI.
The runner supports Linux SPI and I2C fixtures, validates identity, device
revision, reset, range/ODR configuration, temperature, raw XYZ, and a bounded
continuous-read sequence, then writes a sanitized JSON evidence report.

The runner framework and failure paths are covered by ordinary unit tests, but a
real HIL result is valid only when the workflow runs on a connected ADXL355. See
[`docs/hardware-testing.md`](hardware-testing.md) for voltage limits, wiring,
self-hosted runner setup, commands, report contents, and troubleshooting.

```bash
# Explicit local SPI example; requires a physical /dev/spidev0.0 fixture
python scripts/hil_runner.py --transport spi --spi-bus 0 --spi-device 0

# Explicit local I2C example; requires a physical /dev/i2c-1 fixture
python scripts/hil_runner.py --transport i2c --i2c-bus 1 --i2c-address 0x1D
```

## Cross-Language Test Vector Verification

`spec/test_vectors.json` is the authoritative decode and acceleration reference.
The required CI gate runs the same verifier from a clean checkout:

```bash
python scripts/verify_vectors.py --ci
```

The verifier evaluates the Python implementation directly against all golden
values, validates the shared specs, and runs C, C++, Python, Rust, Node.js, and Go.
C/C++ build trees, the Rust target directory, the Node workspace, and the pytest
cache are isolated under a temporary build root. In `--ci` mode, a missing
required toolchain or any skipped language is a failure. A per-language summary
and nonzero process status make conversion or constant divergence visible to the
required `Cross-language Consistency` check.

For local diagnosis, omit `--ci` to allow unavailable toolchains to be reported as
explicit `SKIP` entries, or retain build output with:

```bash
python scripts/verify_vectors.py --build-root /tmp/adxl355-vector-debug
```


## FIFO contract verification

`spec/test_vectors.json` is authoritative for FIFO sample bytes and expected
signed XYZ values. `spec/generate_fifo_vectors_header.py` generates the C fixture
header; required consistency runs it with `--check` so JSON/header drift fails CI.
The C and Python suites consume the same vectors and cover:

- signed 20-bit zero, positive, negative, and boundary values;
- X/Y/Z marker ordering and virtual-bit validation;
- empty/invalid markers and FIFO overrun status;
- zero, truncated, exact, and overlong transport lengths;
- bounded caller capacity and partial-progress reporting after a later failure;
- C's no-dynamic-allocation core requirement.

These are deterministic protocol tests. They do not replace later physical FIFO
validation with controlled ODR, watermark, fill level, overflow, and ordering
observations.


## Node.js optional native adapter verification

The Node 22/24/26 matrix installs the lockfile with scripts disabled, then
explicitly runs only the reviewed `spi-device` and `i2c-bus` rebuild scripts and
loads both modules. Unit tests use injected fake backends, so protocol behavior
is deterministic and does not require hardware. They verify one-message SPI
framing, both I2C addresses, exact read/write counts, normalized backend errors,
configuration bounds, idempotent close, and use-after-close rejection.

On Node 24, package verification also installs the generated tarball with
`--omit=optional --ignore-scripts`, imports the root and both Linux subpaths, and
confirms that attempting to open a missing optional backend yields `BusError`
rather than an import-time failure. `npm audit --audit-level=moderate` covers the
full lockfile; no blanket suppression is used.
