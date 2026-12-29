/**
 * Typed M4-T19 helpers over the M3-T23 result and plot clients.
 *
 * These helpers carry job-folder TH, decay heat, MWt and power-conversion
 * payloads only. The M5 pages and viewer layout are not built here.
 */

import {
  fetchRunPlotData,
  fetchRunResult,
  type CouplingIterationHistorySeries,
  type DecayHeatCurvesSeries,
  type FeedbackClientOptions,
  type PlotDataPayload,
  type RunResultPayload,
  type SafetyMarginsSeries,
  type TemperatureProfilesSeries,
} from "./runFeedbackClient";

export interface M4ResultView {
  run_id: string;
  status: string;
  accuracy_tier?: string;
  verified?: boolean;
  verified_reason?: string;
  th_summary_available: boolean;
  th_summary?: Record<string, unknown>;
  temperature_fields?: RunResultPayload["temperature_fields"];
  usable_for_final_margins?: boolean;
  margin_usability_reasons?: string[];
  unvalidated_loop_solver?: boolean;
  validity_flags?: unknown[];
  decay_heat_available: boolean;
  decay_heat?: Record<string, unknown>;
  cooling_time_s?: number;
  mwt_bounds_available: boolean;
  mwt_bounds?: Record<string, unknown>;
  max_operating_mwt?: number;
  max_safe_mwt?: number;
  power_conversion_available: boolean;
  power_conversion?: Record<string, unknown>;
  net_MWe?: number;
  gross_MWe?: number;
}

export interface M4PlotView {
  run_id: string;
  status: string;
  temperature_profiles?: TemperatureProfilesSeries;
  safety_margins?: SafetyMarginsSeries;
  decay_heat_curves?: DecayHeatCurvesSeries;
  coupling_iteration_history?: CouplingIterationHistorySeries;
}

export function m4ResultViewFromPayload(payload: RunResultPayload): M4ResultView {
  return {
    run_id: payload.run_id,
    status: payload.status,
    accuracy_tier: payload.accuracy_tier,
    verified: payload.verified,
    verified_reason: payload.verified_reason,
    th_summary_available: payload.th_summary_available,
    th_summary: payload.th_summary,
    temperature_fields: payload.temperature_fields,
    usable_for_final_margins: payload.usable_for_final_margins,
    margin_usability_reasons: payload.margin_usability_reasons,
    unvalidated_loop_solver: payload.unvalidated_loop_solver,
    validity_flags: payload.validity_flags,
    decay_heat_available: payload.decay_heat_available,
    decay_heat: payload.decay_heat,
    cooling_time_s: payload.cooling_time_s,
    mwt_bounds_available: payload.mwt_bounds_available,
    mwt_bounds: payload.mwt_bounds,
    max_operating_mwt: payload.max_operating_mwt,
    max_safe_mwt: payload.max_safe_mwt,
    power_conversion_available: payload.power_conversion_available,
    power_conversion: payload.power_conversion,
    net_MWe: payload.net_MWe,
    gross_MWe: payload.gross_MWe,
  };
}

export function m4PlotViewFromPayload(payload: PlotDataPayload): M4PlotView {
  return {
    run_id: payload.run_id,
    status: payload.status,
    temperature_profiles: payload.plots.temperature_profiles,
    safety_margins: payload.plots.safety_margins,
    decay_heat_curves: payload.plots.decay_heat_curves,
    coupling_iteration_history: payload.plots.coupling_iteration_history,
  };
}

export async function fetchM4RunResult(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<M4ResultView> {
  const payload = await fetchRunResult(runId, options);
  return m4ResultViewFromPayload(payload);
}

export async function fetchM4RunPlotData(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<M4PlotView> {
  const payload = await fetchRunPlotData(runId, undefined, options);
  return m4PlotViewFromPayload(payload);
}

export async function fetchTemperatureProfilePlot(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<TemperatureProfilesSeries | undefined> {
  const payload = await fetchRunPlotData(runId, "temperature_profiles", options);
  return payload.plots.temperature_profiles;
}

export async function fetchSafetyMarginPlot(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<SafetyMarginsSeries | undefined> {
  const payload = await fetchRunPlotData(runId, "safety_margins", options);
  return payload.plots.safety_margins;
}

export async function fetchDecayHeatCurvePlot(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<DecayHeatCurvesSeries | undefined> {
  const payload = await fetchRunPlotData(runId, "decay_heat_curves", options);
  return payload.plots.decay_heat_curves;
}
