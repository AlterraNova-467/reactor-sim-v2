/** @vitest-environment jsdom */
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../../App";
import { resetSetupSession } from "../../state/setupSession";
import { resetCycleSession } from "./cycleSession";

afterEach(() => {
  cleanup();
  resetSetupSession();
  resetCycleSession();
  window.location.hash = "";
});

describe("Step 3B Thermodynamic Cycle + HX Count", () => {
  it("keeps all three power cycles enabled", () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    expect(screen.getByTestId("cycle-page").getAttribute("data-built")).toBe("true");
    for (const id of ["rankine", "brayton", "combined"] as const) {
      const button = screen.getByTestId("cycle-" + id);
      expect(button.getAttribute("data-available")).toBe("true");
      expect(button.getAttribute("aria-disabled")).toBeNull();
      expect(button).not.toHaveProperty("disabled", true);
    }
    expect(screen.getByTestId("cycle-rankine").textContent).toContain("Rankine");
    expect(screen.getByTestId("cycle-rankine").textContent).toContain("Steam / ORC");
    expect(screen.getByTestId("cycle-brayton").textContent).toContain("Brayton");
    expect(screen.getByTestId("cycle-brayton").textContent).toContain("Helium / sCO₂ / Air");
    expect(screen.getByTestId("cycle-combined").textContent).toContain("Combined Cycle");
    expect(screen.getByTestId("cycle-combined").textContent).toContain("Brayton + Rankine");
  });

  it("shows the current HX stage labels", () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    expect(screen.getByTestId("hx-0").textContent).toBe("0  Direct");
    expect(screen.getByTestId("hx-1").textContent).toBe("1  Indirect");
    expect(screen.getByTestId("hx-2").textContent).toBe("2  Interm.");
    expect(screen.getByTestId("hx-3").textContent).toBe("3+  Cascaded");
    expect(screen.queryByText("1  Std")).toBeNull();
  });

  it("keeps Thermal Storage disabled as the only Post-v2.0 row", async () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    const storage = screen.getByTestId("thermal-storage-row");
    expect(storage.getAttribute("aria-disabled")).toBe("true");
    expect(storage.textContent).toContain("THERMAL STORAGE");
    expect(storage.textContent).toContain("Pre-HX  /  Post-HX  /  Parallel");
    expect(storage.textContent).toContain("Post-v2.0");
    await userEvent.click(storage);
    expect(screen.getByTestId("cycle-footer-summary").textContent).toBe(
      "Rankine  ·  1 HX — Indirect, 2 loops"
    );
    expect(screen.getAllByText("Post-v2.0")).toHaveLength(1);
  });

  it("offers the three heat-rejection choices", async () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    expect(screen.getByTestId("heat-cooling_tower").textContent).toContain("Cooling Tower");
    expect(screen.getByTestId("heat-once_through").textContent).toContain("Once-Through");
    expect(screen.getByTestId("heat-dry_air").textContent).toContain("Dry Air Cooler");
    await userEvent.click(screen.getByTestId("heat-once_through"));
    expect(screen.getByTestId("heat-once_through").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("plant-preview").getAttribute("data-heat-rejection")).toBe(
      "once_through"
    );
  });

  it("has no Working Fluid Class control", () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    const page = screen.getByTestId("cycle-page");
    expect(page.textContent).not.toMatch(/Working Fluid Class/i);
    expect(page.textContent).not.toMatch(/District/i);
    expect(screen.queryByTestId("working-fluid-class")).toBeNull();
  });

  it("updates the footer summary from the current selection", async () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    expect(screen.getByTestId("cycle-footer-summary").textContent).toBe(
      "Rankine  ·  1 HX — Indirect, 2 loops"
    );
    await userEvent.click(screen.getByTestId("cycle-brayton"));
    expect(screen.getByTestId("cycle-footer-summary").textContent).toBe(
      "Brayton  ·  1 HX — Indirect, 2 loops"
    );
    await userEvent.click(screen.getByTestId("hx-0"));
    expect(screen.getByTestId("cycle-footer-summary").textContent).toBe(
      "Brayton  ·  0 HX — Direct"
    );
    await userEvent.click(screen.getByTestId("cycle-combined"));
    await userEvent.click(screen.getByTestId("hx-3"));
    expect(screen.getByTestId("cycle-footer-summary").textContent).toBe(
      "Combined Cycle  ·  3+ HX — Cascaded"
    );
    expect(screen.getByTestId("preview-header-summary").textContent).toBe(
      "Combined Cycle · 3+ HX"
    );
  });

  it("changes preview loop boundaries with HX count", async () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    const preview = screen.getByTestId("plant-preview");
    expect(preview.getAttribute("data-preview-kind")).toBe("reference");
    expect(preview.getAttribute("data-loop-count")).toBe("3");
    expect(screen.getByTestId("loop-primary")).toBeTruthy();
    expect(screen.getByTestId("loop-power")).toBeTruthy();
    expect(screen.getByTestId("loop-cooling")).toBeTruthy();

    await userEvent.click(screen.getByTestId("hx-0"));
    expect(screen.getByTestId("plant-preview").getAttribute("data-loop-count")).toBe("2");
    expect(screen.getByTestId("loop-process-0").textContent).toContain("DIRECT LOOP");
    expect(screen.queryByTestId("loop-primary")).toBeNull();

    await userEvent.click(screen.getByTestId("hx-2"));
    expect(screen.getByTestId("plant-preview").getAttribute("data-loop-count")).toBe("4");
    expect(screen.getByTestId("loop-process-0").textContent).toContain("PRIMARY LOOP");
    expect(screen.getByTestId("loop-process-1").textContent).toContain("INTERMEDIATE LOOP");
    expect(screen.getByTestId("loop-process-2").textContent).toContain("POWER LOOP");

    await userEvent.click(screen.getByTestId("hx-3"));
    expect(screen.getByTestId("plant-preview").getAttribute("data-loop-count")).toBe("5");
    expect(screen.getByTestId("loop-process-3").textContent).toContain("POWER LOOP");
    expect(screen.getByTestId("loop-cooling").textContent).toContain("COOLING LOOP");
  });

  it("draws Combined Cycle with gas turbine, steam turbine, and HRSG", async () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    await userEvent.click(screen.getByTestId("cycle-combined"));
    const preview = screen.getByTestId("plant-preview");
    expect(preview.textContent).toContain("Gas Turbine");
    expect(preview.textContent).toContain("Steam Turbine");
    expect(preview.textContent).toContain("HRSG");
    expect(preview.textContent).toContain("Compressor");
    expect(preview.textContent).toContain("COOLING LOOP");
    expect(preview.getAttribute("data-preview-kind")).toBe("preliminary");
    expect(screen.getByTestId("pipe-hrsg-exhaust")).toBeTruthy();
  });

  it("renders the four legend labels", async () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    const legend = screen.getByTestId("preview-legend");
    expect(legend.textContent).toContain("Hot");
    expect(legend.textContent).toContain("Warm");
    expect(legend.textContent).toContain("Cooled");
    expect(legend.textContent).toContain("Cold");
    await userEvent.click(screen.getByTestId("cycle-combined"));
    await userEvent.click(screen.getByTestId("hx-3"));
    const combinedLegend = screen.getByTestId("preview-legend");
    expect(combinedLegend.textContent).toContain("Hot");
    expect(combinedLegend.textContent).toContain("Warm");
    expect(combinedLegend.textContent).toContain("Cooled");
    expect(combinedLegend.textContent).toContain("Cold");
  });

  it("continues to the next registered route and shows no engineering numbers", async () => {
    render(<App autoProbe={false} initialPath="/cycle" />);
    const page = screen.getByTestId("cycle-page");
    expect(page.textContent).not.toMatch(/\d+(\.\d+)?\s?(MPa|MWt|MWe|K|°C|kg\/s)/);
    expect(page.textContent).toContain(
      "Working fluid, pressures, and sizing are configured in Plant PFD."
    );
    await userEvent.click(screen.getByTestId("cycle-continue"));
    expect(screen.getByTestId("goals-page").getAttribute("data-route-id")).toBe(
      "goals"
    );
    expect(screen.getByTestId("goals-page").getAttribute("data-built")).toBe(
      "true"
    );
  });
});
