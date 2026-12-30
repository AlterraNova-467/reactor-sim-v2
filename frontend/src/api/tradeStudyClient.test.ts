import { describe, expect, it, vi } from "vitest";
import {
  computeTradeStudyPareto,
  getTradeStudyResult,
  listTradeStudyPresets,
  runTradeStudy,
  TradeStudyError,
  validateTradeStudy,
} from "./tradeStudyClient";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("tradeStudyClient (M5-T01)", () => {
  it("lists presets from the localhost API", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        preset_count: 7,
        enabled_count: 6,
        disabled_count: 1,
        presets: [
          {
            preset_id: "lifetime_vs_enrichment",
            enabled: false,
            status: "disabled",
            reason: "Later - v2.1 Depletion",
            dimensionality: "x_vs_y",
            axes: [],
            metrics: [],
          },
        ],
      }),
    ) as unknown as typeof fetch;
    const listed = await listTradeStudyPresets({ transport: "http-localhost", fetchImpl });
    expect(listed.disabled_count).toBe(1);
    expect(listed.presets[0].reason).toBe("Later - v2.1 Depletion");
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/trade-studies/presets");
  });

  it("posts Pareto points and objectives", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        frontier_indices: [1],
        frontier_count: 1,
        eligible_count: 2,
        excluded_points: [{ point_index: 2, reason: "status_failed" }],
        objectives: [
          { metric: "a", direction: "maximize" },
          { metric: "b", direction: "maximize" },
        ],
        points: [],
        tie_breaking: "identical_objective_vectors_remain_mutually_non_dominated",
        frontier_index_order: "ascending_original_point_index",
        failed_point_policy: "exclude_and_flag_never_promote",
      }),
    ) as unknown as typeof fetch;
    const result = await computeTradeStudyPareto(
      [{ point_index: 0 }, { point_index: 1 }],
      [
        { metric: "a", direction: "maximize" },
        { metric: "b", direction: "maximize" },
      ],
      { transport: "http-localhost", fetchImpl },
    );
    expect(result.frontier_indices).toEqual([1]);
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/trade-studies/pareto");
    expect(call[1].method).toBe("POST");
  });

  it("raises a disabled-preset error from validate", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(409, {
        error: "Preset lifetime_vs_enrichment is disabled: Later - v2.1 Depletion.",
        error_code: "preset_disabled",
        details: { reason: "Later - v2.1 Depletion" },
      }),
    ) as unknown as typeof fetch;
    await expect(
      validateTradeStudy(
        { preset_id: "lifetime_vs_enrichment" },
        { transport: "http-localhost", fetchImpl },
      ),
    ).rejects.toSatisfy(
      (err: unknown) => err instanceof TradeStudyError && err.disabledPreset && err.httpStatus === 409,
    );
  });

  it("starts a sweep and reads the result payload", async () => {
    const fetchImpl = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/trade-studies/run")) {
        return jsonResponse(202, {
          study_id: "study-a",
          status: "running",
          result_available: false,
        });
      }
      return jsonResponse(200, {
        schema_version: "1.0.0",
        study_id: "study-a",
        created_utc: "2026-12-30T00:00:00Z",
        status: "completed_with_failures",
        canceled: false,
        dimensionality: "x_vs_y",
        point_count: 2,
        completed_count: 1,
        failed_count: 1,
        cancelled_count: 0,
        live_evaluation: true,
        surrogate_used: false,
        interpolation_used: false,
        points: [
          {
            point_index: 0,
            inputs: { enrichment_wt_pct: 2.0 },
            status: "completed",
            metrics: { k_eff: { value: 1.01, unit: "1", sigma: 0.0002 } },
            accuracy_tier: "screening",
            verified_reason: "live solver evaluation",
            provenance: { computed_by: "physics.trade_studies.engine.run_trade_study" },
            is_pareto_optimal: true,
            not_usable_for_final_margins: false,
          },
          {
            point_index: 1,
            inputs: { enrichment_wt_pct: 3.0 },
            status: "failed",
            metrics: {},
            accuracy_tier: "screening",
            verified_reason: "solver failed",
            provenance: { computed_by: "physics.trade_studies.engine.run_trade_study" },
            is_pareto_optimal: false,
            error: "solver failed",
          },
        ],
      });
    }) as unknown as typeof fetch;
    const started = await runTradeStudy(
      { study_id: "study-a", request: { preset_id: "keff_vs_enrichment" } },
      { transport: "http-localhost", fetchImpl },
    );
    expect(started.status).toBe("running");
    const result = await getTradeStudyResult("study-a", { transport: "http-localhost", fetchImpl });
    expect(result.failed_count).toBe(1);
    expect(result.points[1].status).toBe("failed");
    expect(result.surrogate_used).toBe(false);
  });
});
