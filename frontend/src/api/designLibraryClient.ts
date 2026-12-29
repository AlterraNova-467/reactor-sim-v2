/**
 * Typed Design Library client (M5-T02): versioned JSON save/load, migration,
 * content-hash dirty tracking, and pre-run disk-space checks.
 *
 * These helpers carry library payloads only. The M5 pages and viewer layout
 * are not built here.
 */

import { DEFAULT_LOCALHOST_API_BASE, isTauriRuntime } from "../backendClient";

export type DesignKind = "user" | "example";

export type SchemaStatus =
  | "current"
  | "older_supported"
  | "unsupported_newer"
  | "unsupported_other";

export type DesignLibraryErrorCode =
  | "invalid_request"
  | "invalid_design_id"
  | "path_traversal"
  | "design_not_found"
  | "example_design_read_only"
  | "unsupported_newer_schema_version"
  | "migration_required"
  | "migration_not_confirmed"
  | "schema_invalid"
  | "io_failure"
  | "disk_space_unavailable"
  | "v1_path_rejected"
  | "transport_error";

export interface DesignSummary {
  design_id: string;
  name: string;
  kind: DesignKind | string;
  schema_version: string;
  schema_status: SchemaStatus | string;
  read_only: boolean;
  usable_as_starter_template: boolean;
  content_hash?: string | null;
  run_blocked: boolean;
}

export interface DesignListPayload {
  kind: DesignKind | string;
  designs: DesignSummary[];
  usable_as_starter_template: boolean;
}

export interface MigrationChange {
  field: string;
  action: string;
  detail: string;
}

export interface MigrationPreview {
  requires_confirmation: boolean;
  from_version: string;
  to_version: string;
  changes: MigrationChange[];
  file_mutated: boolean;
}

export interface DesignRecord {
  design_id: string;
  kind: DesignKind | string;
  path: string;
  schema_version: string;
  schema_status: SchemaStatus | string;
  read_only: boolean;
  usable_as_starter_template: boolean;
  run_blocked: boolean;
  content_hash?: string | null;
  design: Record<string, unknown>;
  migration?: MigrationPreview;
  error_code?: string;
  error?: string;
}

export interface HashResponse {
  content_hash: string;
  algorithm: string;
  canonicalization: string;
}

export interface DirtyResponse {
  dirty: boolean;
  current_hash: string;
  saved_hash?: string | null;
  design_id?: string | null;
}

export interface DiskSpaceSnapshot {
  path: string;
  free_bytes: number;
  total_bytes: number;
  provider: string;
}

export interface CleanupSuggestion {
  action: string;
  detail: string;
  reclaimable_bytes: number;
  paths: string[];
}

export interface DiskSpaceCheckRequest {
  preset?: string;
  required_bytes?: number;
  warning_bytes?: number;
  path?: string;
}

export interface DiskSpaceCheckResult {
  path: string;
  free_bytes: number;
  total_bytes: number;
  required_bytes: number;
  warning_bytes: number;
  preset?: string | null;
  estimate: boolean;
  estimate_basis: string;
  blocked: boolean;
  low_space_warning: boolean;
  cleanup_suggestions: CleanupSuggestion[];
  hdf5_file_count: number;
  hdf5_bytes: number;
}

export class DesignLibraryError extends Error {
  readonly code: DesignLibraryErrorCode;
  readonly httpStatus: number | null;
  readonly designId: string | null;

  constructor(
    message: string,
    code: DesignLibraryErrorCode,
    httpStatus: number | null,
    designId: string | null,
  ) {
    super(message);
    this.name = "DesignLibraryError";
    this.code = code;
    this.httpStatus = httpStatus;
    this.designId = designId;
  }

  get readOnlyExample(): boolean {
    return this.code === "example_design_read_only";
  }

  get unsupportedNewerSchema(): boolean {
    return this.code === "unsupported_newer_schema_version";
  }
}

export type LibraryTransport = "auto" | "tauri-ipc" | "http-localhost";

export interface LibraryClientOptions {
  apiBase?: string;
  transport?: LibraryTransport;
  fetchImpl?: typeof fetch;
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
  designId: string | null,
): DesignLibraryError {
  let message = "design library request failed";
  let code: DesignLibraryErrorCode = "transport_error";
  let id = designId;
  if (typeof body === "string") {
    try {
      return parseErrorBody(JSON.parse(body), httpStatus, designId);
    } catch {
      message = body;
    }
  } else if (body && typeof body === "object") {
    const obj = body as Record<string, unknown>;
    if (typeof obj.error === "string") {
      message = obj.error;
    }
    if (typeof obj.error_code === "string") {
      code = obj.error_code as DesignLibraryErrorCode;
    }
    if (typeof obj.design_id === "string") {
      id = obj.design_id;
    }
  }
  return new DesignLibraryError(message, code, httpStatus, id);
}

async function httpJson<T>(
  path: string,
  options: LibraryClientOptions,
  init: RequestInit,
  designId: string | null,
): Promise<T> {
  const base = options.apiBase ?? DEFAULT_LOCALHOST_API_BASE;
  const fetchImpl = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await fetchImpl(base + path, init);
  } catch (err) {
    const reason = err instanceof Error ? err.message : "connection failed";
    throw new DesignLibraryError(reason, "transport_error", null, designId);
  }
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text.length > 0 ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!response.ok) {
    throw parseErrorBody(body, response.status, designId);
  }
  return body as T;
}

