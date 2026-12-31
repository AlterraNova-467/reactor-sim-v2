/** @vitest-environment jsdom */
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../../App";
import { RouterProvider } from "../../shell/router";
import { resetSetupSession } from "../../state/setupSession";
import { StartMenuPage } from "./StartMenuPage";

afterEach(() => {
  cleanup();
  resetSetupSession();
  window.location.hash = "";
});

describe("Step 1 Start Menu", () => {
  it("latches the L85 logo for the current Start Menu instance only", async () => {
    const first = render(
      <RouterProvider initialPath="/start">
        <StartMenuPage />
      </RouterProvider>
    );
    const logo = screen.getByTestId("l85-logo");
    expect(logo.getAttribute("data-latched")).toBe("false");
    await userEvent.click(logo);
    expect(logo.getAttribute("data-latched")).toBe("true");
    expect(screen.getByTestId("start-confetti")).toBeTruthy();
    await userEvent.click(logo);
    expect(logo.getAttribute("data-latched")).toBe("true");
    first.unmount();

    render(
      <RouterProvider initialPath="/start">
        <StartMenuPage />
      </RouterProvider>
    );
    expect(screen.getByTestId("l85-logo").getAttribute("data-latched")).toBe(
      "false"
    );
    expect(screen.queryByTestId("start-confetti")).toBeNull();
  });

  it("routes New Design to Reactor Purpose and Open Library to the library placeholder", async () => {
    render(<App autoProbe={false} initialPath="/start" />);
    await userEvent.click(screen.getByTestId("new-design"));
    expect(screen.getByTestId("purpose-page")).toBeTruthy();
    cleanup();
    render(<App autoProbe={false} initialPath="/start" />);
    await userEvent.click(screen.getByTestId("open-library"));
    expect(screen.getByTestId("route-placeholder").getAttribute("data-route-path")).toBe(
      "/library"
    );
  });

  it("shows the locked Start Menu chrome and the real app version", () => {
    render(<App autoProbe={false} initialPath="/start" />);
    expect(screen.getByTestId("new-design").textContent).toContain("New Design...");
    expect(screen.getByTestId("open-library").textContent).toContain("Open Library...");
    expect(screen.getByTestId("start-disclaimer").textContent).toContain(
      "Educational nuclear simulator: not official or licensed software."
    );
    expect(screen.getByTestId("start-version").textContent).toBe("v0.1.0");
    expect(screen.queryByRole("button", { name: "Assembly" })).toBeNull();
    expect(screen.queryByRole("button", { name: "< Back" })).toBeNull();
    expect(screen.getByTestId("settings-button")).toBeTruthy();
    expect(screen.getByTestId("info-button")).toBeTruthy();
  });
});
