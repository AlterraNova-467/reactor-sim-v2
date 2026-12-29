/**
 * Pure mappers for M4-T19 result and plot payloads.
 *
 * Mappers copy fields from the API/IPC payload. They do not compute physics
 * values and they leave missing artifacts marked unavailable.
 */

import type { M4PlotView, M4ResultView } from "../api/m4ResultsClient";
import type {
  CouplingIterationHistorySeries,
  DecayHeatCurvesSeries,
  RunResultPayload,
  SafetyMarginsSeries,
  TemperatureProfilesSeries,
} from "../api/runFeedbackClient";
import type { ChartModel, ChartPoint, ChartSeries } from "./plotDataFormat";

export interface M4FlagSurface {
  accuracy_tier?: string;
  verified?: boolean;
  verified_reason?: string;
  usable_for_final_margins?: boolean;
  margin_usability_reasons?: string[];
  unvalidated_loop_solver?: boolean;
  validity_flags?: unknown[];
  flags?: unknown[];
  usable_for_final_margins_reason?: string;
  out_of_validity_range?: boolean;
}

export function surfaceM4Flags(payload: RunResultPayload): M4FlagSurface {
  return {
    accuracy_tier: payload.accuracy_tier,
    verified: payload.verified,
    verified_reason: payload.verified_reason,
    usable_for_final_margins: payload.usable_for_final_margins,
    margin_usability_reasons: payload.margin_usability_reasons,
    unvalidated_loop_solver: payload.unvalidated_loop_solver,
    validity_flags: payload.validity_flags,
    flags: payload.flags,
    usable_for_final_margins_reason: payload.usable_for_final_margins_reason,
    out_of_validity_range: payload.out_of_validity_range,
  };
}

export function mapTemperatureFields(payload: RunResultPayload): {
  available: boolean;
  fuel: unknown[];
  clad: unknown[];
  coolant: unknown[];
  structure: unknown[];
} {
  const fields = payload.temperature_fields;
  if (!payload.th_summary_available || !fields) {
    return { available: false, fuel: [], clad: [], coolant: [], structure: [] };
  }
  return {
    available: true,
    fuel: fields.fuel ?? [],
    clad: fields.clad ?? [],
    coolant: fields.coolant ?? [],
    structure: fields.structure ?? [],
  };
}

function unavailableChart(plotId: ChartModel["plotId"], title: string, reason: string | undefined): ChartModel {
  return {
    plotId,
    title,
    available: false,
    unavailableReason: reason ?? "plot data not available",
    xLabel: "",
    yLabel: "",
    xScale: "linear",
    series: [],
    annotations: [],
  };
}

function axialFuelPoints(series: TemperatureProfilesSeries): ChartPoint[] {
  const channels = series.axial_temperature_profiles;
  if (!Array.isArray(channels) || channels.length === 0) {
    return [];
  }
  const first = channels[0];
  if (!first || typeof first !== "object") {
    return [];
  }
  const profile = (first as Record<string, unknown>).profile;
  if (!Array.isArray(profile)) {
    return [];
  }
  const points: ChartPoint[] = [];
  for (const row of profile) {
    if (!row || typeof row !== "object") {
      continue;
    }
    const rec = row as Record<string, unknown>;
    if (typeof rec.z_mid_m === "number" && typeof rec.T_fuel_K === "number") {
      points.push({ x: rec.z_mid_m, y: rec.T_fuel_K });
    }
  }
  return points;
}

export function formatTemperatureProfiles(series: TemperatureProfilesSeries | undefined): ChartModel {
  const title = "Axial fuel temperature profile";
  if (!series || !series.available) {
    return unavailableChart("temperature_profiles", title, series?.reason);
  }
  const points = axialFuelPoints(series);
  if (points.length === 0) {
    return unavailableChart(
      "temperature_profiles",
      title,
      "axial_temperature_profiles has no fuel temperature points",
    );
  }
  return {
    plotId: "temperature_profiles",
    title,
    available: true,
    xLabel: series.x_label ?? "Axial position (m)",
    yLabel: series.y_label ?? "Temperature (K)",
    xScale: "linear",
    series: [{ id: "T_fuel_K", label: "Fuel temperature", kind: "line", points }],
    annotations: [],
  };
}

export function formatSafetyMargins(series: SafetyMarginsSeries | undefined): {
  available: boolean;
  reason?: string;
  mdnbr?: number;
  mcpr?: number;
  margins?: Record<string, unknown>;
  usable_for_final_margins?: boolean;
  margin_usability_reasons?: string[];
  unvalidated_loop_solver?: boolean;
  validity_flags?: unknown[];
  accuracy_tier?: string;
} {
  if (!series || !series.available) {
    return { available: false, reason: series?.reason ?? "safety margin data not available" };
  }
  const nested = series.safety_margins;
  return {
    available: true,
    mdnbr: series.mdnbr ?? (typeof nested?.mdnbr === "number" ? nested.mdnbr : undefined),
    mcpr: series.mcpr ?? (typeof nested?.mcpr === "number" ? nested.mcpr : undefined),
    margins:
      series.margins ??
      (nested?.margins && typeof nested.margins === "object"
        ? (nested.margins as Record<string, unknown>)
        : undefined),
    usable_for_final_margins: series.usable_for_final_margins,
    margin_usability_reasons: series.margin_usability_reasons,
    unvalidated_loop_solver: series.unvalidated_loop_solver,
    validity_flags: series.validity_flags,
    accuracy_tier: series.accuracy_tier,
  };
}

