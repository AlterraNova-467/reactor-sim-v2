/** @vitest-environment jsdom */
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../../App";
import {
  canContinueMultiPurpose,
  getSetupSession,
  resetSetupSession,
  setPrimary,
  toggleSecondary,
} from "../../state/setupSession";

afterEach(() => {
  cleanup();
  resetSetupSession();
  window.location.hash = "";
});

describe("Step 3A Multi-purpose Continue gating", () => {
  it("requires exactly one Primary and at least one Secondary", async () => {
    render(<App autoProbe={false} initialPath="/purpose/multi" />);
    const continueButton = screen.getByTestId("multipurpose-continue");
    expect(continueButton.getAttribute("aria-disabled")).toBe("true");
    expect(continueButton.getAttribute("data-gated")).toBe("true");
    expect(continueButton.querySelector("[data-testid='gated-padlock']")).not.toBeNull();
    expect(canContinueMultiPurpose()).toBe(false);

    await userEvent.click(screen.getByTestId("primary-row-power_plant"));
    expect(getSetupSession().primary).toBe("power_plant");
    expect(screen.getByTestId("multipurpose-continue").getAttribute("aria-disabled")).toBe(
      "true"
    );
    expect(canContinueMultiPurpose()).toBe(false);

    await userEvent.click(screen.getByTestId("secondary-row-power_plant"));
    expect(getSetupSession().secondaries).toEqual([]);

    await userEvent.click(screen.getByTestId("secondary-row-transmutation"));
    expect(getSetupSession().primary).toBe("power_plant");
    expect(getSetupSession().secondaries).toEqual(["transmutation"]);
    expect(canContinueMultiPurpose()).toBe(true);
    const enabled = screen.getByTestId("multipurpose-continue");
    expect(enabled.getAttribute("aria-disabled")).toBeNull();
    expect(enabled.getAttribute("data-gated")).toBe("false");
    expect(enabled.querySelector("[data-testid='gated-padlock']")).toBeNull();
    expect(enabled.textContent).toContain("Continue");
    expect(screen.getByTestId("primary-row-power_plant").textContent).toContain("Primary");
    expect(screen.getByTestId("secondary-row-power_plant").textContent).toContain(
      "Selected as Primary"
    );
    expect(
      screen.getByTestId("secondary-row-power_plant").querySelector("[data-testid='gated-padlock']")
    ).not.toBeNull();
    expect(screen.getByTestId("multipurpose-gate-reason").textContent).toContain(
      "Primary purpose wins goal conflicts"
    );
  });

  it("shows the locked Multi-purpose breadcrumb and hides workspace tabs", () => {
    render(<App autoProbe={false} initialPath="/purpose/multi" />);
    expect(screen.getByTestId("setup-breadcrumb").textContent).toContain(
      "Start / New Design / Reactor Purpose / Multi-purpose"
    );
    expect(screen.queryByRole("button", { name: "Assembly" })).toBeNull();
    expect(screen.getByTestId("multipurpose-continue").textContent).toContain("Continue");
  });

  it("does not treat two Primaries as a valid Continue state", () => {
    setPrimary("power_plant");
    toggleSecondary("transmutation");
    expect(canContinueMultiPurpose()).toBe(true);
    setPrimary("transmutation");
    expect(getSetupSession().primary).toBe("transmutation");
    expect(getSetupSession().secondaries).toEqual([]);
    expect(canContinueMultiPurpose()).toBe(false);
  });

  it("keeps muted Post-v2.0 purposes unselectable on Multi-purpose", async () => {
    render(<App autoProbe={false} initialPath="/purpose/multi" />);
    await userEvent.click(screen.getByTestId("primary-row-process_heat"));
    await userEvent.click(screen.getByTestId("secondary-row-process_heat"));
    expect(getSetupSession().primary).toBeNull();
    expect(getSetupSession().secondaries).toEqual([]);
    await userEvent.click(screen.getByTestId("primary-row-space_based"));
    expect(getSetupSession().primary).toBeNull();
    expect(screen.getByTestId("space-mission-modal")).toBeTruthy();
  });
});
