/**
 * Step 5 goal catalog.
 *
 * Authoritative source: T33_NE_GOAL_CATALOG.md (Nuclear engineer, Dec 31, 2026).
 * Picker and row labels that exist in the GP4 addable v4 design context are
 * copied from that export. Catalog-only goals use the catalog names.
 *
 * DNBR 1.30 and MCPR 1.20 are the approved LIMIT-DNBR-DEFAULT and
 * LIMIT-MCPR-DEFAULT records in data/thermal_hydraulics/approved_correlations.json
 * (parameters.limit 1.3 and 1.2). They are shown as references, never as targets.
 */

import type {
  GoalCategoryId,
  GoalCondition,
  GoalDefinition,
  GoalId,
  GoalReference,
} from "./goalTypes";

export const GOAL_CATEGORY_ORDER: GoalCategoryId[] = [
  "power_bop",
  "neutronics",
  "thermal_margins",
  "geometry",
  "transmutation",
];

export const GOAL_CATEGORY_LABEL: Record<GoalCategoryId, string> = {
  power_bop: "POWER & BOP",
  neutronics: "NEUTRONICS",
  thermal_margins: "THERMAL & MARGINS",
  geometry: "GEOMETRY",
  transmutation: "TRANSMUTATION",
};

const DNBR_REFERENCE: GoalReference = {
  value: 1.3,
  display: "1.30",
  label: "reference",
  limitId: "LIMIT-DNBR-DEFAULT",
  citation:
    "Tong (1967) W-3 95/95 limit; NRC NUREG-0800 Standard Review Plan Section 4.4; Reactor Sim v2 Builder's Instructions Rev 5 Section 2.6 (1.50 warning level)",
  sourcePageOrTable:
    "NUREG-0800 SRP Section 4.4 acceptance criteria; Rev 5 Section 2.6 CHF/DNBR/MCPR",
  dateAdded: "2026-12-21",
};

const MCPR_REFERENCE: GoalReference = {
  value: 1.2,
  display: "1.20",
  label: "reference",
  limitId: "LIMIT-MCPR-DEFAULT",
  citation:
    "NRC NUREG-0800 Standard Review Plan Section 4.4; GE BWR Technical Specifications operating limit MCPR (OLMCPR); Reactor Sim v2 Builder's Instructions Rev 5 Section 2.6 (1.30 warning level)",
  sourcePageOrTable:
    "NUREG-0800 SRP Section 4.4 acceptance criteria; Rev 5 Section 2.6 CHF/DNBR/MCPR",
  dateAdded: "2026-12-21",
};

