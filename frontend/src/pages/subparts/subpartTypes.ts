/**
 * Core Step 8 sub-part types. Geometry fields start empty.
 * No plant names, presets, or prefilled design values.
 */

export type SubpartKind =
  | "fuel_pellet"
  | "fuel_pin"
  | "prismatic_block"
  | "pebble"
  | "control_rod"
  | "control_drum";

export interface GeometryFieldDef {
  key: string;
  label: string;
  unit: string;
}

export interface SubpartKindDef {
  kind: SubpartKind;
  label: string;
  categoryLabel: string;
  geometryFields: GeometryFieldDef[];
  fuelIsotopics: boolean;
  absorberIsotopics: boolean;
  dishOptimizer: boolean;
  enrichmentOptimizer: boolean;
}

export const SUBPART_KINDS: SubpartKindDef[] = [
  {
    kind: "fuel_pellet",
    label: "Fuel pellet",
    categoryLabel: "Fuel",
    geometryFields: [
      { key: "outer_diameter_mm", label: "Outer Diameter", unit: "mm" },
      { key: "height_mm", label: "Height", unit: "mm" },
      { key: "dish_depth_mm", label: "Dish Depth", unit: "mm" },
    ],
    fuelIsotopics: true,
    absorberIsotopics: false,
    dishOptimizer: true,
    enrichmentOptimizer: true,
  },
  {
    kind: "fuel_pin",
    label: "Fuel pin",
    categoryLabel: "Fuel",
    geometryFields: [
      { key: "pellet_diameter_mm", label: "Pellet Diameter", unit: "mm" },
      { key: "clad_inner_diameter_mm", label: "Clad Inner Diameter", unit: "mm" },
      { key: "clad_outer_diameter_mm", label: "Clad Outer Diameter", unit: "mm" },
      { key: "height_mm", label: "Pin Height", unit: "mm" },
    ],
    fuelIsotopics: true,
    absorberIsotopics: false,
    dishOptimizer: false,
    enrichmentOptimizer: true,
  },
  {
    kind: "prismatic_block",
    label: "Prismatic block",
    categoryLabel: "Fuel",
    geometryFields: [
      { key: "across_flats_mm", label: "Across Flats", unit: "mm" },
      { key: "block_height_mm", label: "Block Height", unit: "mm" },
      { key: "fuel_hole_diameter_mm", label: "Fuel Hole Dia.", unit: "mm" },
      { key: "coolant_hole_diameter_mm", label: "Coolant Hole Dia.", unit: "mm" },
      { key: "hole_pitch_mm", label: "Hole Pitch", unit: "mm" },
    ],
    fuelIsotopics: true,
    absorberIsotopics: false,
    dishOptimizer: false,
    enrichmentOptimizer: true,
  },
  {
    kind: "pebble",
    label: "Pebble",
    categoryLabel: "Fuel",
    geometryFields: [
      { key: "pebble_diameter_mm", label: "Pebble Diameter", unit: "mm" },
      { key: "fuel_zone_diameter_mm", label: "Fuel Zone Dia.", unit: "mm" },
      { key: "triso_kernel_diameter_mm", label: "TRISO Kernel Dia.", unit: "mm" },
      { key: "particles_per_pebble", label: "Particles / Pebble", unit: "Particles" },
    ],
    fuelIsotopics: true,
    absorberIsotopics: false,
    dishOptimizer: false,
    enrichmentOptimizer: true,
  },
  {
    kind: "control_rod",
    label: "Control rod",
    categoryLabel: "Control",
    geometryFields: [
      { key: "absorber_od_mm", label: "Absorber OD", unit: "mm" },
      { key: "clad_od_mm", label: "Clad OD", unit: "mm" },
      { key: "absorber_length_mm", label: "Absorber Length", unit: "mm" },
      { key: "rod_count", label: "Number of Rods", unit: "" },
    ],
    fuelIsotopics: false,
    absorberIsotopics: true,
    dishOptimizer: false,
    enrichmentOptimizer: false,
  },
  {
    kind: "control_drum",
    label: "Control drum",
    categoryLabel: "Control",
    geometryFields: [
      { key: "drum_od_mm", label: "Drum OD", unit: "mm" },
      { key: "absorber_arc_deg", label: "Absorber Arc", unit: "deg" },
      { key: "absorber_thickness_mm", label: "Absorber Thickness", unit: "mm" },
    ],
    fuelIsotopics: false,
    absorberIsotopics: true,
    dishOptimizer: false,
    enrichmentOptimizer: false,
  },
];

export function kindDef(kind: SubpartKind): SubpartKindDef {
  const found = SUBPART_KINDS.find((item) => item.kind === kind);
  if (!found) {
    throw new Error("Unknown sub-part kind: " + kind);
  }
  return found;
}

export interface SubpartRecord {
  id: string;
  name: string;
  kind: SubpartKind;
  geometry: Record<string, string>;
  materialId: string | null;
  enrichmentWtPct: string;
  rotationAngleDeg: string;
  rotationRangeMinDeg: string;
  rotationRangeMaxDeg: string;
}

export const OPTIMIZER_UNAVAILABLE = "Not available in v2.0";

export const DESIGN_NAME_FALLBACK = "New design";
