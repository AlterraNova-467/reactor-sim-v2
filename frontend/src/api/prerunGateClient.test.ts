import { describe, expect, it, vi } from "vitest";
import { PreRunGateError, validatePreRunGate } from "./prerunGateClient";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("prerunGateClient (M5-T43)", () => {
  it("posts the design JSON and returns gate findings with run_blocked", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        run_blocked: true,
        error_count: 1,
        warning_count: 0,
        executed_rule_ids: ["blank_cells"],
        findings: [
          {
            severity: "hard_block",
            gate_severity: "error",
            code: "UNDEFINED_BLANK_CELLS",
            message: "blank cells remain void",
            path: "r0c1",
            location: "r0c1",
            rule_id: "blank_cells",
            quick_fix: {
              suggested_fill: undefined,
              suggested_fix: "Fill blank cells or leave them explicitly void after defining the fill",
              label: "Fill blank cells or leave them explicitly void after defining the fill",
            },
            suggested_fix: "Fill blank cells or leave them explicitly void after defining the fill",
            source_basis: "Section 2.3 blank-cell rule",
          },
        ],
      }),
    ) as unknown as typeof fetch;
    const design = { archetype: "square_pin_lattice", archetype_config: { map: [[""]] } };
    const report = await validatePreRunGate(design, {
      transport: "http-localhost",
      fetchImpl,
    });
    expect(report.run_blocked).toBe(true);
    expect(report.findings[0].severity).toBe("hard_block");
    expect(report.findings[0].quick_fix?.suggested_fix).toContain("blank cells");
    const call = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(call[0]).toBe("http://127.0.0.1:18420/api/v1/prerun/validate");
    expect(call[1].method).toBe("POST");
    expect(JSON.parse(call[1].body as string)).toEqual(design);
  });

  it("raises gate_runtime_unavailable when the existing gate cannot start", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(503, {
        error: "pre-run gate import failed: No module named 'openmc'",
        error_code: "gate_runtime_unavailable",
      }),
    ) as unknown as typeof fetch;
    await expect(
      validatePreRunGate(
        { archetype: "square_pin_lattice" },
        { transport: "http-localhost", fetchImpl },
      ),
    ).rejects.toMatchObject({
      name: "PreRunGateError",
      code: "gate_runtime_unavailable",
      httpStatus: 503,
    } satisfies Partial<PreRunGateError>);
  });
});
