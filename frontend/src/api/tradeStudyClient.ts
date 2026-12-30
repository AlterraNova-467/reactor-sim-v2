/**
 * Typed trade-study client (M5-T01): preset listing, Pareto computation, and
 * sweep validation, execution, cancellation, and result retrieval.
 *
 * These helpers carry trade-study payloads only. The M5 pages and viewer layout
 * are not built here.
 */

import { DEFAULT_LOCALHOST_API_BASE, isTauriRuntime } from "../backendClient";

export type TradeStudyTransport = "auto" | "tauri-ipc" | "http-localhost";

export type TradeStudyErrorCode =
  | "invalid_request"
  | "invalid_study_id"
  | "study_not_found"
  | "result_not_ready"
  | "preset_disabled"
  | "python_failure"
  | "io_failure"
  | "transport_error";

export interface TradeStudyClientOptions {
  apiBase?: string;
  transport?: TradeStudyTransport;
  fetchImpl?: typeof fetch;
}

export interface TradeStudyPreset {
  preset_id: string;
  title?: string;
  enabled: boolean;
  status: "enabled" | "disabled" | string;
  reason?: string;
  dimensionality: string;
  axes: Array<Record<string, unknown>>;
  metrics: unknown[];
  required_solvers?: string[];
  live_evaluation?: boolean;
  surrogate_used?: boolean;
}

export interface TradeStudyPresetList {
  presets: TradeStudyPreset[];
  preset_count: number;
  enabled_count: number;
  disabled_count: number;
}

export interface ParetoObjective {
  metric: string;
  direction: "maximize" | "minimize";
}

export interface ParetoPointFlag {
  point_index: number;
  is_pareto_optimal: boolean;
  pareto_excluded: boolean;
  pareto_exclusion_reason?: string;
}

export interface ParetoResult {
  objectives: ParetoObjective[];
  frontier_indices: number[];
  frontier_count: number;
  eligible_count: number;
  excluded_points: Array<{ point_index: number; reason: string }>;
  points: ParetoPointFlag[];
  tie_breaking: string;
  frontier_index_order: string;
  failed_point_policy: string;
}

export interface TradeStudyRunRequest {
  study_id?: string;
  request: Record<string, unknown>;
}

export interface TradeStudyStatus {
  study_id: string;
  status: string;
  result_available: boolean;
  error?: string;
  error_code?: string;
}

export interface TradeStudyPoint {
  point_index: number;
  inputs: Record<string, number>;
  status: string;
  metrics: Record<string, { value: number; unit: string; sigma?: number }>;
  accuracy_tier: string;
  verified_reason: string;
  provenance: Record<string, unknown>;
  is_pareto_optimal: boolean;
  error?: string;
  error_code?: string;
  usable_for_final_margins?: boolean;
  not_usable_for_final_margins?: boolean | string;
}

export interface TradeStudyResult {
  schema_version: string;
  study_id: string;
  created_utc: string;
  status: string;
  canceled: boolean;
  dimensionality: string;
  points: TradeStudyPoint[];
  point_count: number;
  completed_count: number;
  failed_count: number;
  cancelled_count: number;
  live_evaluation: boolean;
  surrogate_used: boolean;
  interpolation_used: boolean;
  pareto?: {
    frontier_indices: number[];
    frontier_count: number;
    eligible_count: number;
    excluded_points: Array<{ point_index: number; reason: string }>;
  };
}

export class TradeStudyError extends Error {
  readonly code: TradeStudyErrorCode;
  readonly httpStatus: number | null;
  readonly studyId: string | null;

  constructor(
    message: string,
    code: TradeStudyErrorCode,
    httpStatus: number | null,
    studyId: string | null,
  ) {
    super(message);
    this.name = "TradeStudyError";
    this.code = code;
    this.httpStatus = httpStatus;
    this.studyId = studyId;
  }

  get disabledPreset(): boolean {
    return this.code === "preset_disabled";
  }
}

type IpcInvoke = <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;

async function loadInvoke(): Promise<IpcInvoke> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke as IpcInvoke;
}

function encodeId(value: string): string {
  return encodeURIComponent(value);
}

function parseErrorBody(
  body: unknown,
  httpStatus: number | null,
  studyId: string | null,
): TradeStudyError {
  let message = "trade-study request failed";
  let code: TradeStudyErrorCode = "transport_error";
  let id = studyId;
  if (typeof body === "string") {
    try {
      return parseErrorBody(JSON.parse(body), httpStatus, studyId);
    } catch {
      message = body;
    }
  } else if (body && typeof body === "object") {
    const obj = body as Record<string, unknown>;
    if (typeof obj.error === "string") {
      message = obj.error;
    }
    if (typeof obj.error_code === "string") {
      code = obj.error_code as TradeStudyErrorCode;
    }
    if (typeof obj.study_id === "string") {
      id = obj.study_id;
    }
  }
  return new TradeStudyError(message, code, httpStatus, id);
}

