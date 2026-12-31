/**
 * Step 3B catalog. Labels are copied from the current CY3-D / DS2 v4 design
 * context. No presets, templates, or engineering numbers.
 */

export type PowerCycleId = "rankine" | "brayton" | "combined";
export type HxStageId = 0 | 1 | 2 | 3;
export type HeatRejectionId = "cooling_tower" | "once_through" | "dry_air";

export interface PowerCycleOption {
  id: PowerCycleId;
  label: string;
  fluids: string;
}

export interface HxStageOption {
  id: HxStageId;
  label: string;
  summary: string;
  processLoopCount: number;
}

export interface HeatRejectionOption {
  id: HeatRejectionId;
  label: string;
}

export const POWER_CYCLES: PowerCycleOption[] = [
  { id: "rankine", label: "Rankine", fluids: "Steam / ORC" },
  { id: "brayton", label: "Brayton", fluids: "Helium / sCO₂ / Air" },
  { id: "combined", label: "Combined Cycle", fluids: "Brayton + Rankine" },
];

export const HX_STAGES: HxStageOption[] = [
  { id: 0, label: "0  Direct", summary: "Direct", processLoopCount: 1 },
  {
    id: 1,
    label: "1  Indirect",
    summary: "Indirect, 2 loops",
    processLoopCount: 2,
  },
  {
    id: 2,
    label: "2  Interm.",
    summary: "Intermediate",
    processLoopCount: 3,
  },
  {
    id: 3,
    label: "3+  Cascaded",
    summary: "Cascaded",
    processLoopCount: 4,
  },
];

export const HEAT_REJECTION: HeatRejectionOption[] = [
  { id: "cooling_tower", label: "Cooling Tower" },
  { id: "once_through", label: "Once-Through" },
  { id: "dry_air", label: "Dry Air Cooler" },
];

export const THERMAL_STORAGE_LABEL = "Pre-HX  /  Post-HX  /  Parallel";

export function cycleById(id: PowerCycleId): PowerCycleOption {
  const found = POWER_CYCLES.find((item) => item.id === id);
  if (!found) {
    throw new Error("Unknown power cycle: " + id);
  }
  return found;
}

export function hxById(id: HxStageId): HxStageOption {
  const found = HX_STAGES.find((item) => item.id === id);
  if (!found) {
    throw new Error("Unknown HX stage: " + String(id));
  }
  return found;
}

export function heatRejectionById(id: HeatRejectionId): HeatRejectionOption {
  const found = HEAT_REJECTION.find((item) => item.id === id);
  if (!found) {
    throw new Error("Unknown heat rejection: " + id);
  }
  return found;
}

export function hxCountLabel(id: HxStageId): string {
  return id === 3 ? "3+ HX" : String(id) + " HX";
}

export function previewHeaderSummary(
  cycle: PowerCycleId,
  hx: HxStageId
): string {
  return cycleById(cycle).label + " · " + hxCountLabel(hx);
}

export function footerSummary(cycle: PowerCycleId, hx: HxStageId): string {
  return (
    cycleById(cycle).label + "  ·  " + hxCountLabel(hx) + " — " + hxById(hx).summary
  );
}

export function processLoopLabels(hx: HxStageId): string[] {
  if (hx === 0) {
    return ["DIRECT LOOP"];
  }
  if (hx === 1) {
    return ["PRIMARY LOOP", "POWER LOOP"];
  }
  if (hx === 2) {
    return ["PRIMARY LOOP", "INTERMEDIATE LOOP", "POWER LOOP"];
  }
  return ["PRIMARY LOOP", "INTERMEDIATE LOOP", "CASCADE LOOP", "POWER LOOP"];
}

export function isReferencePreview(
  cycle: PowerCycleId,
  hx: HxStageId,
  heat: HeatRejectionId
): boolean {
  return cycle === "rankine" && hx === 1 && heat === "cooling_tower";
}
