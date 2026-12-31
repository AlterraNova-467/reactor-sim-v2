/** @vitest-environment jsdom */
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../../App";
import {
  getSetupSession,
  resetSetupSession,
} from "../../state/setupSession";

afterEach(() => {
  cleanup();
  resetSetupSession();
  window.location.hash = "";
});

describe("Step 2 Reactor Purpose", () => {
  it("keeps muted Post-v2.0 purposes unselectable", async () => {
    render(<App autoProbe={false} initialPath="/purpose" />);
    const processHeat = screen.getByTestId("purpose-card-process_heat");
    const spaceBased = screen.getByTestId("purpose-card-space_based");
    expect(processHeat.getAttribute("data-available")).toBe("false");
    expect(spaceBased.getAttribute("data-available")).toBe("false");
    expect(processHeat.getAttribute("aria-disabled")).toBe("true");
    expect(spaceBased.getAttribute("aria-disabled")).toBe("true");
    expect(processHeat.textContent).toContain("Post-v2.0");
    expect(spaceBased.textContent).toContain("Post-v2.0");

    await userEvent.click(processHeat);
    expect(getSetupSession().purpose).toBeNull();
    expect(screen.getByTestId("purpose-page")).toBeTruthy();

    await userEvent.click(spaceBased);
    expect(getSetupSession().purpose).toBeNull();
    expect(screen.getByTestId("space-mission-modal")).toBeTruthy();
    expect(screen.getByTestId("purpose-page")).toBeTruthy();
  });

  it("shows the locked breadcrumb and hides workspace tabs", () => {
    render(<App autoProbe={false} initialPath="/purpose" />);
    expect(screen.getByTestId("setup-breadcrumb").textContent).toContain(
      "Start / New Design / Reactor Purpose"
    );
    expect(screen.getByRole("button", { name: "< Back to Start" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Assembly" })).toBeNull();
  });

  it("lets Power Plant, Transmutation, and Multi-purpose proceed", async () => {
    render(<App autoProbe={false} initialPath="/purpose" />);
    await userEvent.click(screen.getByTestId("purpose-card-power_plant"));
    expect(getSetupSession().purpose).toBe("power_plant");
    expect(screen.getByTestId("route-placeholder").getAttribute("data-route-path")).toBe(
      "/cycle"
    );
  });
});