function decayHeatPoints(series: DecayHeatCurvesSeries): ChartPoint[] {
  const nested = series.decay_heat_curves;
  let times: unknown;
  let heats: unknown;
  if (nested && typeof nested === "object" && !Array.isArray(nested)) {
    times = (nested as Record<string, unknown>).cooling_times_s;
    heats = (nested as Record<string, unknown>).decay_heat_W;
  }
  if (!Array.isArray(times)) {
    times = series.cooling_times_s;
  }
  if (!Array.isArray(heats)) {
    heats = series.decay_heat_W;
  }
  if (!Array.isArray(times) || !Array.isArray(heats)) {
    return [];
  }
  const n = Math.min(times.length, heats.length);
  const points: ChartPoint[] = [];
  for (let i = 0; i < n; i += 1) {
    if (typeof times[i] === "number" && typeof heats[i] === "number") {
      points.push({ x: times[i] as number, y: heats[i] as number });
    }
  }
  return points;
}

export function formatDecayHeatCurves(series: DecayHeatCurvesSeries | undefined): ChartModel {
  const title = "Decay heat versus cooling time";
  if (!series || !series.available) {
    return unavailableChart("decay_heat_curves", title, series?.reason);
  }
  const points = decayHeatPoints(series);
  if (points.length === 0) {
    return unavailableChart(
      "decay_heat_curves",
      title,
      "decay heat curve arrays are not present in the job-folder artifact",
    );
  }
  const annotations = [];
  if (typeof series.cooling_time_s === "number") {
    annotations.push({
      kind: "vertical_line" as const,
      label: "Required cooling time",
      value: series.cooling_time_s,
    });
  }
  if (series.usable_for_final_margins === false) {
    annotations.push({
      kind: "note" as const,
      label: "Decay heat result is not usable for final margins",
    });
  }
  return {
    plotId: "decay_heat_curves",
    title,
    available: true,
    xLabel: series.x_label ?? "Cooling time (s)",
    yLabel: series.y_label ?? "Decay heat (W)",
    xScale: "linear",
    series: [{ id: "decay_heat_W", label: "Decay heat", kind: "line", points }],
    annotations,
  };
}

export function formatCouplingIterationHistory(
  series: CouplingIterationHistorySeries | undefined,
): ChartModel {
  const title = "Picard coupling iteration history";
  if (!series || !series.available) {
    return unavailableChart("coupling_iteration_history", title, series?.reason);
  }
  const keff = series.series && Array.isArray(series.series.keff) ? series.series.keff : undefined;
  const history = series.history;
  const points: ChartPoint[] = [];
  if (Array.isArray(keff)) {
    keff.forEach((value, idx) => {
      if (typeof value === "number") {
        points.push({ x: idx + 1, y: value });
      }
    });
  } else if (Array.isArray(history)) {
    history.forEach((row, idx) => {
      if (row && typeof row === "object" && typeof (row as Record<string, unknown>).keff === "number") {
        points.push({ x: idx + 1, y: (row as Record<string, unknown>).keff as number });
      }
    });
  }
  if (points.length === 0) {
    return unavailableChart(
      "coupling_iteration_history",
      title,
      "coupling iteration history has no k-effective series",
    );
  }
  const chartSeries: ChartSeries[] = [
    { id: "keff", label: "k-effective", kind: "line", points },
  ];
  return {
    plotId: "coupling_iteration_history",
    title,
    available: true,
    xLabel: series.x_label ?? "Picard iteration",
    yLabel: series.y_label ?? "k-effective",
    xScale: "linear",
    series: chartSeries,
    annotations: [],
  };
}

export function formatM4Plots(view: M4PlotView): Record<string, ChartModel> {
  return {
    temperature_profiles: formatTemperatureProfiles(view.temperature_profiles),
    decay_heat_curves: formatDecayHeatCurves(view.decay_heat_curves),
    coupling_iteration_history: formatCouplingIterationHistory(view.coupling_iteration_history),
  };
}

export function summarizeM4Result(view: M4ResultView): {
  flags: M4FlagSurface;
  cooling_time_s?: number;
  max_operating_mwt?: number;
  max_safe_mwt?: number;
  net_MWe?: number;
} {
  return {
    flags: {
      accuracy_tier: view.accuracy_tier,
      verified: view.verified,
      verified_reason: view.verified_reason,
      usable_for_final_margins: view.usable_for_final_margins,
      margin_usability_reasons: view.margin_usability_reasons,
      unvalidated_loop_solver: view.unvalidated_loop_solver,
      validity_flags: view.validity_flags,
    },
    cooling_time_s: view.cooling_time_s,
    max_operating_mwt: view.max_operating_mwt,
    max_safe_mwt: view.max_safe_mwt,
    net_MWe: view.net_MWe,
  };
}
