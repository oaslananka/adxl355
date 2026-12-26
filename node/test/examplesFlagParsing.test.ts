import { afterEach, describe, expect, it } from "vitest";

import {
  I2C_BUS_ADDRESSES,
  I2C_BUS_HZ_VALUES,
  parseLinuxI2cOptions,
  parseLinuxSpiOptions,
} from "../examples/common.mjs";
import { I2C_ALTERNATE_ADDR, I2C_DEFAULT_ADDR } from "../src/registers.js";

describe("example option parsing", () => {
  const originalArgv = process.argv;

  afterEach(() => {
    process.argv = originalArgv;
  });

  it("exposes the documented I2C addresses", () => {
    expect(I2C_BUS_ADDRESSES).toEqual([I2C_DEFAULT_ADDR, I2C_ALTERNATE_ADDR]);
  });

  it("exposes the supported I2C bus rates", () => {
    expect(I2C_BUS_HZ_VALUES).toEqual([100_000, 400_000, 1_000_000, 3_400_000]);
  });

  it("parses the default I2C options", () => {
    process.argv = ["node", "example"];
    expect(parseLinuxI2cOptions()).toEqual({
      busNumber: 1,
      address: I2C_DEFAULT_ADDR,
      busHz: 100_000,
    });
  });

  it("accepts the documented I2C addresses and bus rates", () => {
    process.argv = ["node", "example", "--address", "0x53", "--bus-hz", "400000"];
    expect(parseLinuxI2cOptions()).toEqual({
      busNumber: 1,
      address: 0x53,
      busHz: 400_000,
    });
  });

  it("rejects an undocumented I2C address", () => {
    process.argv = ["node", "example", "--address", "30"];
    expect(() => parseLinuxI2cOptions()).toThrow(/one of/);
  });

  it("rejects an unsupported I2C bus rate", () => {
    process.argv = ["node", "example", "--bus-hz", "123456"];
    expect(() => parseLinuxI2cOptions()).toThrow(/one of/);
  });

  it("parses the default SPI options", () => {
    process.argv = ["node", "example"];
    expect(parseLinuxSpiOptions()).toEqual({
      busNumber: 0,
      deviceNumber: 0,
      speedHz: 1_000_000,
    });
  });

  it("rejects a SPI speed below the adapter minimum", () => {
    process.argv = ["node", "example", "--speed-hz", "50000"];
    expect(() => parseLinuxSpiOptions()).toThrow(/must be an integer in the range/);
  });

  it("rejects a SPI speed above the adapter maximum", () => {
    process.argv = ["node", "example", "--speed-hz", "20000000"];
    expect(() => parseLinuxSpiOptions()).toThrow(/must be an integer in the range/);
  });
});
