/** @vitest-environment jsdom */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { resetArchetypeSession } from "../archetype/archetypeSession";
import {
  createSubpart,
  resetSubpartsSession,
  updateGeometryField,
} from "../subparts/subpartsSession";
import { resetAssemblySession } from "./assemblySession";
import { dimensionsFromSubpart, svgRadiusPx } from "../../viewer/geometryFromSubparts";
import { buildAssemblyScene } from "../../viewer/buildAssemblyScene";

const PLANT_NAMES =
  /SMR-160|GT-MHR|HTR-PM|BWRX|AP1000|NuScale|\bPWR\b|\bBWR\b|Reuse Saved/i;

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  resetSubpartsSession();
  resetAssemblySession();
  resetArchetypeSession();
  window.location.hash = "";
  vi.unstubAllGlobals();
});

function seedFuelPin(od: string, height: string): string {
  const part = createSubpart("fuel_pin", "User pin");
  updateGeometryField(part.id, "pellet_diameter_mm", "8");
  updateGeometryField(part.id, "clad_inner_diameter_mm", "9");
  updateGeometryField(part.id, "clad_outer_diameter_mm", od);
  updateGeometryField(part.id, "height_mm", height);
  return part.id;
}

async function defineLattice(): Promise<void> {
  await userEvent.type(screen.getByTestId("lattice-rows"), "2");
  await userEvent.type(screen.getByTestId("lattice-cols"), "2");
  await userEvent.type(screen.getByTestId("lattice-pitch"), "20");
}

