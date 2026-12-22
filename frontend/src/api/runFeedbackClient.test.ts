import { describe, expect, it, vi } from "vitest";
import {
  fetchRunPlotData,
  fetchRunProgress,
  fetchRunResult,
  runEventsStreamUrl,
  RunFeedbackError,
} from "./runFeedbackClient";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("runFeedbackClient (M3-T23)", () => {
  it("reads progress from the localhost API", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "r1",
        status: "running",
        source: "events.jsonl",
        event_count: 3,
        cancelled: false,
        results_discarded: false,
        current_stage: "eigenvalue",
        progress_pct: 40,
        elapsed_s: 25,
        eta_s: 37.5,
        warnings: [],
        errors: [],
      }),
    ) as unknown as typeof fetch;
    const progress = await fetchRunProgress("r1", { transport: "http-localhost", fetchImpl });
    expect(progress.current_stage).toBe("eigenvalue");
    expect(progress.eta_s).toBe(37.5);
    expect(progress.source).toBe("events.jsonl");
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/runs/r1/progress");
  });

  it("returns result payloads with k-eff display data, accuracy tier and verified reason", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_id: "r1",
        status: "completed",
        verified: true,
        verified_reason: "Source converged and 6 sigma_k <= 0.0005",
        accuracy_tier: "verification",
        k_eff_display: {
          k_eff: 1.00241,
          sigma_k: 0.00008,
          six_sigma_k: 0.00048,
          display: "1.002 (1 sigma = 8.0 pcm, 6 sigma = 48.0 pcm)",
        },
        tally_summary_available: true,
        warnings: [],
      }),
    ) as unknown as typeof fetch;
    const result = await fetchRunResult("r1", { transport: "http-localhost", fetchImpl });
    expect(result.k_eff_display?.display).toBe("1.002 (1 sigma = 8.0 pcm, 6 sigma = 48.0 pcm)");
    expect(result.accuracy_tier).toBe("verification");
    expect(result.verified_reason).toContain("Source converged");
  });

  it("raises a cancelled error instead of returning stale results", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(410, {
        error: "run r2 was cancelled; partial results were discarded and are not returned",
        error_code: "run_cancelled",
        run_id: "r2",
        status: "cancelled",
        results_discarded: true,
      }),
    ) as unknown as typeof fetch;
    await expect(fetchRunResult("r2", { transport: "http-localhost", fetchImpl })).rejects.toSatisfy(
      (err: unknown) =>
        err instanceof RunFeedbackError && err.cancelled && err.httpStatus === 410 && err.status === "cancelled",
    );
  });

  it("requests a single plot series when a plot id is given", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, { run_id: "r1", status: "completed", export_formats: ["svg", "png"], plots: {} }),
    ) as unknown as typeof fetch;
    const plots = await fetchRunPlotData("r1", "flux_spectrum", { transport: "http-localhost", fetchImpl });
    expect(plots.export_formats).toEqual(["svg", "png"]);
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/runs/r1/plots/flux_spectrum");
  });

  it("builds the events stream WebSocket URL", () => {
    expect(runEventsStreamUrl("r 1")).toBe("ws://127.0.0.1:18420/api/v1/runs/r%201/events");
  });
});
