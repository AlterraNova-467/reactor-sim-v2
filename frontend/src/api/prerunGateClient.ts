/**
 * Typed pre-run validation gate client (M5-T43). Sends the same design JSON
 * the run path takes and returns existing gate findings, including run_blocked
 * and Quick-Fix metadata. These helpers carry gate payloads only. The Step 11
 * Run Setup page is not built here.
 */

import { DEFAULT_LOCALHOST_API_BASE, isTauriRuntime } from "../backendClient";

export type PreRunGateTransport = "auto" | "tauri-ipc" | "http-localhost";

export type PreRunFindingSeverity = "hard_block" | "warning";

export type PreRunGateErrorCode =
  | "invalid_request"
  | "gate_runtime_unavailable"
  | "python_failure"
  | "transport_error";

export interface PreRunGateClientOptions {
  apiBase?: string;
  transport?: PreRunGateTransport;
  fetchImpl?: typeof fetch;
}

export interface PreRunQuickFix {
  suggested_fix: string;
  label: string;
}

export interface PreRunFinding {
  severity: PreRunFindingSeverity | string;
  gate_severity: "error" | "warning" | string;
  code: string;
  message: string;
  path: string;
  location: string;
  rule_id: string;
  quick_fix: PreRunQuickFix | null;
  suggested_fix: string | null;
  source_basis: string | null;
}

export interface PreRunGateReport {
  run_blocked: boolean;
  error_count: number;
  warning_count: number;
  executed_rule_ids: string[];
  findings: PreRunFinding[];
}

export class PreRunGateError extends Error {
  readonly code: PreRunGateErrorCode;
  readonly httpStatus: number | null;

  constructor(message: string, code: PreRunGateErrorCode, httpStatus: number | null) {
    super(message);
    this.name = "PreRunGateError";
    this.code = code;
    this.httpStatus = httpStatus;
  }
}

type IpcInvoke = <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;

async function loadInvoke(): Promise<IpcInvoke> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke as IpcInvoke;
}

function parseErrorBody(body: unknown, httpStatus: number | null): PreRunGateError {
  let message = "pre-run gate request failed";
  let code: PreRunGateErrorCode = "transport_error";
  if (typeof body === "string") {
    try {
      return parseErrorBody(JSON.parse(body), httpStatus);
    } catch {
      message = body;
    }
  } else if (body && typeof body === "object") {
    const obj = body as Record<string, unknown>;
    if (typeof obj.error === "string") {
      message = obj.error;
    }
    if (typeof obj.error_code === "string") {
      code = obj.error_code as PreRunGateErrorCode;
    }
  }
  return new PreRunGateError(message, code, httpStatus);
}

async function httpJson<T>(
  path: string,
  options: PreRunGateClientOptions,
  init: RequestInit,
): Promise<T> {
  const base = options.apiBase ?? DEFAULT_LOCALHOST_API_BASE;
  const fetchImpl = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await fetchImpl(base + path, init);
  } catch (err) {
    const reason = err instanceof Error ? err.message : "connection failed";
    throw new PreRunGateError(reason, "transport_error", null);
  }
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text.length > 0 ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!response.ok) {
    throw parseErrorBody(body, response.status);
  }
  return body as T;
}

async function ipcCall<T>(cmd: string, args: Record<string, unknown>): Promise<T> {
  const invoke = await loadInvoke();
  try {
    return await invoke<T>(cmd, args);
  } catch (err) {
    throw parseErrorBody(err, null);
  }
}

function useIpc(options: PreRunGateClientOptions): boolean {
  const transport = options.transport ?? "auto";
  if (transport === "tauri-ipc") {
    return true;
  }
  if (transport === "http-localhost") {
    return false;
  }
  return isTauriRuntime();
}

export async function validatePreRunGate(
  design: Record<string, unknown>,
  options: PreRunGateClientOptions = {},
): Promise<PreRunGateReport> {
  if (useIpc(options)) {
    return ipcCall<PreRunGateReport>("validate_prerun_gate", { design });
  }
  return httpJson<PreRunGateReport>("/api/v1/prerun/validate", options, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(design),
  });
}
