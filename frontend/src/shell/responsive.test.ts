import { describe, expect, it } from "vitest";
import {
  COMPACT_WIDTH,
  DRAWER_WIDTH,
  MIN_WINDOW_HEIGHT,
  MIN_WINDOW_WIDTH,
  RAIL_WIDTH,
  layoutForWidth,
} from "./responsive";

describe("responsive thresholds", () => {
  it("uses the specified minimum window and breakpoint constants", () => {
    expect(MIN_WINDOW_WIDTH).toBe(1024);
    expect(MIN_WINDOW_HEIGHT).toBe(768);
    expect(COMPACT_WIDTH).toBe(1400);
    expect(DRAWER_WIDTH).toBe(1180);
    expect(RAIL_WIDTH).toBe(1120);
  });

  it("keeps full docks at 1400 px and enters compact mode below 1400 px", () => {
    const full = layoutForWidth(1400);
    expect(full.compact).toBe(false);
    expect(full.leftDockPx).toBe(220);
    expect(full.rightInspectorPx).toBe(264);
    expect(full.searchMode).toBe("full");
    expect(full.searchWidthPx).toBe(224);

    const compact = layoutForWidth(1399);
    expect(compact.compact).toBe(true);
    expect(compact.leftDockPx).toBe(196);
    expect(compact.rightInspectorPx).toBe(236);
    expect(compact.searchMode).toBe("short");
    expect(compact.searchWidthPx).toBe(148);
    expect(compact.panelPaddingPx).toBe(7);
    expect(compact.panelGapPx).toBe(5);
  });

  it("collapses the right inspector into a drawer at 1180 px and below", () => {
    expect(layoutForWidth(1181).collapseHeadlineDrawer).toBe(false);
    expect(layoutForWidth(1180).collapseHeadlineDrawer).toBe(true);
    expect(layoutForWidth(1180).rail).toBe(false);
  });

  it("collapses the left dock to a 32 px rail at 1120 px and below", () => {
    const above = layoutForWidth(1121);
    expect(above.rail).toBe(false);
    expect(above.leftDockPx).toBe(196);
    expect(above.searchMode).toBe("short");

    const rail = layoutForWidth(1120);
    expect(rail.rail).toBe(true);
    expect(rail.leftDockPx).toBe(32);
    expect(rail.searchMode).toBe("icon");
    expect(rail.searchWidthPx).toBeNull();
    expect(rail.splitToggle).toBe(true);
  });

  it("applies the 1024 px minimum layout cumulatively", () => {
    const min = layoutForWidth(1024);
    expect(min.compact).toBe(true);
    expect(min.collapseHeadlineDrawer).toBe(true);
    expect(min.rail).toBe(true);
    expect(min.leftDockPx).toBe(32);
  });
});