async function ipcCall<T>(
  cmd: string,
  args: Record<string, unknown>,
  designId: string | null,
): Promise<T> {
  const invoke = await loadInvoke();
  try {
    return await invoke<T>(cmd, args);
  } catch (err) {
    throw parseErrorBody(err, null, designId);
  }
}

function useIpc(options: LibraryClientOptions): boolean {
  const transport = options.transport ?? "auto";
  if (transport === "tauri-ipc") {
    return true;
  }
  if (transport === "http-localhost") {
    return false;
  }
  return isTauriRuntime();
}

export async function listDesigns(
  kind: DesignKind,
  options: LibraryClientOptions = {},
): Promise<DesignListPayload> {
  if (useIpc(options)) {
    return ipcCall<DesignListPayload>("list_designs", { kind }, null);
  }
  return httpJson<DesignListPayload>(
    "/api/v1/library/" + encodeId(kind) + "/designs",
    options,
    { method: "GET", headers: { Accept: "application/json" } },
    null,
  );
}

export async function getDesign(
  kind: DesignKind,
  designId: string,
  options: LibraryClientOptions = {},
): Promise<DesignRecord> {
  if (useIpc(options)) {
    return ipcCall<DesignRecord>("get_design", { kind, designId }, designId);
  }
  return httpJson<DesignRecord>(
    "/api/v1/library/" + encodeId(kind) + "/designs/" + encodeId(designId),
    options,
    { method: "GET", headers: { Accept: "application/json" } },
    designId,
  );
}

export async function saveDesign(
  designId: string,
  design: Record<string, unknown>,
  options: LibraryClientOptions = {},
): Promise<DesignRecord> {
  if (useIpc(options)) {
    return ipcCall<DesignRecord>(
      "save_design",
      { kind: "user", designId, design },
      designId,
    );
  }
  return httpJson<DesignRecord>(
    "/api/v1/library/user/designs/" + encodeId(designId),
    options,
    {
      method: "PUT",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify(design),
    },
    designId,
  );
}

export async function deleteDesign(
  designId: string,
  options: LibraryClientOptions = {},
): Promise<{ deleted: boolean; design_id: string; kind: string }> {
  if (useIpc(options)) {
    return ipcCall("delete_design", { kind: "user", designId }, designId);
  }
  return httpJson(
    "/api/v1/library/user/designs/" + encodeId(designId),
    options,
    { method: "DELETE", headers: { Accept: "application/json" } },
    designId,
  );
}

export async function previewMigrate(
  designId: string,
  options: LibraryClientOptions = {},
): Promise<MigrationPreview> {
  if (useIpc(options)) {
    return ipcCall<MigrationPreview>("preview_migrate", { designId }, designId);
  }
  return httpJson<MigrationPreview>(
    "/api/v1/library/user/designs/" + encodeId(designId) + "/migrate/preview",
    options,
    { method: "POST", headers: { Accept: "application/json" } },
    designId,
  );
}

export async function confirmMigrate(
  designId: string,
  options: LibraryClientOptions = {},
): Promise<DesignRecord> {
  if (useIpc(options)) {
    return ipcCall<DesignRecord>("confirm_migrate", { designId }, designId);
  }
  return httpJson<DesignRecord>(
    "/api/v1/library/user/designs/" + encodeId(designId) + "/migrate/confirm",
    options,
    { method: "POST", headers: { Accept: "application/json" } },
    designId,
  );
}

export async function computeDesignHash(
  design: Record<string, unknown>,
  options: LibraryClientOptions = {},
): Promise<HashResponse> {
  if (useIpc(options)) {
    return ipcCall<HashResponse>("compute_design_hash", { design }, null);
  }
  return httpJson<HashResponse>(
    "/api/v1/library/hash",
    options,
    {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ design }),
    },
    null,
  );
}

export async function isDesignDirty(
  design: Record<string, unknown>,
  savedHash?: string,
  designId?: string,
  options: LibraryClientOptions = {},
): Promise<DirtyResponse> {
  if (useIpc(options)) {
    return ipcCall<DirtyResponse>(
      "is_dirty",
      { design, savedHash, designId },
      designId ?? null,
    );
  }
  return httpJson<DirtyResponse>(
    "/api/v1/library/dirty",
    options,
    {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({
        design,
        saved_hash: savedHash,
        design_id: designId,
      }),
    },
    designId ?? null,
  );
}

export async function fetchDiskSpace(
  options: LibraryClientOptions = {},
): Promise<DiskSpaceSnapshot> {
  if (useIpc(options)) {
    return ipcCall<DiskSpaceSnapshot>("get_disk_space", {}, null);
  }
  return httpJson<DiskSpaceSnapshot>(
    "/api/v1/disk-space",
    options,
    { method: "GET", headers: { Accept: "application/json" } },
    null,
  );
}

export async function preRunDiskCheck(
  request: DiskSpaceCheckRequest = {},
  options: LibraryClientOptions = {},
): Promise<DiskSpaceCheckResult> {
  if (useIpc(options)) {
    return ipcCall<DiskSpaceCheckResult>(
      "pre_run_disk_check",
      {
        preset: request.preset,
        requiredBytes: request.required_bytes,
        warningBytes: request.warning_bytes,
      },
      null,
    );
  }
  return httpJson<DiskSpaceCheckResult>(
    "/api/v1/disk-space/pre-run-check",
    options,
    {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify(request),
    },
    null,
  );
}
