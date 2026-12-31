/** @vitest-environment jsdom */
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../../App";
import { ARCHETYPE_CATALOG } from "./archetypeCatalog";
import {
  canOpenReactorWorkspace,
  getArchetypeSession,
  resetArchetypeSession,
} from "./archetypeSession";

afterEach(() => {
  cleanup();
  resetArchetypeSession();
  window.location.hash = "";
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe("Step 7 Core Archetype Picker", () => {
  it("renders the six design tiles with names and always-visible descriptions", () => {
    render(<App autoProbe={false} initialPath="/archetype" />);
    expect(screen.getByTestId("archetype-page").getAttribute("data-built")).toBe(
      "true"
    );
    expect(screen.getByText("Choose a core archetype")).toBeTruthy();
    expect(
      screen.getByText(
        "Choose the core layout the reactor will be built from. Geometry and materials stay editable in the Reactor Workspace."
      )
    ).toBeTruthy();
    expect(screen.getByText("Reactor · New design")).toBeTruthy();
    expect(
      screen.getByText(
        "One archetype is required. Homogeneous cores are not simulated."
      )
    ).toBeTruthy();
    expect(screen.getByText("LATTICES")).toBeTruthy();
    expect(screen.getByText("PRISMATIC BLOCKS")).toBeTruthy();
    expect(screen.getByText("OTHER")).toBeTruthy();

    for (const item of ARCHETYPE_CATALOG) {
      const tile = screen.getByTestId("archetype-tile-" + item.id);
      expect(tile.textContent).toContain(item.name);
      expect(tile.textContent).toContain(item.description);
      expect(tile.querySelector("svg.rs-archetype-cross-section")).not.toBeNull();
    }
    expect(screen.getAllByRole("radio")).toHaveLength(6);
  });

  it("gates Open Reactor Workspace until one archetype is selected", async () => {
    render(<App autoProbe={false} initialPath="/archetype" />);
    const openButton = screen.getByTestId("archetype-open");
    expect(openButton.getAttribute("aria-disabled")).toBe("true");
    expect(openButton.getAttribute("data-gated")).toBe("true");
    expect(openButton.querySelector("[data-testid='gated-padlock']")).not.toBeNull();
    expect(canOpenReactorWorkspace()).toBe(false);
    expect(getArchetypeSession().selected).toBeNull();

    await userEvent.click(openButton);
    expect(screen.getByTestId("archetype-page")).toBeTruthy();
    expect(getArchetypeSession().selected).toBeNull();
  });

  it("keeps a single selection and enables Open Reactor Workspace after a choice", async () => {
    render(<App autoProbe={false} initialPath="/archetype" />);
    await userEvent.click(screen.getByTestId("archetype-tile-square_pin_lattice"));
    expect(getArchetypeSession().selected).toBe("square_pin_lattice");
    expect(
      screen.getByTestId("archetype-tile-square_pin_lattice").getAttribute("aria-checked")
    ).toBe("true");
    expect(
      screen.getByTestId("archetype-tile-hexagonal_pin_lattice").getAttribute("aria-checked")
    ).toBe("false");

    await userEvent.click(
      screen.getByTestId("archetype-tile-hexagonal_pin_lattice")
    );
    expect(getArchetypeSession().selected).toBe("hexagonal_pin_lattice");
    expect(
      screen.getByTestId("archetype-tile-square_pin_lattice").getAttribute("aria-checked")
    ).toBe("false");
    expect(
      screen.getByTestId("archetype-tile-hexagonal_pin_lattice").getAttribute("aria-checked")
    ).toBe("true");
    expect(
      screen.getAllByRole("radio").filter((tile) => tile.getAttribute("aria-checked") === "true")
    ).toHaveLength(1);

    const enabled = screen.getByTestId("archetype-open");
    expect(enabled.getAttribute("aria-disabled")).toBeNull();
    expect(enabled.getAttribute("data-gated")).toBe("false");
    expect(enabled.querySelector("[data-testid='gated-padlock']")).toBeNull();
    expect(enabled.textContent).toContain("Open Reactor Workspace");
    expect(canOpenReactorWorkspace()).toBe(true);
  });

  it("does not load a prebuilt design or persist the selection", async () => {
    render(<App autoProbe={false} initialPath="/archetype" />);
    await userEvent.click(screen.getByTestId("archetype-tile-pebble_bed"));
    const pageText = screen.getByTestId("archetype-page").textContent ?? "";
    expect(pageText).not.toMatch(/example|preset|template|SMR-160/i);
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);

    await userEvent.click(screen.getByTestId("archetype-open"));
    expect(getArchetypeSession().selected).toBe("pebble_bed");
  });
});
