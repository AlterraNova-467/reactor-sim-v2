/** @vitest-environment jsdom */
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { resetSubpartsSession } from "./subpartsSession";

const PLANT_NAMES =
  /SMR-160|GT-MHR|HTR-PM|BWRX|AP1000|NuScale|\bPWR\b|\bBWR\b|Reuse Saved/i;

const catalogMaterial = {
  id: "fuel.uo2",
  material_id: "fuel.uo2",
  name: "Uranium Dioxide (UO2)",
  category: "fuel",
  density: {
    value: 10.96,
    unit: "g/cm^3",
    source_citation: "PNNL-15870 Rev. 2",
  },
  nominal_density_g_cm3: { value: 10.96, unit: "g/cm^3" },
  composition: {
    basis: "wt%",
    entries: [
      { constituent: "U-235", fraction: 0.711 },
      { constituent: "U-238", fraction: 99.289 },
    ],
  },
  isotopics_or_composition: {
    basis: "wt%",
    entries: [
      { constituent: "U-235", fraction: 0.711 },
      { constituent: "U-238", fraction: 99.289 },
    ],
  },
  source_citation: "PNNL-15870 Rev. 2",
  source_page_or_table: "Material #372 (Uranium Dioxide)",
  date_added: "2026-12-18",
  verified_by: "Nuclear engineer",
  record: { material_id: "fuel.uo2" },
  read_only: true,
};

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  resetSubpartsSession();
  window.location.hash = "";
  vi.unstubAllGlobals();
});

async function createFuelPellet(): Promise<void> {
  await userEvent.click(screen.getByTestId("new-subpart"));
  await userEvent.click(screen.getByTestId("new-subpart-create"));
}

describe("Step 8 Sub-parts editor", () => {
  it("shows U-235 enrichment only and no U-238 row", async () => {
    render(<App autoProbe={false} initialPath="/subparts" />);
    await createFuelPellet();
    const isotopics = screen.getByTestId("fuel-isotopics");
    expect(within(isotopics).getByText("U-235")).toBeTruthy();
    expect(isotopics.textContent ?? "").not.toMatch(/U-238/);
    expect(screen.queryByText("U-238")).toBeNull();
  });

  it("places control drum Rotation Range only under CONTROL RANGE", async () => {
    render(<App autoProbe={false} initialPath="/subparts" />);
    await userEvent.click(screen.getByTestId("new-subpart"));
    await userEvent.selectOptions(screen.getByTestId("new-subpart-kind"), "control_drum");
    await userEvent.click(screen.getByTestId("new-subpart-create"));

    const geometry = screen.getByTestId("geometry-section");
    const control = screen.getByTestId("control-range-section");
    expect(geometry.textContent ?? "").not.toMatch(/Rotation Range/);
    expect(within(control).getByText("Rotation Range")).toBeTruthy();
    expect(screen.getByTestId("drum-rotation-range-row")).toBeTruthy();
  });

  it("opens the materials catalog from the mocked catalog API", async () => {
    const fetchImpl = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/materials")) {
        return jsonResponse(200, {
          read_only: true,
          material_count: 1,
          materials: [catalogMaterial],
        });
      }
      if (url.endsWith("/api/v1/materials/fuel.uo2")) {
        return jsonResponse(200, catalogMaterial);
      }
      return jsonResponse(404, { error: "not found", error_code: "material_not_found" });
    });
    vi.stubGlobal("fetch", fetchImpl);

    render(<App autoProbe={false} initialPath="/subparts" />);
    await createFuelPellet();
    await userEvent.click(screen.getByTestId("open-materials-catalog"));

    const dialog = await screen.findByTestId("materials-catalog-dialog");
    expect(dialog).toBeTruthy();
    await waitFor(() => {
      expect(screen.getByTestId("catalog-row-fuel.uo2")).toBeTruthy();
    });
    expect(screen.getByTestId("catalog-provenance").textContent).toContain(
      "PNNL-15870 Rev. 2"
    );
    expect(screen.getByTestId("catalog-composition").textContent).toContain("U-235");
    expect(screen.getByTestId("catalog-composition").textContent).not.toContain("U-238");
    expect(fetchImpl).toHaveBeenCalled();
    const urls = fetchImpl.mock.calls.map((call) => String(call[0]));
    expect(urls.some((url) => url.includes("/api/v1/materials"))).toBe(true);
  });

  it("keeps local optimizer buttons disabled and unavailable in v2.0", async () => {
    render(<App autoProbe={false} initialPath="/subparts" />);
    await createFuelPellet();
    const dish = screen.getByTestId("optimize-dish-volume");
    const enrichment = screen.getByTestId("optimize-enrichment");
    expect(dish.getAttribute("aria-disabled")).toBe("true");
    expect(enrichment.getAttribute("aria-disabled")).toBe("true");
    expect(dish.getAttribute("title")).toBe("Not available in v2.0");
    expect(enrichment.getAttribute("title")).toBe("Not available in v2.0");
    expect(screen.getByRole("button", { name: "Optimize Dish Volume" })).toBe(dish);
    expect(screen.getByRole("button", { name: "Optimize Enrichment" })).toBe(enrichment);
    expect(screen.getByRole("button", { name: "Continue to Assembly" }).textContent).toContain(
      "Continue to Assembly"
    );
    expect(dish.textContent).toContain("Optimize Dish Volume");
    expect(enrichment.textContent).toContain("Optimize Enrichment");
  });

  it("renders no plant names, presets, or Reuse Saved text", async () => {
    render(<App autoProbe={false} initialPath="/subparts" />);
    await createFuelPellet();
    const page = screen.getByTestId("subparts-page");
    expect(page.textContent ?? "").not.toMatch(PLANT_NAMES);
    expect(screen.getByTestId("app-shell").textContent ?? "").not.toMatch(PLANT_NAMES);
    expect(screen.getAllByRole("button", { name: "Sub-parts" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Assembly" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Simulate" })).toHaveLength(1);
    expect(screen.queryByTestId("workspace-ribbon")).toBeNull();
    expect(screen.getByTestId("duplicate-subpart")).toBeTruthy();
    expect(screen.getByTestId("delete-subpart")).toBeTruthy();
    expect(screen.getByTestId("toolbar-materials-catalog")).toBeTruthy();
  });

  it("shows Simulate sub-tabs including 3D Results", async () => {
    render(<App autoProbe={false} initialPath="/simulate/setup" />);
    expect(screen.getByTestId("simulate-subtabs")).toBeTruthy();
    expect(screen.getByTestId("simulate-subtab-results-3d").textContent).toContain(
      "3D Results"
    );
    expect(screen.queryByTestId("workspace-mode-subparts")).toBeNull();
    expect(screen.getAllByRole("button", { name: "Simulate" })).toHaveLength(1);
  });

  it("updates the 2D preview dimension when a geometry field changes", async () => {
    render(<App autoProbe={false} initialPath="/subparts" />);
    await createFuelPellet();
    await userEvent.type(screen.getByTestId("geom-outer_diameter_mm"), "10");
    await userEvent.type(screen.getByTestId("geom-height_mm"), "12");
    await userEvent.type(screen.getByTestId("geom-dish_depth_mm"), "1");
    expect(screen.getByTestId("preview-2d")).toBeTruthy();
    expect(screen.getByTestId("preview-od").textContent).toBe("OD 10 mm");

    await userEvent.clear(screen.getByTestId("geom-outer_diameter_mm"));
    await userEvent.type(screen.getByTestId("geom-outer_diameter_mm"), "14");
    expect(screen.getByTestId("preview-od").textContent).toBe("OD 14 mm");
  });
});
