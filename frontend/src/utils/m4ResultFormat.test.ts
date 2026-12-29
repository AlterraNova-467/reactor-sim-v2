import { describe, expect, it } from "vitest";
import type { RunResultPayload } from "../api/runFeedbackClient";
import {
  formatDecayHeatCurves,
  formatSafetyMargins,
  formatTemperatureProfiles,
  mapTemperatureFields,
  surfaceM4Flags,
} from "./m4ResultFormat";

const payload: RunResultPayload = {
  run_id: "r-m4",
  status: "completed",
  verified: false,
  verified_reason: "TH solve records accuracy tier; verification remains a neutronics criterion",
  accuracy_tier: "screening",
  tally_summary_available: false,
  warnings: [],
  th_summary_available: true,
  temperature_fields: {
    fuel: [{ T_K: 900 }],
    clad: [{ T_K: 620 }],
    coolant: [{ T_K: 580 }],
    structure: [],
  },
  usable_for_final_margins: false,
  margin_usability_reasons: ["unvalidated loop solver"],
  unvalidated_loop_solver: true,
  validity_flags: [{ flag: "out_of_validity_range", variable: "Re" }],
  decay_heat_available: false,
  mwt_bounds_available: false,
  power_conversion_available: false,
};

describe("m4ResultFormat (M4-T19)", () => {
  it("surfaces accuracy tier, verified reason and validity flags intact", () => {
    const flags = surfaceM4Flags(payload);
    expect(flags.accuracy_tier).toBe("screening");
    expect(flags.verified).toBe(false);
    expect(flags.verified_reason).toContain("verification remains a neutronics criterion");
    expect(flags.usable_for_final_margins).toBe(false);
    expect(flags.unvalidated_loop_solver).toBe(true);
    expect(flags.margin_usability_reasons).toEqual(["unvalidated loop solver"]);
    expect(flags.validity_flags).toEqual([{ flag: "out_of_validity_range", variable: "Re" }]);
  });

  it("maps temperature fields from the result payload without inventing values", () => {
    const fields = mapTemperatureFields(payload);
    expect(fields.available).toBe(true);
    expect(fields.fuel).toEqual([{ T_K: 900 }]);
    expect(mapTemperatureFields({ ...payload, th_summary_available: false, temperature_fields: undefined }).available).toBe(
      false,
    );
  });

  it("formats temperature profiles from th_plot_data axial points", () => {
    const chart = formatTemperatureProfiles({
      available: true,
      source: "th_plot_data.json",
      axial_temperature_profiles: [
        { channel_id: "c1", profile: [{ z_mid_m: 0.1, T_fuel_K: 900 }, { z_mid_m: 0.3, T_fuel_K: 940 }] },
      ],
    });
    expect(chart.available).toBe(true);
    expect(chart.series[0].points).toEqual([
      { x: 0.1, y: 900 },
      { x: 0.3, y: 940 },
    ]);
  });

  it("keeps missing safety-margin and decay-heat plots unavailable", () => {
    expect(formatSafetyMargins({ available: false, reason: "no margins" }).available).toBe(false);
    expect(formatDecayHeatCurves({ available: false, reason: "no curve" }).available).toBe(false);
  });

  it("formats decay-heat curves copied from the job-folder artifact", () => {
    const chart = formatDecayHeatCurves({
      available: true,
      cooling_time_s: 1633,
      usable_for_final_margins: false,
      decay_heat_curves: { cooling_times_s: [0, 1633], decay_heat_W: [10, 1.5054] },
    });
    expect(chart.available).toBe(true);
    expect(chart.series[0].points[1]).toEqual({ x: 1633, y: 1.5054 });
  });
});
