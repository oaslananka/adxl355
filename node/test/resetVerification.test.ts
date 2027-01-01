import { describe, expect, it } from "vitest";
import { ADXL355 } from "../src/device.js";
import { ResetVerificationError } from "../src/errors.js";

/** Corrupts the shadow registers after the first `glitches` resets. */
function glitching(glitches: number) {
  const bus = {
    resets: 0,
    async readRegister(reg: number, length: number) {
      const data = new Uint8Array(length);
      const ids: Record<number, number> = { 0: 0xad, 1: 0x1d, 2: 0xed, 0x2c: 1, 0x2d: 1 };
      data[0] = ids[reg] ?? 0;
      if (reg === 0x50 && bus.resets > 0 && bus.resets <= glitches) data[0] = 0xee;
      return data;
    },
    async writeRegister(reg: number) {
      if (reg === 0x2f) bus.resets++;
    },
  };
  return bus;
}

describe("software reset verification", () => {
  it.each([
    [0, 1, true],
    [2, 3, true],
    [9, 5, false],
  ])("handles %i corrupted resets", async (glitches, resets, ok) => {
    const bus = glitching(glitches);
    const dev = new ADXL355(bus);
    await dev.probe();
    if (ok) await dev.reset();
    else await expect(dev.reset()).rejects.toBeInstanceOf(ResetVerificationError);
    expect(bus.resets).toBe(resets);
  });
});
