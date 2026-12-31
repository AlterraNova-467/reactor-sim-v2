/** @vitest-environment jsdom */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { resetArchetypeSession } from "../archetype/archetypeSession";
import {
  resetAssemblySession,
  setLatticeColsText,
  setLatticeRowsText,
  setPitchMmText,
} from "../assembly/assemblySession";
import {
  createSubpart,
  resetSubpartsSession,
  updateGeometryField,
} from "../subparts/subpartsSession";
import { resetRunSetupSession } from "./runSetupSession";

const PLANT_NAMES =
  /SMR-160|GT-MHR|HTR-PM|BWRX|AP1000|NuScale|\bPWR\b|\bBWR\b|Reuse Saved/i;

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

const PASS_REPORT = {
  run_blocked: false,
  error_count: 0,
  warning_count: 0,
  executed_rule_ids: ["blank_cells"],
  findings: [],
};

const BLOCK_REPORT = {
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
      path: "map[1][0]",
      location: "map[1][0]",
      rule_id: "blank_cells",
      quick_fix: {
        suggested_fix: "Fill blank cells",
        label: "Fill blank cells",
      },
      suggested_fix: "Fill blank cells",
      source_basis: "Section 2.3 blank-cell rule",
    },
  ],
};

const DISK_OK = {
  path: "jobs",
  free_bytes: 8 * 1024 * 1024 * 1024,
  total_bytes: 16 * 1024 * 1024 * 1024,
  required_bytes: 1024,
  warning_bytes: 2048,
  preset: "standard",
  estimate: true,
  estimate_basis: "measured",
  blocked: false,
  low_space_warning: false,
  cleanup_suggestions: [],
  hdf5_file_count: 0,
  hdf5_bytes: 0,
};

function stubGateFetch(report: unknown): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/prerun/validate")) {
        return jsonResponse(200, report);
      }
      if (url.includes("/api/v1/disk-space")) {
        return jsonResponse(200, DISK_OK);
      }
      throw new Error("unexpected request " + url);
    })
  );
}

function seedLattice(): void {
  const part = createSubpart("fuel_pin", "User pin");
  updateGeometryField(part.id, "pellet_diameter_mm", "8");
  updateGeometryField(part.id, "clad_inner_diameter_mm", "9");
  updateGeometryField(part.id, "clad_outer_diameter_mm", "10");
  updateGeometryField(part.id, "height_mm", "80");
  setLatticeRowsText("2");
  setLatticeColsText("2");
  setPitchMmText("20");
}

afterEach(() => {
  cleanup();
  resetSubpartsSession();
  resetAssemblySession();
  resetArchetypeSession();
  resetRunSetupSession();
  window.location.hash = "";
  vi.unstubAllGlobals();
});

