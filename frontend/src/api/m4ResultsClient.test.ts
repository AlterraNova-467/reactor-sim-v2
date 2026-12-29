import { describe, expect, it, vi } from "vitest";
import { fetchDecayHeatCurvePlot, fetchM4RunResult, fetchTemperatureProfilePlot } from "./m4ResultsClient";
import { RunFeedbackError } from "./runFeedbackClient";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("m4ResultsClient (M4-T19)", () => {
  it("maps TH, decay heat, MWt bounds and net MWe from the result payload", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "r-m4",
        status: "completed",
        verified: false,
        verified_reason: "TH solve records accuracy tier; verification remains a neutronics criterion",
        accuracy_tier: "screening",
        tally_summary_available: false,
        warnings: [],
        th_summary_available: true,
        th_summary: { accuracy_tier: "screening" },
        temperature_fields: { fuel: [{ T_K: 900 }], clad: [], coolant: [], structure: [] },
        usable_for_final_margins: false,
        margin_usability_reasons: ["unvalidated loop solver"],
        unvalidated_loop_solver: true,
        validity_flags: [{ flag: "out_of_validity_range" }],
        decay_heat_available: true,
        decay_heat: { cooling_time_s: 1633 },
        cooling_time_s: 1633,
        mwt_bounds_available: true,
        mwt_bounds: { max_operating: { mwt: 0.365 } },
        max_operating_mwt: 0.365,
        max_safe_mwt: 0.38,
        power_conversion_available: true,
        power_conversion: { net_MWe: 110.5 },
        net_MWe: 110.5,
        gross_MWe: 120,
      }),
    ) as unknown as typeof fetch;
    const view = await fetchM4RunResult("r-m4", { transport: "http-localhost", fetchImpl });
    expect(view.accuracy_tier).toBe("screening");
    expect(view.verified_reason).toContain("TH solve");
    expect(view.unvalidated_loop_solver).toBe(true);
    expect(view.usable_for_final_margins).toBe(false);
    expect(view.cooling_time_s).toBe(1633);
    expect(view.max_operating_mwt).toBe(0.365);
    expect(view.net_MWe).toBe(110.5);
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/runs/r-m4/result");
  });

  it("requests the temperature profile plot series", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "r-m4",
        status: "completed",
        export_formats: ["svg", "png"],
        plots: {
          temperature_profiles: {
            available: true,
            source: "th_plot_data.json",
            axial_temperature_profiles: [{ channel_id: "c1", profile: [{ z_mid_m: 0.1, T_fuel_K: 900 }] }],
          },
        },
      }),
    ) as unknown as typeof fetch;
    const series = await fetchTemperatureProfilePlot("r-m4", { transport: "http-localhost", fetchImpl });
    expect(series?.available).toBe(true);
    expect(series?.source).toBe("th_plot_data.json");
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/runs/r-m4/plots/temperature_profiles");
  });

  it("does not return decay-heat curves for a cancelled run", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(410, {
        error: "run r-cancel was cancelled; partial plot data were discarded and are not returned",
        error_code: "run_cancelled",
        run_id: "r-cancel",
        status: "cancelled",
        results_discarded: true,
      }),
    ) as unknown as typeof fetch;
    await expect(
      fetchDecayHeatCurvePlot("r-cancel", { transport: "http-localhost", fetchImpl }),
    ).rejects.toSatisfy(
      (err: unknown) => err instanceof RunFeedbackError && err.cancelled && err.httpStatus === 410,
    );
  });
});
