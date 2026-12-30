/**
 * Typed publish-bundle export client (M5-T03).
 *
 * These helpers carry export payloads only. The M5 pages and viewer layout
 * are not built here. PDF export is deferred to Later.
 */

import { DEFAULT_LOCALHOST_API_BASE, isTauriRuntime } from "../backendClient";

export type PublishExportTransport = "auto" | "tauri-ipc" | "http-localhost";

export type PublishExportFormat = "directory" | "zip" | "both";

export type PublishExportErrorCode =
  | "invalid_request"
  | "invalid_run_id"
  | "path_traversal"
  | "invalid_plot_extension"
  | "pdf_export_deferred"
  | "run_not_found"
  | "run_cancelled"
  | "run_failed"
  | "run_running"
  | "run_paused"
  | "run_incomplete"
  | "io_failure"
  | "transport_error";

export interface PublishExportClientOptions {
  apiBase?: string;
  transport?: PublishExportTransport;
  fetchImpl?: typeof fetch;
}

export interface PublishExportRequest {
  output_path: string;
  format?: PublishExportFormat;
  plots?: string[];
}

export interface PublishExportResult {
  run_id: string;
  status: string;
  schema_version: string;
  bundle_dir: string;
  manifest_path: string;
  file_count: number;
  pdf_export: string;
  format: string;
  zip_path?: string;
  zip_sha256?: string;
  zip_bytes?: number;
}

export class PublishExportError extends Error {
  readonly code: PublishExportErrorCode;
  readonly httpStatus: number | null;
  readonly runId: string | null;

  constructor(
    message: string,
    code: PublishExportErrorCode,
    httpStatus: number | null,
    runId: string | null,
  ) {
    super(message);
    this.name = "PublishExportError";
    this.code = code;
    this.httpStatus = httpStatus;
    this.runId = runId;
  }

  get refusedIncomplete(): boolean {
    return (
      this.code === "run_cancelled" ||
      this.code === "run_failed" ||
      this.code === "run_running" ||
      this.code === "run_paused" ||
      this.code === "run_incomplete"
    );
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
  runId: string | null,
): PublishExportError {
  let message = "publish export request failed";
  let code: PublishExportErrorCode = "transport_error";
  let id = runId;
  if (typeof body === "string") {
    try {
      return parseErrorBody(JSON.parse(body), httpStatus, runId);
    } catch {
      message = body;
    }
  } else if (body && typeof body === "object") {
    const obj = body as Record<string, unknown>;
    if (typeof obj.error === "string") {
      message = obj.error;
    }
    if (typeof obj.error_code === "string") {
      code = obj.error_code as PublishExportErrorCode;
    }
    if (typeof obj.run_id === "string") {
      id = obj.run_id;
    }
  }
  return new PublishExportError(message, code, httpStatus, id);
}

async function httpJson<T>(
  path: string,
  options: PublishExportClientOptions,
  init: RequestInit,
  runId: string | null,
): Promise<T> {
  const base = options.apiBase ?? DEFAULT_LOCALHOST_API_BASE;
  const fetchImpl = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await fetchImpl(base + path, init);
  } catch (err) {
    const reason = err instanceof Error ? err.message : "connection failed";
    throw new PublishExportError(reason, "transport_error", null, runId);
  }
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text.length > 0 ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!response.ok) {
    throw parseErrorBody(body, response.status, runId);
  }
  return body as T;
}

async function ipcCall<T>(
  cmd: string,
  args: Record<string, unknown>,
  runId: string | null,
): Promise<T> {
  const invoke = await loadInvoke();
  try {
    return await invoke<T>(cmd, args);
  } catch (err) {
    throw parseErrorBody(err, null, runId);
  }
}

function useIpc(options: PublishExportClientOptions): boolean {
  const transport = options.transport ?? "auto";
  if (transport === "tauri-ipc") {
    return true;
  }
  if (transport === "http-localhost") {
    return false;
  }
  return isTauriRuntime();
}

export async function publishRun(
  runId: string,
  request: PublishExportRequest,
  options: PublishExportClientOptions = {},
): Promise<PublishExportResult> {
  if (useIpc(options)) {
    return ipcCall<PublishExportResult>(
      "publish_run",
      {
        runId,
        outputPath: request.output_path,
        format: request.format ?? "directory",
        plots: request.plots ?? [],
      },
      runId,
    );
  }
  return httpJson<PublishExportResult>(
    "/api/v1/runs/" + encodeId(runId) + "/publish",
    options,
    {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({
        output_path: request.output_path,
        format: request.format ?? "directory",
        plots: request.plots ?? [],
      }),
    },
    runId,
  );
}

export async function publishRunByExportRoute(
  runId: string,
  request: PublishExportRequest,
  options: PublishExportClientOptions = {},
): Promise<PublishExportResult> {
  if (useIpc(options)) {
    return publishRun(runId, request, { ...options, transport: "tauri-ipc" });
  }
  return httpJson<PublishExportResult>(
    "/api/v1/export/publish",
    options,
    {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({
        run_id: runId,
        output_path: request.output_path,
        format: request.format ?? "directory",
        plots: request.plots ?? [],
      }),
    },
    runId,
  );
}
