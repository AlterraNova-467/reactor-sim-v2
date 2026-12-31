/** @vitest-environment jsdom */
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../../App";
import { resetCycleSession } from "../cycle/cycleSession";
import {
  resetSetupSession,
  setPrimary,
  setPurpose,
  toggleSecondary,
} from "../../state/setupSession";
import { GOAL_CATALOG, goalById } from "./goalCatalog";
import { evaluateGoalWithoutRun } from "./goalEvaluation";
import { visibleGoalCategories } from "./goalsCatalogFilter";
import {
  exportGoalRecords,
  getGoalsSession,
  resetGoalsSession,
} from "./goalsSession";
import { GOAL_CONDITION_LABEL } from "./goalTypes";

afterEach(() => {
  cleanup();
  resetGoalsSession();
  resetSetupSession();
  resetCycleSession();
  window.location.hash = "";
  window.localStorage.clear();
  window.sessionStorage.clear();
});

function renderGoals(): void {
  render(<App autoProbe={false} initialPath="/goals" />);
}

describe("Step 5 Design Goals", () => {
  it("starts empty with no default goals and no MWt", () => {
    setPurpose("power_plant");
    renderGoals();
    expect(screen.getByTestId("goals-page").getAttribute("data-built")).toBe(
      "true"
    );
    expect(
      screen.getByText("Set optional target limits for your design")
    ).toBeTruthy();
    expect(
      screen.getByText(
        "Starts empty — add only the goals you want to track. Missed goals warn only and never block runs."
      )
    ).toBeTruthy();
    expect(screen.getByTestId("goals-active-count").textContent).toBe(
      "ACTIVE GOALS (0)"
    );
    expect(screen.getByTestId("goals-empty")).toBeTruthy();
    expect(getGoalsSession().goals).toEqual([]);
    expect(screen.queryByText("300")).toBeNull();
    expect(screen.queryByText("4.5")).toBeNull();
    expect(screen.getByTestId("goals-page").textContent).not.toMatch(/MWt/);
    expect(screen.getByTestId("goals-context-chip").textContent).toContain(
      "Power Plant"
    );
    expect(screen.getByTestId("goals-context-chip").textContent).toContain(
      "Rankine"
    );
    expect(screen.getByTestId("goals-context-chip").textContent).toContain(
      "1 HX"
    );
  });

  it("filters Power and BOP by purpose and always shows the other categories", async () => {
    setPurpose("transmutation");
    renderGoals();
    await userEvent.click(screen.getByTestId("goals-add"));
    expect(screen.queryByText("POWER & BOP")).toBeNull();
    expect(screen.queryByTestId("goals-picker-net_electric_output")).toBeNull();
    expect(screen.getByText("NEUTRONICS")).toBeTruthy();
    expect(screen.getByText("THERMAL & MARGINS")).toBeTruthy();
    expect(screen.getByText("GEOMETRY")).toBeTruthy();
    expect(screen.getByText("TRANSMUTATION")).toBeTruthy();
    expect(
      visibleGoalCategories(false).some((category) => category.id === "power_bop")
    ).toBe(false);

    cleanup();
    resetGoalsSession();
    setPurpose("multi_purpose");
    setPrimary("transmutation");
    toggleSecondary("power_plant");
    renderGoals();
    await userEvent.click(screen.getByTestId("goals-add"));
    expect(screen.getByText("POWER & BOP")).toBeTruthy();
    expect(screen.getByTestId("goals-picker-net_electric_output")).toBeTruthy();
  });

  it("locks Neutron Spectrum and Post-v2.0 Transmutation goals", async () => {
    setPurpose("power_plant");
    renderGoals();
    await userEvent.click(screen.getByTestId("goals-add"));
    const spectrum = screen.getByTestId("goals-picker-neutron_spectrum");
    expect(spectrum.getAttribute("data-locked")).toBe("true");
    expect(spectrum.textContent).toContain("not yet computed");
    await userEvent.click(spectrum);
    expect(getGoalsSession().goals).toEqual([]);

    const breeding = screen.getByTestId("goals-picker-breeding_conversion_ratio");
    const waste = screen.getByTestId("goals-picker-waste_burn_rate");
    expect(breeding.getAttribute("data-locked")).toBe("true");
    expect(waste.getAttribute("data-locked")).toBe("true");
    expect(breeding.textContent).toContain("Breeding / Conversion Ratio");
    expect(screen.getByText("Post-v2.0")).toBeTruthy();
    await userEvent.click(breeding);
    await userEvent.click(waste);
    expect(getGoalsSession().goals).toEqual([]);
  });

  it("splits power peaking into F_Q and F_dH", async () => {
    setPurpose("power_plant");
    renderGoals();
    await userEvent.click(screen.getByTestId("goals-add"));
    expect(screen.queryByText("Power Peaking Factor")).toBeNull();
    expect(screen.getByTestId("goals-picker-power_peaking_f_q").textContent).toContain(
      "F_Q (3D pin peak)"
    );
    expect(
      screen.getByTestId("goals-picker-power_peaking_f_dh").textContent
    ).toContain("F_dH (radial)");
    await userEvent.click(screen.getByTestId("goals-picker-power_peaking_f_q"));
    await userEvent.click(screen.getByTestId("goals-picker-power_peaking_f_dh"));
    expect(screen.getByTestId("goals-row-power_peaking_f_q")).toBeTruthy();
    expect(screen.getByTestId("goals-row-power_peaking_f_dh")).toBeTruthy();
  });

  it("offers only the catalog conditions for each goal", async () => {
    setPurpose("power_plant");
    renderGoals();
    await userEvent.click(screen.getByTestId("goals-add"));
    await userEvent.click(screen.getByTestId("goals-picker-net_electric_output"));
    await userEvent.click(screen.getByTestId("goals-picker-thermal_efficiency"));
    await userEvent.click(screen.getByTestId("goals-picker-keff_target_band"));
    await userEvent.click(screen.getByTestId("goals-picker-fuel_enrichment_cap"));
    await userEvent.click(screen.getByTestId("goals-picker-core_active_height"));

    const net = screen.getByTestId("goals-condition-net_electric_output");
    expect(net.tagName).toBe("SELECT");
    expect(
      Array.from((net as HTMLSelectElement).options).map((option) => option.value)
    ).toEqual(["gte", "band"]);

    expect(
      screen.getByTestId("goals-condition-thermal_efficiency").textContent
    ).toBe(">=");
    expect(screen.getByTestId("goals-condition-keff_target_band").textContent).toBe(
      "band"
    );
    expect(
      screen.getByTestId("goals-condition-fuel_enrichment_cap").textContent
    ).toBe("<=");

    const height = screen.getByTestId("goals-condition-core_active_height");
    expect(
      Array.from((height as HTMLSelectElement).options).map(
        (option) => option.value
      )
    ).toEqual(["lte", "band"]);

    for (const definition of GOAL_CATALOG) {
      if (definition.availability !== "available") {
        expect(definition.conditions).toEqual([]);
        continue;
      }
      expect(definition.conditions.length).toBeGreaterThan(0);
      for (const condition of definition.conditions) {
        expect(GOAL_CONDITION_LABEL[condition]).toBeTruthy();
      }
    }
  });

  it("shows empty lower and upper inputs for a band and never prefills targets", async () => {
    setPurpose("power_plant");
    renderGoals();
    await userEvent.click(screen.getByTestId("goals-add"));
    await userEvent.click(screen.getByTestId("goals-picker-keff_target_band"));
    const lower = screen.getByTestId(
      "goals-lower-keff_target_band"
    ) as HTMLInputElement;
    const upper = screen.getByTestId(
      "goals-upper-keff_target_band"
    ) as HTMLInputElement;
    expect(lower.value).toBe("");
    expect(upper.value).toBe("");
    await userEvent.type(lower, "0.99");
    await userEvent.type(upper, "1.01");
    expect(exportGoalRecords()[0]).toMatchObject({
      id: "keff_target_band",
      condition: "band",
      lower: 0.99,
      upper: 1.01,
      target: null,
      unit: "dimensionless",
      sourceField: "k_eff",
    });
  });

  it("adds and removes goals, returning to the empty state", async () => {
    setPurpose("power_plant");
    renderGoals();
    await userEvent.click(screen.getByTestId("goals-add"));
    await userEvent.click(screen.getByTestId("goals-picker-minimum_dnbr"));
    expect(screen.getByTestId("goals-row-minimum_dnbr")).toBeTruthy();
    expect(screen.getByTestId("goals-target-minimum_dnbr")).toHaveProperty(
      "value",
      ""
    );
    expect(screen.getByTestId("goals-reference-minimum_dnbr").textContent).toBe(
      "reference 1.30"
    );
    expect(screen.getByTestId("goals-eval-minimum_dnbr").textContent).toBe(
      "not evaluated - no run"
    );
    expect(evaluateGoalWithoutRun("minimum_dnbr").value).toBeNull();

    await userEvent.click(screen.getByTestId("goals-add"));
    expect(
      screen.getByTestId("goals-picker-minimum_dnbr").getAttribute("data-added")
    ).toBe("true");
    expect(screen.getByTestId("goals-picker-minimum_dnbr").textContent).toContain(
      "Added"
    );
    await userEvent.click(screen.getByTestId("goals-picker-minimum_mcpr"));
    expect(screen.getByTestId("goals-reference-minimum_mcpr").textContent).toBe(
      "reference 1.20"
    );

    await userEvent.click(screen.getByTestId("goals-remove-minimum_dnbr"));
    await userEvent.click(screen.getByTestId("goals-remove-minimum_mcpr"));
    expect(screen.getByTestId("goals-empty")).toBeTruthy();
    expect(screen.getByTestId("goals-active-count").textContent).toBe(
      "ACTIVE GOALS (0)"
    );
    expect(getGoalsSession().goals).toEqual([]);
  });

  it("never gates Continue or Skip and keeps goals in app memory only", async () => {
    setPurpose("power_plant");
    renderGoals();
    const skip = screen.getByTestId("goals-skip");
    const proceed = screen.getByTestId("goals-continue");
    expect(skip.getAttribute("aria-disabled")).toBeNull();
    expect(proceed.getAttribute("aria-disabled")).toBeNull();
    expect(skip.getAttribute("data-gated")).toBe("false");
    expect(proceed.getAttribute("data-gated")).toBe("false");
    expect(screen.getByText("Edit anytime from the Goals panel.")).toBeTruthy();
    expect(screen.getByText("Conflict Priority:")).toBeTruthy();
    expect(screen.getByText("Primary > Secondary")).toBeTruthy();

    await userEvent.click(screen.getByTestId("goals-add"));
    await userEvent.click(screen.getByTestId("goals-picker-vessel_outer_diameter"));
    expect(
      (screen.getByTestId("goals-target-vessel_outer_diameter") as HTMLInputElement)
        .value
    ).toBe("");
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    expect(goalById("vessel_outer_diameter").sourceField).toBe("outer_radius_cm");

    await userEvent.click(screen.getByTestId("goals-continue"));
    expect(screen.getByTestId("route-placeholder").getAttribute("data-route-path")).toBe(
      "/pfd"
    );
  });

  it("lets Skip for now reach Plant PFD with an empty goal list", async () => {
    renderGoals();
    await userEvent.click(screen.getByTestId("goals-skip"));
    expect(screen.getByTestId("route-placeholder").getAttribute("data-route-path")).toBe(
      "/pfd"
    );
  });
});
