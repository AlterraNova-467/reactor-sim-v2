/** @vitest-environment jsdom */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { APP_ROUTES, matchRoute, normalizePath } from "./routes";

afterEach(() => {
  cleanup();
  window.location.hash = "";
});

describe("shell router", () => {
  it("registers steps 1-12 in the proposed order and has no Example Designs route", () => {
    expect(APP_ROUTES.map((route) => route.path)).toEqual([
      "/start",
      "/purpose",
      "/purpose/multi",
      "/cycle",
      "/library",
      "/goals",
      "/pfd",
      "/archetype",
      "/subparts",
      "/assembly",
      "/bop",
      "/simulate/setup",
      "/simulate/results",
      "/simulate/trade",
      "/results-3d",
    ]);
    expect(APP_ROUTES.some((route) => /example|preset|template/i.test(route.title))).toBe(
      false
    );
    expect(normalizePath("/")).toBe("/start");
    expect(normalizePath("/simulate")).toBe("/simulate/setup");
    expect(matchRoute("/library")?.title).toBe("Design Library");
  });

  it("renders the built Start Menu and keeps the shared status bar rule", () => {
    render(<App autoProbe={false} initialPath="/start" />);
    const start = screen.getByTestId("start-page");
    expect(start.getAttribute("data-built")).toBe("true");
    expect(screen.getByTestId("new-design")).toBeTruthy();
    expect(screen.getByTestId("open-library")).toBeTruthy();
    expect(screen.getByTestId("status-bar").textContent).toBe(
      "Runs on this device"
    );
    expect(screen.getByTestId("status-bar").textContent).not.toContain("Ready");
  });

  it("keeps a navigation button latched until the destination route loads", async () => {
    render(<App autoProbe={false} initialPath="/assembly" forcedWidth={1440} />);
    const assembly = screen.getByRole("button", { name: "Assembly" });
    await userEvent.click(assembly);
    expect(assembly.className).toContain("is-latched");
    await waitFor(() => {
      expect(screen.getByTestId("route-placeholder").getAttribute("data-route-path")).toBe(
        "/assembly"
      );
    });
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Assembly" }).getAttribute("data-latched")
      ).toBe("true");
    });
  });

  it("keeps Sub-parts / Assembly / Simulate only in the T05 toolbar", () => {
    render(<App autoProbe={false} initialPath="/subparts" />);
    expect(screen.getAllByRole("button", { name: "Sub-parts" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Assembly" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Simulate" })).toHaveLength(1);
    expect(screen.queryByTestId("workspace-ribbon")).toBeNull();
    expect(screen.queryByTestId("workspace-mode-subparts")).toBeNull();
  });
});
