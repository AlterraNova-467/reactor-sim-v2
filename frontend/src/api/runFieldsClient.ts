/**
 * Typed clients for M5-T41 3D result field payloads.
 *
 * These clients carry job-folder field data only. The Step 12 3D Results UI
 * is M5-T38 and is not built here. Missing artifacts stay unavailable with
 * the backend reason; values are never zero-filled.
 */

import { DEFAULT_LOCALHOST_API_BASE, isTauriRuntime } from "../backendClient";
import {
  RunFeedbackError,
  type FeedbackClientOptions,
  type FeedbackErrorCode,
} from "./runFeedbackClient";

export type FieldId = "mesh_3d_flux_heating" | "temperature_fields";

export const FIELD_IDS: readonly FieldId[] = ["mesh_3d_flux_heating", "temperature_fields"];

export const TEMPERATURE_REQUIRES_COUPLED_RUN = "requires coupled run (M5-T45)";

export interface Mesh3dDefinition {
  lower_left_cm?: number[];
  upper_right_cm?: number[];
  dimension_xyz?: number[];
  shape_zyx?: number[];
  index_order?: "z_y_x" | string;
  voxel_volume_cm3?: number;
  x_edges_cm?: number[];
  y_edges_cm?: number[];
  z_edges_cm?: number[];
  coordinate_frame?: string;
  coordinate_frame_written?: boolean;
  coordinate_frame_reason?: string;
  voxel_size_cm?: number[];
  voxel_size_written?: boolean;
  voxel_size_reason?: string;
}

export interface VectorField {
  unit: string;
  mean: number[];
  std_dev: number[];
}

export interface Mesh3dFluxHeating {
  mesh: Mesh3dDefinition;
  flux: VectorField;
  fission_power: VectorField;
  heating_local: VectorField;
}

export interface FieldListEntry {
  field_id?: FieldId | string;
  available: boolean;
  reason?: string;
  source?: string;
  mesh?: Mesh3dDefinition;
  units?: {
    flux?: string;
    fission_power?: string;
    heating_local?: string;
  };
  normalization?: Record<string, unknown>;
  validity?: Record<string, unknown>;
  uncertainty_std_dev_present?: {
    flux?: boolean;
    fission_power?: boolean;
    heating_local?: boolean;
  };
  regions?: string[];
  mapped_to_3d_positions?: boolean;
  mapping_reason?: string;
}

export interface RunFieldListPayload {
  run_id: string;
  status: string;
  fields: {
    mesh_3d_flux_heating?: FieldListEntry;
    temperature_fields?: FieldListEntry;
  };
}

export interface TemperatureFields {
  fuel?: unknown[];
  clad?: unknown[];
  coolant?: unknown[];
  structure?: unknown[];
}

export interface Mesh3dFieldPayload {
  run_id: string;
  status: string;
  field_id: "mesh_3d_flux_heating" | string;
  available: boolean;
  reason?: string;
  source?: string;
  mesh_3d_flux_heating?: Mesh3dFluxHeating;
  mesh?: Mesh3dDefinition;
  mesh_metadata?: Mesh3dDefinition;
  units?: FieldListEntry["units"];
  normalization?: Record<string, unknown>;
  validity?: Record<string, unknown>;
}

export interface TemperatureFieldPayload {
  run_id: string;
  status: string;
  field_id: "temperature_fields" | string;
  available: boolean;
  reason?: string;
  source?: string;
  temperature_fields?: TemperatureFields;
  mapped_to_3d_positions?: boolean;
  mapping_reason?: string;
  validity?: Record<string, unknown>;
}

export type RunFieldPayload = Mesh3dFieldPayload | TemperatureFieldPayload;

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
  let message = "run field request failed";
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

export async function fetchRunFields(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<RunFieldListPayload> {
  if (useIpc(options)) {
    return ipcCall<RunFieldListPayload>("get_run_fields", { runId }, runId);
  }
  return httpGet<RunFieldListPayload>(
    "/api/v1/runs/" + encodeRunId(runId) + "/fields",
    runId,
    options,
  );
}

export async function fetchRunField(
  runId: string,
  fieldId: FieldId,
  options: FeedbackClientOptions = {},
): Promise<RunFieldPayload> {
  if (useIpc(options)) {
    return ipcCall<RunFieldPayload>("get_run_field", { runId, fieldId }, runId);
  }
  return httpGet<RunFieldPayload>(
    "/api/v1/runs/" + encodeRunId(runId) + "/fields/" + encodeURIComponent(fieldId),
    runId,
    options,
  );
}

export async function fetchMesh3dFluxHeating(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<Mesh3dFieldPayload> {
  return fetchRunField(runId, "mesh_3d_flux_heating", options) as Promise<Mesh3dFieldPayload>;
}

export async function fetchTemperatureFields(
  runId: string,
  options: FeedbackClientOptions = {},
): Promise<TemperatureFieldPayload> {
  return fetchRunField(runId, "temperature_fields", options) as Promise<TemperatureFieldPayload>;
}
