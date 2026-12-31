/**
 * Typed clients for live run feedback (M3-T23, M4-T19): progress, structured
 * events, result payloads and plot data, over the localhost API or Tauri IPC.
 *
 * Result payloads include M4 th_summary, temperature fields, decay heat,
 * cooling time, MWt bounds and net MWe when those job-folder artifacts exist.
 * These clients carry data only; the M5 pages and viewer layout are not built here.
 */

import { DEFAULT_LOCALHOST_API_BASE, isTauriRuntime } from "../backendClient";

export type RunStatus =
  | "queued"
  | "running"
  | "paused"
  | "completed"
  | "failed"
  | "cancelled";

export type PlotId =
  | "keff_by_batch"
  | "shannon_entropy_by_batch"
  | "power_profiles"
  | "flux_spectrum"
  | "control_worth_curves"
  | "temperature_profiles"
  | "safety_margins"
  | "decay_heat_curves"
  | "coupling_iteration_history";

export const PLOT_IDS: readonly PlotId[] = [
  "keff_by_batch",
  "shannon_entropy_by_batch",
  "power_profiles",
  "flux_spectrum",
  "control_worth_curves",
  "temperature_profiles",
  "safety_margins",
  "decay_heat_curves",
  "coupling_iteration_history",
];

export interface KeffReading {
  value: number;
  std_dev?: number;
  kind: "cumulative_mean" | "generation" | "final_mean" | string;
  estimator?: string;
  batch?: number;
}

export interface ProgressMessage {
  ts_utc: string;
  stage: string;
  message: Record<string, unknown>;
}

export interface HardwareUsage {
  cpu_percent?: number;
  cpu_usage_percent?: number;
  memory_rss_mb?: number;
  ram_used_mb?: number;
  memory_percent?: number;
  gpu_percent?: number;
  gpu_memory_mb?: number;
  threads?: number;
  [key: string]: unknown;
}

export interface RunProgress {
  run_id: string;
  status: RunStatus | string;
  source: "events.jsonl" | string;
  event_count: number;
  cancelled: boolean;
  results_discarded: boolean;
  current_stage?: string;
  progress_pct?: number;
  elapsed_s?: number;
  eta_s?: number;
  current_batch?: number;
  total_batches?: number;
  current_k_eff?: KeffReading;
  hardware_usage?: HardwareUsage;
  queue_position?: number;
  warnings: ProgressMessage[];
  errors: ProgressMessage[];
  first_event_ts_utc?: string;
  last_event_ts_utc?: string;
}

export interface WorkerEventRecord {
  ts_utc: string;
  run_id: string;
  event_type:
    | "stage_start"
    | "batch_update"
    | "entropy_update"
    | "heartbeat"
    | "warning"
    | "checkpoint"
    | "complete"
    | "error";
  stage: string;
  progress_pct: number;
  payload: Record<string, unknown>;
}

export interface EventsSnapshot {
  run_id: string;
  source: string;
  event_count: number;
  after: number;
  events: WorkerEventRecord[];
}

export interface KeffDisplayData {
  k_eff: number;
  sigma_k: number;
  six_sigma_k: number;
  display: string;
}