describe("Step 11 Simulate Run Setup", () => {
  it("labels Run Quality and never shows Preset", async () => {
    stubGateFetch(PASS_REPORT);
    seedLattice();
    render(<App autoProbe={false} initialPath="/simulate/setup" forcedWidth={1536} />);
    expect(screen.getByTestId("simulate-setup-page")).toBeTruthy();
    expect(screen.getByTestId("run-quality-heading").textContent).toBe("RUN QUALITY");
    expect(screen.getByTestId("run-quality-select").textContent).toContain("Standard");
    expect(screen.getByTestId("simulate-setup-page").textContent ?? "").not.toMatch(
      /Preset/i
    );
    expect(screen.getByTestId("simulate-design-name").textContent).toBe("New design");
    expect(screen.getByTestId("control-all-out").textContent).toContain(
      "All control elements out"
    );
    expect(screen.getByTestId("control-nominal").textContent).toContain("Nominal insertion");
    expect(screen.getByTestId("control-nominal").textContent).toContain("Follows device");
    expect(screen.getByText("Insertion / rotation")).toBeTruthy();
  });

  it("blocks Run when a mocked hard-block finding sets run_blocked", async () => {
    stubGateFetch(BLOCK_REPORT);
    seedLattice();
    render(<App autoProbe={false} initialPath="/simulate/setup" forcedWidth={1536} />);
    await waitFor(() => {
      expect(screen.getByTestId("gate-block-0")).toBeTruthy();
    });
    expect(screen.getByTestId("gate-summary").textContent).toBe("Hard-block checks failed");
    const run = screen.getByTestId("run-button");
    expect(run.getAttribute("aria-disabled")).toBe("true");
    expect(run.getAttribute("data-gated")).toBe("true");
    expect(run.getAttribute("title")).toBe(
      "Full-core OpenMC run is not wired in this build (backend ticket pending)."
    );
  });

  it("routes Quick-Fix for a blank cell to Assembly with Locate", async () => {
    stubGateFetch(BLOCK_REPORT);
    seedLattice();
    render(<App autoProbe={false} initialPath="/simulate/setup" forcedWidth={1536} />);
    await waitFor(() => {
      expect(screen.getByTestId("quick-fix-0")).toBeTruthy();
    });
    await userEvent.click(screen.getByTestId("quick-fix-0"));
    await waitFor(() => {
      expect(screen.getByTestId("assembly-page")).toBeTruthy();
    });
    expect(screen.getByTestId("core-map-cell-1-0").getAttribute("data-highlighted")).toBe(
      "true"
    );
  });

  it("shows Checks unavailable (backend offline) and disables Run", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("connection refused");
      })
    );
    seedLattice();
    render(<App autoProbe={false} initialPath="/simulate/setup" forcedWidth={1536} />);
    await waitFor(() => {
      expect(screen.getByTestId("checks-offline").textContent).toBe(
        "Checks unavailable (backend offline)"
      );
    });
    const run = screen.getByTestId("run-button");
    expect(run.getAttribute("aria-disabled")).toBe("true");
    expect(screen.queryByTestId("gate-table")).toBeNull();
    expect(screen.queryByText("No overlaps detected")).toBeNull();
  });

  it("gates unwired controls with a tooltip and keeps empty telemetry as --", async () => {
    stubGateFetch(PASS_REPORT);
    seedLattice();
    render(<App autoProbe={false} initialPath="/simulate/setup" forcedWidth={1536} />);
    await waitFor(() => {
      expect(screen.getByTestId("gate-table")).toBeTruthy();
    });
    const pause = screen.getByTestId("pause-button");
    expect(pause.getAttribute("aria-disabled")).toBe("true");
    expect(pause.getAttribute("title")).toBeTruthy();
    const run = screen.getByTestId("run-button");
    expect(run.getAttribute("aria-disabled")).toBe("true");
    expect(run.getAttribute("title")).toBe(
      "Full-core OpenMC run is not wired in this build (backend ticket pending)."
    );
    const runPadlock = run.querySelector("[data-testid='gated-padlock']");
    expect(runPadlock).not.toBeNull();
    expect(run.firstElementChild).toBe(runPadlock);
    const apply = screen.getByTestId("apply-rerun");
    expect(apply.getAttribute("aria-disabled")).toBe("true");
    expect(apply.getAttribute("title")).toMatch(/unavailable/i);
    const padlock = apply.querySelector("[data-testid='gated-padlock']");
    expect(padlock).not.toBeNull();
    expect(apply.firstElementChild).toBe(padlock);
    expect(screen.getByTestId("particles-readout").textContent).toBe("--");
    expect(screen.getByTestId("telemetry-keff").textContent).toBe("--");
    expect(screen.getByTestId("headline-mwt").textContent).toBe("--");
    expect(screen.getByTestId("headline-mwe").textContent).toBe("--");
  });

  it("renders no plant names and keeps workspace nav only in the T05 toolbar", async () => {
    stubGateFetch(PASS_REPORT);
    seedLattice();
    render(<App autoProbe={false} initialPath="/simulate/setup" forcedWidth={1536} />);
    const page = screen.getByTestId("simulate-setup-page");
    expect(page.textContent ?? "").not.toMatch(PLANT_NAMES);
    expect(screen.getByTestId("app-shell").textContent ?? "").not.toMatch(PLANT_NAMES);
    expect(screen.getAllByRole("button", { name: "Sub-parts" })).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: "Assembly" })).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: "Simulate" })).toHaveLength(1);
    expect(screen.getByTestId("workspace-ribbon")).toBeTruthy();
    expect(screen.getByTestId("simulate-subtab-simulate-setup")).toBeTruthy();
  });

  it("keeps Run gated and never calls the runs client", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/v1/prerun/validate")) {
        return jsonResponse(200, PASS_REPORT);
      }
      if (url.includes("/api/v1/disk-space")) {
        return jsonResponse(200, DISK_OK);
      }
      throw new Error("unexpected request " + url);
    });
    vi.stubGlobal("fetch", fetchMock);
    seedLattice();
    render(<App autoProbe={false} initialPath="/simulate/setup" forcedWidth={1536} />);
    await waitFor(() => {
      expect(screen.getByTestId("gate-table")).toBeTruthy();
    });
    const run = screen.getByTestId("run-button");
    expect(run.getAttribute("aria-disabled")).toBe("true");
    expect(run.getAttribute("data-gated")).toBe("true");
    await userEvent.click(run);
    const runCalls = fetchMock.mock.calls.filter(([input]) =>
      String(input).includes("/api/v1/runs")
    );
    expect(runCalls).toHaveLength(0);
  });

  it("starts Check Environment with mode probe and shows only stage and status", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/prerun/validate")) {
        return jsonResponse(200, PASS_REPORT);
      }
      if (url.includes("/api/v1/disk-space")) {
        return jsonResponse(200, DISK_OK);
      }
      if (url.endsWith("/api/v1/runs") && init?.method === "POST") {
        return jsonResponse(201, {
          run_id: "probe-1",
          mode: "probe",
          status: "running",
        });
      }
      if (url.includes("/api/v1/runs/probe-1/progress")) {
        return jsonResponse(200, {
          run_id: "probe-1",
          status: "completed",
          source: "events.jsonl",
          event_count: 1,
          cancelled: false,
          results_discarded: false,
          current_stage: "probe",
          current_k_eff: { value: 1.0042, std_dev: 0.0004, kind: "generation" },
          warnings: [],
          errors: [],
        });
      }
      throw new Error("unexpected request " + url);
    });
    vi.stubGlobal("fetch", fetchMock);
    seedLattice();
    render(<App autoProbe={false} initialPath="/simulate/setup" forcedWidth={1536} />);
    await waitFor(() => {
      expect(screen.getByTestId("gate-table")).toBeTruthy();
    });
    await userEvent.click(screen.getByTestId("check-environment"));
    await waitFor(() => {
      expect(screen.getByTestId("probe-readout").textContent).toBe(
        "Probe completed · probe"
      );
    });
    const startCall = fetchMock.mock.calls.find(
      ([input, init]) =>
        String(input).endsWith("/api/v1/runs") && init?.method === "POST"
    );
    expect(startCall).toBeTruthy();
    expect(JSON.parse(String(startCall?.[1]?.body))).toEqual({ mode: "probe" });
    expect(screen.getByTestId("telemetry-keff").textContent).toBe("--");
    expect(screen.getByTestId("headline-keff").textContent).toBe("--");
    expect(screen.getByTestId("headline-mwt").textContent).toBe("--");
    expect(screen.getByTestId("headline-mwe").textContent).toBe("--");
    expect(screen.getByTestId("pause-button").getAttribute("aria-disabled")).toBe("true");
  });
});