async function httpJson<T>(
  path: string,
  options: TradeStudyClientOptions,
  init: RequestInit,
  studyId: string | null,
): Promise<T> {
  const base = options.apiBase ?? DEFAULT_LOCALHOST_API_BASE;
  const fetchImpl = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await fetchImpl(base + path, init);
  } catch (err) {
    const reason = err instanceof Error ? err.message : "connection failed";
    throw new TradeStudyError(reason, "transport_error", null, studyId);
  }
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text.length > 0 ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!response.ok) {
    throw parseErrorBody(body, response.status, studyId);
  }
  return body as T;
}

async function ipcCall<T>(
  cmd: string,
  args: Record<string, unknown>,
  studyId: string | null,
): Promise<T> {
  const invoke = await loadInvoke();
  try {
    return await invoke<T>(cmd, args);
  } catch (err) {
    throw parseErrorBody(err, null, studyId);
  }
}

function useIpc(options: TradeStudyClientOptions): boolean {
  const transport = options.transport ?? "auto";
  if (transport === "tauri-ipc") {
    return true;
  }
  if (transport === "http-localhost") {
    return false;
  }
  return isTauriRuntime();
}

export async function listTradeStudyPresets(
  options: TradeStudyClientOptions = {},
): Promise<TradeStudyPresetList> {
  if (useIpc(options)) {
    return ipcCall<TradeStudyPresetList>("list_trade_study_presets", {}, null);
  }
  return httpJson<TradeStudyPresetList>(
    "/api/v1/trade-studies/presets",
    options,
    { method: "GET", headers: { Accept: "application/json" } },
    null,
  );
}

export async function computeTradeStudyPareto(
  points: Array<Record<string, unknown>>,
  objectives: ParetoObjective[],
  options: TradeStudyClientOptions = {},
): Promise<ParetoResult> {
  if (useIpc(options)) {
    return ipcCall<ParetoResult>(
      "compute_trade_study_pareto",
      { points, objectives },
      null,
    );
  }
  return httpJson<ParetoResult>(
    "/api/v1/trade-studies/pareto",
    options,
    {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ points, objectives }),
    },
    null,
  );
}

export async function validateTradeStudy(
  request: Record<string, unknown>,
  options: TradeStudyClientOptions = {},
): Promise<Record<string, unknown>> {
  if (useIpc(options)) {
    return ipcCall<Record<string, unknown>>("validate_trade_study", { request }, null);
  }
  return httpJson<Record<string, unknown>>(
    "/api/v1/trade-studies/validate",
    options,
    {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify(request),
    },
    null,
  );
}

export async function runTradeStudy(
  payload: TradeStudyRunRequest,
  options: TradeStudyClientOptions = {},
): Promise<TradeStudyStatus> {
  if (useIpc(options)) {
    return ipcCall<TradeStudyStatus>(
      "run_trade_study",
      { request: payload.request, studyId: payload.study_id },
      payload.study_id ?? null,
    );
  }
  return httpJson<TradeStudyStatus>(
    "/api/v1/trade-studies/run",
    options,
    {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    payload.study_id ?? null,
  );
}

export async function getTradeStudyStatus(
  studyId: string,
  options: TradeStudyClientOptions = {},
): Promise<TradeStudyStatus> {
  if (useIpc(options)) {
    return ipcCall<TradeStudyStatus>("get_trade_study", { studyId }, studyId);
  }
  return httpJson<TradeStudyStatus>(
    "/api/v1/trade-studies/" + encodeId(studyId),
    options,
    { method: "GET", headers: { Accept: "application/json" } },
    studyId,
  );
}

export async function getTradeStudyResult(
  studyId: string,
  options: TradeStudyClientOptions = {},
): Promise<TradeStudyResult> {
  if (useIpc(options)) {
    return ipcCall<TradeStudyResult>("get_trade_study_result", { studyId }, studyId);
  }
  return httpJson<TradeStudyResult>(
    "/api/v1/trade-studies/" + encodeId(studyId) + "/result",
    options,
    { method: "GET", headers: { Accept: "application/json" } },
    studyId,
  );
}

export async function cancelTradeStudy(
  studyId: string,
  options: TradeStudyClientOptions = {},
): Promise<{ study_id: string; cancel_requested: boolean }> {
  if (useIpc(options)) {
    return ipcCall("cancel_trade_study", { studyId }, studyId);
  }
  return httpJson(
    "/api/v1/trade-studies/" + encodeId(studyId) + "/cancel",
    options,
    { method: "POST", headers: { Accept: "application/json" } },
    studyId,
  );
}
