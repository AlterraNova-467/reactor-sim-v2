/**
 * Run Setup transport for endpoints that already exist on main.
 * Start uses POST /api/v1/runs. Pause, resume, cancel, progress, result,
 * plots, disk space, and active-run listing use the documented HTTP or IPC
 * commands. No new backend is added here.
 */

import { DEFAULT_LOCALHOST_API_BASE, isTauriRuntime } from "../../backendClient";
import {
  fetchRunPlotData,
  fetchRunProgress,
  fetchRunResult,
  type FeedbackClientOptions,
  type PlotDataPayload,
  type RunProgress,
  type RunResultPayload,
} from "../../api/runFeedbackClient";

export interface RunRecordPayload {
  run_id: string;
  mode: string;
  status: string;
  interrupted?: boolean;
  failure_reason?: string | null;
  created_at_utc?: string;
  updated_at_utc?: string;
  job_dir?: string;
  events_path?: string;
  input_design_sha256?: string;
  exit_code?: number | null;
  error?: string | null;
}

export class RunControlError extends Error {
  readonly httpStatus: number | null;

  constructor(message: string, httpStatus: number | null) {
    super(message);
    this.name = "RunControlError";
    this.httpStatus = httpStatus;
  }
}

export interface RunControlClientOptions {
  apiBase?: string;
  fetchImpl?: typeof fetch;
}

type IpcInvoke = <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;

async function loadInvoke(): Promise<IpcInvoke> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke as IpcInvoke;
}

function parseError(body: unknown, httpStatus: number | null): RunControlError {
  if (typeof body === "string") {
    try {
      return parseError(JSON.parse(body), httpStatus);
    } catch {
      return new RunControlError(body, httpStatus);
    }
  }
  if (body && typeof body === "object") {
    const obj = body as Record<string, unknown>;
    if (typeof obj.error === "string") {
      return new RunControlError(obj.error, httpStatus);
    }
  }
  return new RunControlError("run control request failed", httpStatus);
}

async function httpJson<T>(
  path: string,
  options: RunControlClientOptions,
  init: RequestInit
): Promise<T> {
  const base = options.apiBase ?? DEFAULT_LOCALHOST_API_BASE;
  const fetchImpl = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await fetchImpl(base + path, init);
  } catch (err) {
    const reason = err instanceof Error ? err.message : "connection failed";
    throw new RunControlError(reason, null);
  }
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text.length > 0 ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!response.ok) {
    throw parseError(body, response.status);
  }
  return body as T;
}

async function ipcCall<T>(cmd: string, args: Record<string, unknown>): Promise<T> {
  const invoke = await loadInvoke();
  try {
    return await invoke<T>(cmd, args);
  } catch (err) {
    throw parseError(err, null);
  }
}

function feedbackOptions(options: RunControlClientOptions): FeedbackClientOptions {
  return {
    apiBase: options.apiBase,
    fetchImpl: options.fetchImpl,
    transport: isTauriRuntime() ? "auto" : "http-localhost",
  };
}

export interface EigenvalueRunConfigPayload {
  particles?: number;
  inactive?: number;
  batches?: number;
  seed?: number;
}

export interface StartEigenvalueRequest {
  quality: "quick" | "standard" | "high" | "custom";
  input_design: Record<string, unknown>;
  run_config?: EigenvalueRunConfigPayload;
}

export async function readRunRecord(
  runId: string,
  options: RunControlClientOptions = {}
): Promise<RunRecordPayload> {
  if (isTauriRuntime()) {
    return ipcCall<RunRecordPayload>("get_run_status", { runId });
  }
  return httpJson<RunRecordPayload>(
    "/api/v1/runs/" + encodeURIComponent(runId),
    options,
    { method: "GET", headers: { Accept: "application/json" } }
  );
}

export async function startProbe(
  options: RunControlClientOptions = {}
): Promise<RunRecordPayload> {
  return httpJson<RunRecordPayload>("/api/v1/runs", options, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ mode: "probe" }),
  });
}

export async function startEigenvalueRun(
  request: StartEigenvalueRequest,
  options: RunControlClientOptions = {}
): Promise<RunRecordPayload> {
  const body = {
    mode: "eigenvalue",
    quality: request.quality,
    input_design: request.input_design,
    ...(request.run_config ? { run_config: request.run_config } : {}),
  };
  if (isTauriRuntime()) {
    return ipcCall<RunRecordPayload>("start_run", {
      mode: "eigenvalue",
      quality: request.quality,
      inputDesign: request.input_design,
      runConfig: request.run_config ?? null,
    });
  }
  return httpJson<RunRecordPayload>("/api/v1/runs", options, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function pauseRun(
  runId: string,
  options: RunControlClientOptions = {}
): Promise<RunRecordPayload> {
  if (isTauriRuntime()) {
    return ipcCall<RunRecordPayload>("pause_run", { runId });
  }
  return httpJson<RunRecordPayload>(
    "/api/v1/runs/" + encodeURIComponent(runId) + "/pause",
    options,
    { method: "POST", headers: { Accept: "application/json" } }
  );
}

export async function resumeRun(
  runId: string,
  options: RunControlClientOptions = {}
): Promise<RunRecordPayload> {
  if (isTauriRuntime()) {
    return ipcCall<RunRecordPayload>("resume_run", { runId });
  }
  return httpJson<RunRecordPayload>(
    "/api/v1/runs/" + encodeURIComponent(runId) + "/resume",
    options,
    { method: "POST", headers: { Accept: "application/json" } }
  );
}

export async function cancelRun(
  runId: string,
  options: RunControlClientOptions = {}
): Promise<RunRecordPayload> {
  if (isTauriRuntime()) {
    return ipcCall<RunRecordPayload>("cancel_run", { runId });
  }
  return httpJson<RunRecordPayload>(
    "/api/v1/runs/" + encodeURIComponent(runId) + "/cancel",
    options,
    { method: "POST", headers: { Accept: "application/json" } }
  );
}

export async function readRunProgress(
  runId: string,
  options: RunControlClientOptions = {}
): Promise<RunProgress> {
  return fetchRunProgress(runId, feedbackOptions(options));
}

export async function readRunResult(
  runId: string,
  options: RunControlClientOptions = {}
): Promise<RunResultPayload> {
  return fetchRunResult(runId, feedbackOptions(options));
}

export async function readRunPlots(
  runId: string,
  options: RunControlClientOptions = {}
): Promise<PlotDataPayload> {
  return fetchRunPlotData(runId, undefined, feedbackOptions(options));
}

export async function listActiveRunIds(
  options: RunControlClientOptions = {}
): Promise<string[]> {
  if (isTauriRuntime()) {
    return ipcCall<string[]>("get_active_runs", {});
  }
  void options;
  return [];
}
