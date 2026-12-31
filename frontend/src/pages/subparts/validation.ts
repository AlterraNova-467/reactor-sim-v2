import { kindDef, type SubpartRecord } from "./subpartTypes";

export interface FieldIssue {
  field: string;
  message: string;
}

function parseNumber(raw: string): number | null {
  const trimmed = raw.trim();
  if (trimmed === "") {
    return null;
  }
  const value = Number(trimmed);
  if (!Number.isFinite(value)) {
    return null;
  }
  return value;
}

function requirePositive(
  issues: FieldIssue[],
  field: string,
  label: string,
  raw: string,
  allowZero = false
): number | null {
  if (raw.trim() === "") {
    issues.push({ field, message: label + " is required." });
    return null;
  }
  const value = parseNumber(raw);
  if (value === null) {
    issues.push({ field, message: label + " must be a finite number." });
    return null;
  }
  if (allowZero ? value < 0 : value <= 0) {
    issues.push({
      field,
      message: allowZero
        ? label + " must be zero or greater."
        : label + " must be greater than zero.",
    });
    return null;
  }
  return value;
}

export function validateSubpart(part: SubpartRecord): FieldIssue[] {
  const issues: FieldIssue[] = [];
  const def = kindDef(part.kind);

  if (part.name.trim() === "") {
    issues.push({ field: "name", message: "Sub-part name is required." });
  }

  const values: Record<string, number | null> = {};
  for (const field of def.geometryFields) {
    const allowZero = field.key === "dish_depth_mm";
    values[field.key] = requirePositive(
      issues,
      field.key,
      field.label,
      part.geometry[field.key] ?? "",
      allowZero
    );
  }

  if (def.fuelIsotopics) {
    if (part.enrichmentWtPct.trim() === "") {
      issues.push({ field: "enrichment_wt_pct", message: "U-235 enrichment is required." });
    } else {
      const enrichment = parseNumber(part.enrichmentWtPct);
      if (enrichment === null) {
        issues.push({
          field: "enrichment_wt_pct",
          message: "U-235 enrichment must be a finite number.",
        });
      } else if (enrichment < 0 || enrichment > 100) {
        issues.push({
          field: "enrichment_wt_pct",
          message: "U-235 enrichment must be between 0 and 100 wt%.",
        });
      }
    }
  }

  if (!part.materialId) {
    issues.push({ field: "material_id", message: "A cited catalog material is required." });
  }

  if (part.kind === "fuel_pellet") {
    const od = values.outer_diameter_mm;
    const height = values.height_mm;
    const dish = values.dish_depth_mm;
    if (od !== null && height !== null && dish !== null && dish * 2 >= height) {
      issues.push({
        field: "dish_depth_mm",
        message: "Dish Depth must be less than half the pellet Height.",
      });
    }
  }

  if (part.kind === "fuel_pin") {
    const pellet = values.pellet_diameter_mm;
    const cladIn = values.clad_inner_diameter_mm;
    const cladOut = values.clad_outer_diameter_mm;
    if (pellet !== null && cladIn !== null && pellet >= cladIn) {
      issues.push({
        field: "pellet_diameter_mm",
        message: "Pellet Diameter must be less than Clad Inner Diameter.",
      });
    }
    if (cladIn !== null && cladOut !== null && cladIn >= cladOut) {
      issues.push({
        field: "clad_inner_diameter_mm",
        message: "Clad Inner Diameter must be less than Clad Outer Diameter.",
      });
    }
  }

  if (part.kind === "prismatic_block") {
    const flats = values.across_flats_mm;
    const fuel = values.fuel_hole_diameter_mm;
    const coolant = values.coolant_hole_diameter_mm;
    const pitch = values.hole_pitch_mm;
    if (fuel !== null && pitch !== null && fuel >= pitch) {
      issues.push({
        field: "fuel_hole_diameter_mm",
        message: "Fuel Hole Dia. must be less than Hole Pitch.",
      });
    }
    if (coolant !== null && pitch !== null && coolant >= pitch) {
      issues.push({
        field: "coolant_hole_diameter_mm",
        message: "Coolant Hole Dia. must be less than Hole Pitch.",
      });
    }
    if (flats !== null && pitch !== null && pitch >= flats) {
      issues.push({
        field: "hole_pitch_mm",
        message: "Hole Pitch must be less than Across Flats.",
      });
    }
  }

  if (part.kind === "pebble") {
    const pebble = values.pebble_diameter_mm;
    const zone = values.fuel_zone_diameter_mm;
    const kernel = values.triso_kernel_diameter_mm;
    const particles = values.particles_per_pebble;
    if (pebble !== null && zone !== null && zone >= pebble) {
      issues.push({
        field: "fuel_zone_diameter_mm",
        message: "Fuel Zone Dia. must be less than Pebble Diameter.",
      });
    }
    if (zone !== null && kernel !== null && kernel >= zone) {
      issues.push({
        field: "triso_kernel_diameter_mm",
        message: "TRISO Kernel Dia. must be less than Fuel Zone Dia.",
      });
    }
    if (particles !== null && !Number.isInteger(particles)) {
      issues.push({
        field: "particles_per_pebble",
        message: "Particles / Pebble must be a whole number.",
      });
    }
  }

  if (part.kind === "control_rod") {
    const absorber = values.absorber_od_mm;
    const clad = values.clad_od_mm;
    const count = values.rod_count;
    if (absorber !== null && clad !== null && absorber >= clad) {
      issues.push({
        field: "absorber_od_mm",
        message: "Absorber OD must be less than Clad OD.",
      });
    }
    if (count !== null && !Number.isInteger(count)) {
      issues.push({
        field: "rod_count",
        message: "Number of Rods must be a whole number.",
      });
    }
  }

  if (part.kind === "control_drum") {
    const od = values.drum_od_mm;
    const arc = values.absorber_arc_deg;
    const thickness = values.absorber_thickness_mm;
    if (arc !== null && (arc <= 0 || arc > 360)) {
      issues.push({
        field: "absorber_arc_deg",
        message: "Absorber Arc must be greater than 0 and at most 360 deg.",
      });
    }
    if (od !== null && thickness !== null && thickness * 2 >= od) {
      issues.push({
        field: "absorber_thickness_mm",
        message: "Absorber Thickness must be less than the drum radius.",
      });
    }

    const minRaw = part.rotationRangeMinDeg;
    const maxRaw = part.rotationRangeMaxDeg;
    const angleRaw = part.rotationAngleDeg;
    const min = requirePositive(issues, "rotation_range_min_deg", "Rotation Range minimum", minRaw, true);
    const max = requirePositive(issues, "rotation_range_max_deg", "Rotation Range maximum", maxRaw, true);
    const angle = requirePositive(issues, "rotation_angle_deg", "Rotation Angle", angleRaw, true);
    if (min !== null && max !== null && min >= max) {
      issues.push({
        field: "rotation_range_max_deg",
        message: "Rotation Range maximum must be greater than the minimum.",
      });
    }
    if (min !== null && max !== null && angle !== null && (angle < min || angle > max)) {
      issues.push({
        field: "rotation_angle_deg",
        message: "Rotation Angle must lie inside the Rotation Range.",
      });
    }
  }

  return issues;
}

export function geometryReadyForPreview(part: SubpartRecord): boolean {
  const def = kindDef(part.kind);
  return def.geometryFields.every((field) => {
    const raw = (part.geometry[field.key] ?? "").trim();
    if (raw === "") {
      return false;
    }
    const value = Number(raw);
    return Number.isFinite(value) && (field.key === "dish_depth_mm" ? value >= 0 : value > 0);
  });
}
