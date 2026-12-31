/**
 * Derive viewer dimensions from Step 8 sub-part property values.
 * Missing or non-positive values return null. No default dimensions.
 */

import type { SubpartRecord } from "../pages/subparts/subpartTypes";

export interface PartDimensions {
  radialMm: number;
  heightMm: number;
  innerRadialMm: number | null;
  shape: "cylinder" | "box" | "sphere" | "drum";
}

function positiveMm(part: SubpartRecord, key: string): number | null {
  const raw = part.geometry[key];
  if (raw === undefined) {
    return null;
  }
  const value = Number(raw);
  if (!Number.isFinite(value) || value <= 0) {
    return null;
  }
  return value;
}

export function dimensionsFromSubpart(part: SubpartRecord): PartDimensions | null {
  if (part.kind === "fuel_pellet") {
    const od = positiveMm(part, "outer_diameter_mm");
    const height = positiveMm(part, "height_mm");
    if (od === null || height === null) {
      return null;
    }
    return { radialMm: od / 2, heightMm: height, innerRadialMm: null, shape: "cylinder" };
  }
  if (part.kind === "fuel_pin") {
    const od = positiveMm(part, "clad_outer_diameter_mm");
    const height = positiveMm(part, "height_mm");
    const inner = positiveMm(part, "clad_inner_diameter_mm");
    if (od === null || height === null) {
      return null;
    }
    return {
      radialMm: od / 2,
      heightMm: height,
      innerRadialMm: inner === null ? null : inner / 2,
      shape: "cylinder",
    };
  }
  if (part.kind === "prismatic_block") {
    const flats = positiveMm(part, "across_flats_mm");
    const height = positiveMm(part, "block_height_mm");
    if (flats === null || height === null) {
      return null;
    }
    return { radialMm: flats / 2, heightMm: height, innerRadialMm: null, shape: "box" };
  }
  if (part.kind === "pebble") {
    const od = positiveMm(part, "pebble_diameter_mm");
    if (od === null) {
      return null;
    }
    return { radialMm: od / 2, heightMm: od, innerRadialMm: null, shape: "sphere" };
  }
  if (part.kind === "control_rod") {
    const od = positiveMm(part, "clad_od_mm");
    const height = positiveMm(part, "absorber_length_mm");
    if (od === null || height === null) {
      return null;
    }
    return { radialMm: od / 2, heightMm: height, innerRadialMm: null, shape: "cylinder" };
  }
  const od = positiveMm(part, "drum_od_mm");
  if (od === null) {
    return null;
  }
  return { radialMm: od / 2, heightMm: od, innerRadialMm: null, shape: "drum" };
}

export function mmToCm(mm: number): number {
  return mm / 10;
}

export function svgRadiusPx(radialMm: number, pitchMm: number, cellPx: number): number {
  if (!(pitchMm > 0) || !(cellPx > 0) || !(radialMm > 0)) {
    return 0;
  }
  return (radialMm / pitchMm) * cellPx;
}