describe("Step 9 Assembly and 3D viewport", () => {
  it("changes SVG and mesh dimensions when sub-part geometry values change", () => {
    const part = createSubpart("fuel_pin", "User pin");
    updateGeometryField(part.id, "clad_outer_diameter_mm", "10");
    updateGeometryField(part.id, "height_mm", "100");
    const first = dimensionsFromSubpart({
      ...part,
      geometry: {
        ...part.geometry,
        clad_outer_diameter_mm: "10",
        height_mm: "100",
      },
    });
    const second = dimensionsFromSubpart({
      ...part,
      geometry: {
        ...part.geometry,
        clad_outer_diameter_mm: "14",
        height_mm: "100",
      },
    });
    expect(first?.radialMm).toBe(5);
    expect(second?.radialMm).toBe(7);
    expect(svgRadiusPx(5, 20, 40)).toBe(10);
    expect(svgRadiusPx(7, 20, 40)).toBe(14);

    const sceneA = buildAssemblyScene({
      parts: [
        {
          ...part,
          geometry: {
            pellet_diameter_mm: "8",
            clad_inner_diameter_mm: "9",
            clad_outer_diameter_mm: "10",
            height_mm: "100",
          },
        },
      ],
      map: [[part.id]],
      pitchMm: 20,
      tab: "cutaway",
    });
    const sceneB = buildAssemblyScene({
      parts: [
        {
          ...part,
          geometry: {
            pellet_diameter_mm: "8",
            clad_inner_diameter_mm: "9",
            clad_outer_diameter_mm: "14",
            height_mm: "100",
          },
        },
      ],
      map: [[part.id]],
      pitchMm: 20,
      tab: "cutaway",
    });
    const meshA = sceneA.root.children[0] as unknown as { userData: { radialMm: number } };
    const meshB = sceneB.root.children[0] as unknown as { userData: { radialMm: number } };
    expect(meshA.userData.radialMm).toBe(5);
    expect(meshB.userData.radialMm).toBe(7);
  });

  it("places a user sub-part into a square core-map cell", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("offline");
      })
    );
    const id = seedFuelPin("10", "80");
    render(<App autoProbe={false} initialPath="/assembly" forcedWidth={1536} />);
    expect(screen.getByTestId("assembly-page")).toBeTruthy();
    await userEvent.click(screen.getByTestId("toolbox-" + id));
    await defineLattice();
    await userEvent.click(screen.getByTestId("core-map-cell-0-1"));
    expect(screen.getByTestId("core-map-cell-0-1").getAttribute("data-part-id")).toBe(id);
    expect(screen.getByTestId("core-map-cell-0-1").getAttribute("data-blank")).toBe("false");
    expect(screen.getByTestId("core-map-cell-0-0").getAttribute("data-blank")).toBe("true");
  });

  it("shows a blank-cell finding and Locate highlights the cell", async () => {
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
      })
    );
    vi.stubGlobal("fetch", fetchImpl);
    const id = seedFuelPin("10", "80");
    render(<App autoProbe={false} initialPath="/assembly" forcedWidth={1536} />);
    await userEvent.click(screen.getByTestId("toolbox-" + id));
    await defineLattice();
    await waitFor(() => {
      expect(screen.getByTestId("locate-0")).toBeTruthy();
    });
    await userEvent.click(screen.getByTestId("locate-0"));
    expect(screen.getByTestId("core-map-cell-1-0").getAttribute("data-highlighted")).toBe(
      "true"
    );
    expect(screen.getByTestId("locate-0")).toBeTruthy();
    expect(screen.getByTestId("geometry-findings")).toBeTruthy();
  });

  it("shows Checks unavailable (backend offline) and never fakes findings", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("connection refused");
      })
    );
    seedFuelPin("10", "80");
    render(<App autoProbe={false} initialPath="/assembly" forcedWidth={1536} />);
    await defineLattice();
    await waitFor(() => {
      expect(screen.getByTestId("checks-offline").textContent).toBe(
        "Checks unavailable (backend offline)"
      );
    });
    expect(screen.queryByTestId("geometry-findings")).toBeNull();
    expect(screen.queryByText("No geometry overlaps")).toBeNull();
  });

  it("switches Cutaway and Exploded tabs", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("offline");
      })
    );
    seedFuelPin("10", "80");
    render(<App autoProbe={false} initialPath="/assembly" forcedWidth={1536} />);
    await defineLattice();
    expect(screen.getByTestId("viewer-tab-cutaway").getAttribute("data-latched")).toBe("true");
    await userEvent.click(screen.getByTestId("viewer-tab-exploded"));
    expect(screen.getByTestId("viewer-tab-exploded").getAttribute("data-latched")).toBe("true");
    expect(screen.getByTestId("assembly-viewer").getAttribute("data-view-tab")).toBe("exploded");
    expect(screen.getByTestId("viewer-footer").textContent).toContain("Exploded");
    await userEvent.click(screen.getByTestId("viewer-tab-cutaway"));
    expect(screen.getByTestId("assembly-viewer").getAttribute("data-view-tab")).toBe("cutaway");
  });

  it("renders no plant names and keeps workspace nav only in the T05 toolbar", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("offline");
      })
    );
    seedFuelPin("10", "80");
    render(<App autoProbe={false} initialPath="/assembly" forcedWidth={1536} />);
    const page = screen.getByTestId("assembly-page");
    expect(page.textContent ?? "").not.toMatch(PLANT_NAMES);
    expect(screen.getByTestId("app-shell").textContent ?? "").not.toMatch(PLANT_NAMES);
    expect(screen.getAllByRole("button", { name: "Sub-parts" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Assembly" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Simulate" })).toHaveLength(1);
    expect(screen.queryByTestId("workspace-ribbon")).toBeNull();
    expect(screen.getByTestId("assembly-design-name").textContent).toBe("New design");
    const sector = screen.getByTestId("sector-symmetry-slot");
    expect(sector.getAttribute("aria-disabled")).toBe("true");
    expect(sector.querySelector(".rs-button-label")?.textContent).toBe(
      "Sector Symmetry (1/N) Post-v2.0"
    );
    expect(sector.textContent).toContain("Sector Symmetry (1/N) Post-v2.0");
    const padlock = sector.querySelector("[data-testid='gated-padlock']");
    expect(padlock).not.toBeNull();
    expect(sector.firstElementChild).toBe(padlock);
  });
});