export interface RunResultPayload {
  run_id: string;
  status: RunStatus | string;
  verified?: boolean;
  verified_reason?: string;
  accuracy_tier?: "screening" | "verification" | string;
  failure_reason?: string;
  k_eff_display?: KeffDisplayData;
  peaking_factors?: Record<string, unknown>;
  shannon_entropy?: { per_batch: number[]; source_converged: boolean };
  provenance?: Record<string, unknown>;
  embedded_provenance?: Record<string, unknown>;
  result_summary?: Record<string, unknown>;
  tally_summary_available: boolean;
  tally_uncertainty_thresholds?: Record<string, unknown>;
  tally_warnings?: unknown[];
  peaking_margin_usability?: {
    usable_for_final_margins: boolean;
    margin_usability_reason: string;
  };
  warnings: { ts_utc: string; stage: string; payload: Record<string, unknown> }[];
  multi_run_results?: Record<string, Record<string, unknown>>;
  th_summary_available: boolean;
  th_summary?: Record<string, unknown>;
  th_summary_source?: string;
  temperature_fields?: {
    fuel?: unknown[];
    clad?: unknown[];
    coolant?: unknown[];
    structure?: unknown[];
  };
  usable_for_final_margins?: boolean;
  margin_usability_reasons?: string[];
  unvalidated_loop_solver?: boolean;
  validity_flags?: unknown[];
  flags?: unknown[];
  usable_for_final_margins_reason?: string;
  out_of_validity_range?: boolean;
  mdnbr?: number;
  mcpr?: number;
  margins?: Record<string, unknown>;
  safety_margins?: Record<string, unknown>;
  coupling_summary_available?: boolean;
  coupling_summary?: Record<string, unknown>;
  decay_heat_available: boolean;
  decay_heat?: Record<string, unknown>;
  decay_heat_source?: string;
  decay_heat_flags?: unknown[];
  decay_heat_usable_for_final_margins?: boolean;
  cooling_time_s?: number;
  mwt_bounds_available: boolean;
  mwt_bounds?: Record<string, unknown>;
  mwt_bounds_source?: string;
  max_operating?: Record<string, unknown>;
  max_safe?: Record<string, unknown>;
  max_operating_mwt?: number;
  max_safe_mwt?: number;
  coupling_mode?: string;
  max_operating_usable_for_final_margins?: boolean;
  max_safe_usable_for_final_margins?: boolean;
  max_operating_data_gaps?: unknown[];
  max_safe_data_gaps?: unknown[];
  power_conversion_available: boolean;
  power_conversion?: Record<string, unknown>;
  power_conversion_source?: string;
  net_MWe?: number;
  gross_MWe?: number;
  thermal_efficiency_net?: number;
  thermodynamic_cycle?: string;
  working_fluid?: string;
  power_conversion_usable_for_final_margins?: boolean;
  power_conversion_flags?: unknown[];
}

export interface PlotSeriesBase {
  available: boolean;
  reason?: string;
  source?: string;
  x_label?: string;
  y_label?: string;
  export_formats?: string[];
}

export interface KeffByBatchPoint {
  batch: number;
  k_generation?: number;
  keff_mean?: number;
  keff_std_dev?: number;
}

export interface KeffByBatchSeries extends PlotSeriesBase {
  inactive_batches?: number;
  points?: KeffByBatchPoint[];
}

export interface ShannonEntropySeries extends PlotSeriesBase {
  batches?: number[];
  entropy_float64?: number[];
  inactive_end_batch?: number;
  source_converged?: boolean;
  unconverged_source?: boolean;
  criterion_id?: string;
  live?: boolean;
}

export interface RadialProfileData {
  unit?: string;
  r_center_cm: number[];
  r_inner_cm: number[];
  r_outer_cm: number[];
  mean_bin_power: number[];
  std_dev: number[];
  relative_power: number[];
  relative_std_dev: number[];
}

export interface AxialProfileData {
  unit?: string;
  z_centers_cm: number[];
  power?: number[];
  std_dev?: number[];
  relative_power?: number[];
  relative_std_dev?: number[];
  linear_power?: number[];
}

export interface PowerProfilesSeries extends PlotSeriesBase {
  radial?: RadialProfileData;
  axial?: AxialProfileData;
  hot_pin_axial_lhgr?: Record<string, unknown>;
}

export interface FluxSpectrumSeries extends PlotSeriesBase {
  group_structure_name?: string;
  group_count?: number;
  energy_edges_eV?: number[];
  energy_midpoints_eV?: number[];
  flux?: number[];
  flux_std_dev?: number[];
  flux_per_unit_lethargy?: number[];
  flux_per_unit_lethargy_std_dev?: number[];
}

