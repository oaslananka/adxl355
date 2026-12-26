export const MEASUREMENT_SETTLE_MS = 20;

export const I2C_BUS_ADDRESSES = [0x1d, 0x53];
export const I2C_BUS_HZ_VALUES = [100_000, 400_000, 1_000_000, 3_400_000];
export const SPI_SPEED_HZ_MIN = 100_000;
export const SPI_SPEED_HZ_MAX = 10_000_000;

function delayMs(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

export async function enterMeasurementAndSettle(
  device,
  measurementMode,
  sleep = delayMs,
) {
  await device.setPowerMode(measurementMode);
  await sleep(MEASUREMENT_SETTLE_MS);
}

export function parseIntegerFlag(
  name,
  fallback,
  { min = 0, max = Number.MAX_SAFE_INTEGER, allowed } = {},
) {
  const index = process.argv.indexOf(`--${name}`);
  const raw = index >= 0 ? process.argv[index + 1] : String(fallback);
  const value = Number(raw);
  if (!Number.isInteger(value) || value < min || value > max) {
    throw new Error(`--${name} must be an integer in the range ${min}..${max}`);
  }
  if (allowed !== undefined && !allowed.includes(value)) {
    const values = allowed.map((entry) => (entry <= 0xff ? `0x${entry.toString(16)}` : String(entry)));
    throw new Error(`--${name} must be one of ${values.join(", ")}`);
  }
  return value;
}

export function parseLinuxI2cOptions() {
  return {
    busNumber: parseIntegerFlag("bus", 1),
    address: parseIntegerFlag("address", 0x1d, { allowed: I2C_BUS_ADDRESSES }),
    busHz: parseIntegerFlag("bus-hz", 100_000, { allowed: I2C_BUS_HZ_VALUES }),
  };
}

export function parseLinuxSpiOptions() {
  return {
    busNumber: parseIntegerFlag("bus", 0),
    deviceNumber: parseIntegerFlag("device", 0),
    speedHz: parseIntegerFlag("speed-hz", 1_000_000, {
      min: SPI_SPEED_HZ_MIN,
      max: SPI_SPEED_HZ_MAX,
    }),
  };
}

export async function collectBoundedSamples(device, samples, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  const collected = [];
  while (collected.length < samples && Date.now() < deadline) {
    const status = await device.readStatus();
    if ((status & 0x01) !== 0) collected.push(await device.readRaw());
    else await new Promise((resolve) => setTimeout(resolve, 2));
  }
  if (collected.length !== samples) {
    throw new Error(`sample timeout: expected ${samples}, got ${collected.length}`);
  }
  return collected;
}

export function summarize(transport, temperatureC, samples) {
  const unique = new Set(samples.map(({ x, y, z }) => `${x},${y},${z}`)).size;
  return {
    transport,
    temperatureC: Number(temperatureC.toFixed(4)),
    sampleCount: samples.length,
    uniqueSamples: unique,
    first: samples[0],
    last: samples.at(-1),
  };
}