export const GOAL_CATALOG: GoalDefinition[] = [
  {
    id: "net_electric_output",
    category: "power_bop",
    name: "Net Electric Output",
    pickerLabel: "Net Electric Output (MWe)",
    unit: "MWe",
    conditions: ["gte", "band"],
    sourceField: "net_MWe",
    sourceNote: "power_conversion_result.net_MWe",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: true,
    reference: null,
  },
  {
    id: "thermal_efficiency",
    category: "power_bop",
    name: "Thermal Efficiency",
    pickerLabel: "Thermal Efficiency (%)",
    unit: "%",
    conditions: ["gte"],
    sourceField: "thermal_efficiency_net",
    sourceNote:
      "power_conversion_result.thermal_efficiency_net stored as a fraction; multiply by 100 for %",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: true,
    reference: null,
  },
  {
    id: "keff_target_band",
    category: "neutronics",
    name: "k-eff Target Band",
    pickerLabel: "k-eff Target Band",
    unit: "dimensionless",
    conditions: ["band"],
    sourceField: "k_eff",
    sourceNote: "OpenMC k_eff and sigma_k",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "fuel_enrichment_cap",
    category: "neutronics",
    name: "Fuel Enrichment Cap",
    pickerLabel: "Fuel Enrichment Cap (wt%)",
    unit: "wt%",
    conditions: ["lte"],
    sourceField: "enrichment_wt_pct",
    sourceNote: "maximum enrichment_wt_pct over all fuel zones",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "neutron_spectrum",
    category: "neutronics",
    name: "Neutron Spectrum",
    pickerLabel: "Neutron Spectrum",
    unit: "dimensionless",
    conditions: [],
    sourceField: "neutron_spectrum",
    sourceNote: "not yet computed",
    availability: "locked_not_computed",
    lockReason: "not yet computed",
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "peak_fuel_temperature_margin",
    category: "thermal_margins",
    name: "Peak Fuel Temp Margin",
    pickerLabel: "Peak Fuel Temp Margin",
    unit: "K",
    conditions: ["gte"],
    sourceField: "compute_temperature_margin",
    sourceNote:
      "physics.thermal_hydraulics.limits.compute_temperature_margin against the cited Normal Operating limit",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "peak_cladding_temperature",
    category: "thermal_margins",
    name: "Peak Cladding Temp",
    pickerLabel: "Peak Cladding Temp",
    unit: "K",
    conditions: ["lte"],
    sourceField: "clad_temperature_K",
    sourceNote: "clad_temperature_K",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "power_peaking_f_q",
    category: "thermal_margins",
    name: "F_Q (3D pin peak)",
    pickerLabel: "F_Q (3D pin peak)",
    unit: "dimensionless",
    conditions: ["lte"],
    sourceField: "F_Q",
    sourceNote: "peaking factors F_Q",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "power_peaking_f_dh",
    category: "thermal_margins",
    name: "F_dH (radial)",
    pickerLabel: "F_dH (radial)",
    unit: "dimensionless",
    conditions: ["lte"],
    sourceField: "F_dH",
    sourceNote: "peaking factors F_dH",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "minimum_dnbr",
    category: "thermal_margins",
    name: "Minimum DNBR",
    pickerLabel: "Minimum DNBR",
    unit: "dimensionless",
    conditions: ["gte"],
    sourceField: "evaluate_dnbr_mcpr_margin",
    sourceNote: "evaluate_dnbr_mcpr_margin DNBR",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: DNBR_REFERENCE,
  },
  {
    id: "minimum_mcpr",
    category: "thermal_margins",
    name: "Minimum MCPR",
    pickerLabel: "Minimum MCPR",
    unit: "dimensionless",
    conditions: ["gte"],
    sourceField: "evaluate_dnbr_mcpr_margin",
    sourceNote: "evaluate_dnbr_mcpr_margin MCPR",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: MCPR_REFERENCE,
  },
  {
    id: "vessel_outer_diameter",
    category: "geometry",
    name: "Vessel Outer Diameter",
    pickerLabel: "Vessel Outer Diameter (m)",
    unit: "m",
    conditions: ["lte"],
    sourceField: "outer_radius_cm",
    sourceNote:
      "2 x outer_radius_cm of the pressure_vessel radial layer, converted to m",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "core_active_height",
    category: "geometry",
    name: "Core Active Height",
    pickerLabel: "Core Active Height (m)",
    unit: "m",
    conditions: ["lte", "band"],
    sourceField: "height_cm",
    sourceNote:
      "archetype height_cm, or cylinder_height_cm for pebble bed, converted to m",
    availability: "available",
    lockReason: null,
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "breeding_conversion_ratio",
    category: "transmutation",
    name: "Breeding / Conversion Ratio",
    pickerLabel: "Breeding / Conversion Ratio",
    unit: "dimensionless",
    conditions: [],
    sourceField: "breeding_conversion_ratio",
    sourceNote: "Post-v2.0",
    availability: "locked_post_v2",
    lockReason: "Post-v2.0",
    requiresPowerPlant: false,
    reference: null,
  },
  {
    id: "waste_burn_rate",
    category: "transmutation",
    name: "Waste Burn Rate",
    pickerLabel: "Waste Burn Rate",
    unit: "dimensionless",
    conditions: [],
    sourceField: "waste_burn_rate",
    sourceNote: "Post-v2.0",
    availability: "locked_post_v2",
    lockReason: "Post-v2.0",
    requiresPowerPlant: false,
    reference: null,
  },
];

export function goalById(id: GoalId): GoalDefinition {
  const found = GOAL_CATALOG.find((item) => item.id === id);
  if (!found) {
    throw new Error("Unknown goal: " + id);
  }
  return found;
}

export function defaultCondition(definition: GoalDefinition): GoalCondition {
  const first = definition.conditions[0];
  if (!first) {
    throw new Error("Goal has no allowed condition: " + definition.id);
  }
  return first;
}

export function isConditionAllowed(
  definition: GoalDefinition,
  condition: GoalCondition
): boolean {
  return definition.conditions.includes(condition);
}
