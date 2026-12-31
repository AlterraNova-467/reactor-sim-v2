/** @vitest-environment jsdom */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../../App";
import { resetSetupSession } from "../../state/setupSession";

afterEach(() => {
  cleanup();
  resetSetupSession();
  window.location.hash = "";
});

const FORBIDDEN = /example|preset|template/i;

describe("Steps 1-3A contain no example, preset, or template text", () => {
  it.each(["/start", "/purpose", "/purpose/multi"] as const)(
    "has no example, preset, or template text on %s",
    (path) => {
      render(<App autoProbe={false} initialPath={path} />);
      const shell = screen.getByTestId("app-shell");
      expect(shell.textContent ?? "").not.toMatch(FORBIDDEN);
    }
  );
});
