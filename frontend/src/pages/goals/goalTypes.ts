/**
 * Step 5 Design Goals model.
 *
 * Later tickets evaluate these records against backend results. This ticket
 * does not compute or estimate any value. Targets stay empty until the user
 * types them. Cited references are labels only and are never prefilled.
 */

export type GoalId =
  | "net_electric_output"
  | "thermal_efficiency"
  | "keff_target_band"
  | "fuel_enrichment_cap"
  | "neutron_spectrum"
  | "peak_fuel_temperature_margin"
  | "peak_cladding_temperature"
  | "power_peaking_f_q"
  | "power_peaking_f_dh"
  | "minimum_dnbr"
  | "minimum_mcpr"
  | "vessel_outer_diameter"
  | "core_active_height"
  | "breeding_conversion_ratio"
  | "waste_burn_rate";

export type GoalCategoryId =
  | "power_bop"
  | "neutronics"
  | "thermal_margins"
  | "geometry"
  | "transmutation";

export type GoalCondition = "gte" | "lte" | "band";

export type GoalAvailability = "available" | "locked_not_computed" | "locked_post_v2";

export interface GoalReference {
  value: number;
  display: string;
  label: "reference";
  limitId: string;
  citation: string;
  sourcePageOrTable: string;
  dateAdded: string;
}

export interface GoalDefinition {
  id: GoalId;
  category: GoalCategoryId;
  name: string;
  pickerLabel: string;
  unit: string;
  conditions: GoalCondition[];
  sourceField: string;
  sourceNote: string;
  availability: GoalAvailability;
  lockReason: string | null;
  requiresPowerPlant: boolean;
  reference: GoalReference | null;
}

export interface GoalRecord {
  id: GoalId;
  condition: GoalCondition;
  target: number | null;
  lower: number | null;
  upper: number | null;
  unit: string;
  sourceField: string;
}

export interface GoalEvaluation {
  id: GoalId;
  status: "not_evaluated";
  reason: "no_run";
  label: "not evaluated - no run";
  value: null;
}

export const GOAL_CONDITION_LABEL: Record<GoalCondition, string> = {
  gte: ">=",
  lte: "<=",
  band: "band",
};

export const NOT_EVALUATED_NO_RUN: GoalEvaluation["label"] =
  "not evaluated - no run";
