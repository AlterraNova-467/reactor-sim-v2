/** @vitest-environment jsdom */
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Button } from "./Button";

afterEach(() => {
  cleanup();
});

describe("design-system Button", () => {
  it("renders rest state without gated or latched flags", () => {
    render(<Button>Continue</Button>);
    const button = screen.getByRole("button", { name: "Continue" });
    expect(button.getAttribute("data-gated")).toBe("false");
    expect(button.getAttribute("data-latched")).toBe("false");
    expect(button.getAttribute("aria-disabled")).toBeNull();
    expect(button.className).toContain("rs-button");
    expect(button.querySelector("[data-testid='gated-padlock']")).toBeNull();
  });

  it("shows a centered 14x14 padlock and aria-disabled when gated", async () => {
    const onClick = vi.fn();
    render(
      <Button gated gatedReason="Select a purpose first." onClick={onClick}>
        Continue
      </Button>
    );
    const button = screen.getByRole("button", { name: "Continue" });
    expect(button.getAttribute("aria-disabled")).toBe("true");
    expect(button.getAttribute("data-gated")).toBe("true");
    expect(button.getAttribute("title")).toBe("Select a purpose first.");
    const padlock = button.querySelector("[data-testid='gated-padlock']");
    expect(padlock).not.toBeNull();
    expect(padlock?.getAttribute("width")).toBe("14");
    expect(padlock?.getAttribute("height")).toBe("14");
    await userEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
    button.focus();
    await userEvent.keyboard("{Enter}");
    expect(onClick).not.toHaveBeenCalled();
  });

  it("keeps the latched class while a navigation button is depressed", () => {
    render(
      <Button latched data-testid="nav-assembly">
        Assembly
      </Button>
    );
    const button = screen.getByTestId("nav-assembly");
    expect(button.className).toContain("is-latched");
    expect(button.getAttribute("aria-pressed")).toBe("true");
  });
});
