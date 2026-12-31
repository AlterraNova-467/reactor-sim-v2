/**
 * Typed materials catalog client (M5-T43): read-only list and get-by-id of
 * cited catalog records. Values and citations are backend catalog data.
 * These helpers carry catalog payloads only. The Step 8 editor is not built here.
 */

import { DEFAULT_LOCALHOST_API_BASE, isTauriRuntime } from "../backendClient";

export type MaterialsCatalogTransport = "auto" | "tauri-ipc" | "http-localhost";

export type MaterialsCatalogErrorCode =
  | "invalid_request"
  | "material_not_found"
  | "python_failure"
  | "transport_error";

export interface MaterialsCatalogClientOptions {
  apiBase?: string;
  transport?: MaterialsCatalogTransport;
  fetchImpl?: typeof fetch;
}

export interface CatalogProvenanceValue {
  value?: unknown;
  unit?: string;
  valid_temp_range_K?: number[];
  valid_pressure_range_MPa?: number[];
  source_citation?: string;
  source_page_or_table?: string;
  date_added?: string;
  verification_status?: string;
  [key: string]: unknown;
}

export interface CatalogMaterial {
  id: string | null;
  material_id: string | null;
  name: string | null;
  category: string | null;
  density: CatalogProvenanceValue | null;
  nominal_density_g_cm3: CatalogProvenanceValue | null;
  composition: Record<string, unknown> | null;
  isotopics_or_composition: Record<string, unknown> | null;
  source_citation: string | null;
  source_page_or_table: string | null;
  date_added: string | null;
  verified_by: string | null;
  record: Record<string, unknown>;
  read_only: boolean;
}

export interface CatalogListPayload {
  read_only: boolean;
  material_count: number;
  materials: CatalogMaterial[];
}

export class MaterialsCatalogError extends Error {
  readonly code: MaterialsCatalogErrorCode;
  readonly httpStatus: number | null;
  readonly materialId: string | null;

  constructor(
    message: string,
    code: MaterialsCatalogErrorCode,
    httpStatus: number | null,
    materialId: string | null,
  ) {
    super(message);
    this.name = "MaterialsCatalogError";
    this.code = code;
    this.httpStatus = httpStatus;
    this.materialId = materialId;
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
  materialId: string | null,
): MaterialsCatalogError {
  let message = "materials catalog request failed";
  let code: MaterialsCatalogErrorCode = "transport_error";
  let id = materialId;
  if (typeof body === "string") {
    try {
      return parseErrorBody(JSON.parse(body), httpStatus, materialId);
    } catch {
      message = body;
    }
  } else if (body && typeof body === "object") {
    const obj = body as Record<string, unknown>;
    if (typeof obj.error === "string") {
      message = obj.error;
    }
    if (typeof obj.error_code === "string") {
      code = obj.error_code as MaterialsCatalogErrorCode;
    }
    if (typeof obj.material_id === "string") {
      id = obj.material_id;
    }
  }
  return new MaterialsCatalogError(message, code, httpStatus, id);
}

async function httpJson<T>(
  path: string,
  options: MaterialsCatalogClientOptions,
  init: RequestInit,
  materialId: string | null,
): Promise<T> {
  const base = options.apiBase ?? DEFAULT_LOCALHOST_API_BASE;
  const fetchImpl = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await fetchImpl(base + path, init);
  } catch (err) {
    const reason = err instanceof Error ? err.message : "connection failed";
    throw new MaterialsCatalogError(reason, "transport_error", null, materialId);
  }
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text.length > 0 ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!response.ok) {
    throw parseErrorBody(body, response.status, materialId);
  }
  return body as T;
}

async function ipcCall<T>(
  cmd: string,
  args: Record<string, unknown>,
  materialId: string | null,
): Promise<T> {
  const invoke = await loadInvoke();
  try {
    return await invoke<T>(cmd, args);
  } catch (err) {
    throw parseErrorBody(err, null, materialId);
  }
}

function useIpc(options: MaterialsCatalogClientOptions): boolean {
  const transport = options.transport ?? "auto";
  if (transport === "tauri-ipc") {
    return true;
  }
  if (transport === "http-localhost") {
    return false;
  }
  return isTauriRuntime();
}

export async function listMaterials(
  options: MaterialsCatalogClientOptions = {},
): Promise<CatalogListPayload> {
  if (useIpc(options)) {
    return ipcCall<CatalogListPayload>("list_materials", {}, null);
  }
  return httpJson<CatalogListPayload>(
    "/api/v1/materials",
    options,
    { method: "GET", headers: { Accept: "application/json" } },
    null,
  );
}

export async function getMaterial(
  materialId: string,
  options: MaterialsCatalogClientOptions = {},
): Promise<CatalogMaterial> {
  if (useIpc(options)) {
    return ipcCall<CatalogMaterial>("get_material", { materialId }, materialId);
  }
  return httpJson<CatalogMaterial>(
    "/api/v1/materials/" + encodeId(materialId),
    options,
    { method: "GET", headers: { Accept: "application/json" } },
    materialId,
  );
}
