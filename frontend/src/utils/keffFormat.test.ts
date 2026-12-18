import { describe, expect, it } from "vitest";
import {
  ONE_SIGMA_KEFF_THRESHOLD,
  SIX_SIGMA_KEFF_LIMIT,
  formatKeffDisplay,
  supportedKeffDecimalPlaces,
} from "./keffFormat";

describe("keffFormat (M3-T09)", () => {
  it("uses 3 decimal places when 1-sigma meets 6-sigma criterion", () => {
    expect(SIX_SIGMA_KEFF_LIMIT).toBeCloseTo(0.0005, 10);
    expect(ONE_SIGMA_KEFF_THRESHOLD).toBeCloseTo(8.3333333333e-5, 10);
    expect(supportedKeffDecimalPlaces(0.00008)).toBe(3);
    expect(formatKeffDisplay(1.00241, 0.00008)).toBe(
      "1.002 (1 sigma = 8.0 pcm, 6 sigma = 48.0 pcm)",
    );
  });

  it("never shows more digits than the uncertainty supports", () => {
    expect(supportedKeffDecimalPlaces(0.008)).toBe(2);
    expect(formatKeffDisplay(1.0149, 0.008)).toBe(
      "1.01 (1 sigma = 800.0 pcm, 6 sigma = 4800.0 pcm)",
    );

    expect(supportedKeffDecimalPlaces(0.06)).toBe(1);
    expect(formatKeffDisplay(1.14, 0.06)).toBe(
      "1.1 (1 sigma = 6000.0 pcm, 6 sigma = 36000.0 pcm)",
    );

    expect(supportedKeffDecimalPlaces(0.6)).toBe(0);
    expect(formatKeffDisplay(1.14, 0.6)).toBe(
      "1 (1 sigma = 60000.0 pcm, 6 sigma = 360000.0 pcm)",
    );
  });
});