export interface WorthPoint {
  x: number;
  y: number;
  sigma_y: number;
  y_pcm?: number;
  sigma_y_pcm?: number;
  k_eff?: number;
  sigma_k_eff?: number;
}

export interface ControlWorthCurve {
  curve_id: string;
  scope?: string;
  x_axis: { field: string; unit: string; label: string };
  integral_worth: { y_label: string; points: WorthPoint[] };
  differential_worth: { y_label: string; points: WorthPoint[] };
}

export interface ControlWorthSeries extends PlotSeriesBase {
  parent_job_id?: string;
  accuracy_tier?: string;
  curves?: ControlWorthCurve[];
  k_range_bar?: {
    k_eff_aro: number;
    sigma_k_eff_aro?: number;
    k_eff_ari: number;
    sigma_k_eff_ari?: number;
    k_low: number;
    k_high: number;
    criticality_bracketed: boolean;
  };
  shutdown_margin?: Record<string, unknown>;
}

export interface TemperatureProfilesSeries extends PlotSeriesBase {
  axial_temperature_profiles?: unknown[];
  radial_temperature_profiles?: unknown[];
  radial_conduction_profiles?: unknown[];
}

export interface SafetyMarginsSeries extends PlotSeriesBase {
  safety_margins?: Record<string, unknown>;
  mdnbr?: number;
  mcpr?: number;
  margins?: Record<string, unknown>;
  accuracy_tier?: string;
  usable_for_final_margins?: boolean;
  margin_usability_reasons?: string[];
  unvalidated_loop_solver?: boolean;
  validity_flags?: unknown[];
}

export interface DecayHeatCurvesSeries extends PlotSeriesBase {
  decay_heat_curves?: Record<string, unknown> | unknown[];
  curves?: unknown[];
  cooling_times_s?: number[];
  decay_heat_W?: number[];
  cooling_time_s?: number;
  usable_for_final_margins?: boolean;
  flags?: unknown[];
}

export interface CouplingIterationHistorySeries extends PlotSeriesBase {
  history?: unknown[];
  series?: Record<string, unknown>;
}

export interface PlotDataPayload {
  run_id: string;
  status: RunStatus | string;
  export_formats: string[];
  plots: {
    keff_by_batch?: KeffByBatchSeries;
    shannon_entropy_by_batch?: ShannonEntropySeries;
    power_profiles?: PowerProfilesSeries;
    flux_spectrum?: FluxSpectrumSeries;
    control_worth_curves?: ControlWorthSeries;
    temperature_profiles?: TemperatureProfilesSeries;
    safety_margins?: SafetyMarginsSeries;
    decay_heat_curves?: DecayHeatCurvesSeries;
    coupling_iteration_history?: CouplingIterationHistorySeries;
  };
}

export type FeedbackErrorCode =
  | "run_not_found"
  | "run_cancelled"
  | "result_not_ready"
  | "invalid_request"
  | "read_failure"
  | "transport_error";

export class RunFeedbackError extends Error {
  readonly code: FeedbackErrorCode;
  readonly httpStatus: number | null;
  readonly runId: string;
  readonly status: string | null;

  constructor(
    message: string,
    code: FeedbackErrorCode,
    runId: string,
    httpStatus: number | null,
    status: string | null,
  ) {
    super(message);
    this.name = "RunFeedbackError";
    this.code = code;
    this.runId = runId;
    this.httpStatus = httpStatus;
    this.status = status;
  }

  get cancelled(): boolean {
    return this.code === "run_cancelled";
  }
}

export type FeedbackTransport = "auto" | "tauri-ipc" | "http-localhost";

export interface FeedbackClientOptions {
  apiBase?: string;
  transport?: FeedbackTransport;
  fetchImpl?: typeof fetch;
}

type IpcInvoke = <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;

async function loadInvoke(): Promise<IpcInvoke> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke as IpcInvoke;
}

function encodeRunId(runId: string): string {
  return encodeURIComponent(runId);
}

