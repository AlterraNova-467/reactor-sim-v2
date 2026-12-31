import { describe, expect, it } from "vitest";
import {
  HEAT_REJECTION,
  HX_STAGES,
  POWER_CYCLES,
  type HeatRejectionId,
  type HxStageId,
  type PowerCycleId,
} from "./cycleCatalog";
import { computePreviewLayout, findLabelOverlaps } from "./previewLayout";

const CYCLES = POWER_CYCLES.map((item) => item.id);
const HX = HX_STAGES.map((item) => item.id);
const HEAT = HEAT_REJECTION.map((item) => item.id);

describe("Step 3B preview layout", () => {
  it("labels every loop boundary and keeps labels off other labels, symbols, and boundary lines", () => {
    const failures: string[] = [];
    for (const cycle of CYCLES) {
      for (const hx of HX) {
        for (const heat of HEAT) {
          const layout = computePreviewLayout(
            cycle as PowerCycleId,
            hx as HxStageId,
            heat as HeatRejectionId
          );
          const combo = cycle + "/" + String(hx) + "/" + heat;
          if (layout.loops.length === 0) {
            failures.push(combo + " has no loop boundaries");
          }
          for (const loop of layout.loops) {
            if (!loop.label.trim()) {
              failures.push(combo + " loop " + loop.id + " has no label");
            }
            if (!layout.labels.some((label) => label.id === loop.labelBox.id && label.text === loop.label)) {
              failures.push(combo + " loop " + loop.id + " label is missing from the label list");
            }
          }
          if (!layout.loops.some((loop) => loop.label === "COOLING LOOP")) {
            failures.push(combo + " is missing the COOLING LOOP label");
          }
          for (const problem of findLabelOverlaps(layout)) {
            failures.push(combo + " " + problem);
          }
        }
      }
    }
    expect(failures).toEqual([]);
  });
});