function parseErrorBody(
  body: unknown,
  runId: string,
  httpStatus: number | null,
): RunFeedbackError {
  let message = "run feedback request failed";
  let code: FeedbackErrorCode = "transport_error";
  let status: string | null = null;
  if (typeof body === "string") {
    try {
      return parseErrorBody(JSON.parse(body), runId, httpStatus);
    } catch {
      message = body;
    }
  } else if (body && typeof body === "object") {
    const obj = body as Record<string, unknown>;
    if (typeof obj.error === "string") {
      message = obj.error;
    }
    if (typeof obj.error_code === "string") {
      code = obj.error_code as FeedbackErrorCode;
    }
    if (typeof obj.status === "string") {
      status = obj.status;
    }
  }
  return new RunFeedbackError(message, code, runId, httpStatus, status);
}

async function httpGet<T>(
  path: string,
  runId: string,
  options: FeedbackClientOptions,
): Promise<T> {
  const base = options.apiBase ?? DEFAULT_LOCALHOST_API_BASE;
  const fetchImpl = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await fetchImpl(base + path, {
      method: "GET",
      headers: { Accept: "application/json" },
    });
  } catch (err) {
    const reason = err instanceof Error ? err.message : "connection failed";
    throw new RunFeedbackError(reason, "transport_error", runId, null, null);
  }
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text.length > 0 ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!response.ok) {
    throw parseErrorBody(body, runId, response.status);
  }
  return body as T;
}

async function ipcCall<T>(
  cmd: string,
  args: Record<string, unknown>,
  runId: string,
): Promise<T> {
  const invoke = await loadInvoke();
  try {
    return await invoke<T>(cmd, args);
  } catch (err) {
    throw parseErrorBody(err, runId, null);
  }
}

function useIpc(options: FeedbackClientOptions): boolean {
  const transport = options.transport ?? "auto";
  if (transport === "tauri-ipc") {
    return true;
  }
  if (transport === "http-localhost") {
    return false;
  }
  return isTauriRuntime();
}

export async function fetchRunProgress(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<RunProgress> {
  if (useIpc(options)) {
    return ipcCall<RunProgress>("get_run_progress", { runId }, runId);
  }
  return httpGet<RunProgress>("/api/v1/runs/" + encodeRunId(runId) + "/progress", runId, options);
}

export async function fetchRunEvents(
  runId: string,
  after = 0,
  options: FeedbackClientOptions = {},
): Promise<EventsSnapshot> {
  if (useIpc(options)) {
    return ipcCall<EventsSnapshot>("get_run_events", { runId, after }, runId);
  }
  return httpGet<EventsSnapshot>(
    "/api/v1/runs/" + encodeRunId(runId) + "/events/snapshot?after=" + String(after),
    runId,
    options,
  );
}

export async function fetchRunResult(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<RunResultPayload> {
  if (useIpc(options)) {
    return ipcCall<RunResultPayload>("get_run_result", { runId }, runId);
  }
  return httpGet<RunResultPayload>("/api/v1/runs/" + encodeRunId(runId) + "/result", runId, options);
}

export async function fetchRunPlotData(
  runId: string,
  plotId?: PlotId,
  options: FeedbackClientOptions = {},
): Promise<PlotDataPayload> {
  if (useIpc(options)) {
    return ipcCall<PlotDataPayload>(
      "get_run_plot_data",
      plotId ? { runId, plotId } : { runId },
      runId,
    );
  }
  const suffix = plotId ? "/plots/" + encodeURIComponent(plotId) : "/plots";
  return httpGet<PlotDataPayload>("/api/v1/runs/" + encodeRunId(runId) + suffix, runId, options);
}

/** WebSocket URL of the structured events stream for a run. */
export function runEventsStreamUrl(
  runId: string,
  apiBase: string = DEFAULT_LOCALHOST_API_BASE,
): string {
  const wsBase = apiBase.replace(/^http/, "ws");
  return wsBase + "/api/v1/runs/" + encodeRunId(runId) + "/events";
}
