/**
 * App-memory Step 8 sub-part session for v2.0.
 * Setup choices stay in app memory only and are not written to the design schema.
 */

import { useSyncExternalStore } from "react";
import { kindDef, type SubpartKind, type SubpartRecord } from "./subpartTypes";

export interface SubpartsSessionState {
  designName: string;
  parts: SubpartRecord[];
  selectedId: string | null;
}

const EMPTY: SubpartsSessionState = {
  designName: "",
  parts: [],
  selectedId: null,
};

let state: SubpartsSessionState = { ...EMPTY, parts: [] };
const listeners = new Set<() => void>();
let nextSerial = 1;

function emit(): void {
  listeners.forEach((listener) => listener());
}

function setState(next: SubpartsSessionState): void {
  state = next;
  emit();
}

function emptyGeometry(kind: SubpartKind): Record<string, string> {
  const geometry: Record<string, string> = {};
  for (const field of kindDef(kind).geometryFields) {
    geometry[field.key] = "";
  }
  return geometry;
}

function makeId(): string {
  const id = "subpart-" + String(nextSerial);
  nextSerial += 1;
  return id;
}

export function getSubpartsSession(): SubpartsSessionState {
  return state;
}

/** Read-only copy of the Step 8 sub-parts for later workspace pages. */
export function listSubparts(): SubpartRecord[] {
  return state.parts.map((part) => ({
    ...part,
    geometry: { ...part.geometry },
  }));
}

/** Read-only design name from the Step 8 session. Empty string if unset. */
export function readDesignName(): string {
  return state.designName;
}

export function subscribeSubpartsSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function resetSubpartsSession(): void {
  nextSerial = 1;
  setState({ designName: "", parts: [], selectedId: null });
}

export function setDesignName(designName: string): void {
  setState({ ...state, designName });
}

export function createSubpart(kind: SubpartKind, name: string): SubpartRecord {
  const part: SubpartRecord = {
    id: makeId(),
    name: name.trim() || kindDef(kind).label,
    kind,
    geometry: emptyGeometry(kind),
    materialId: null,
    enrichmentWtPct: "",
    rotationAngleDeg: "",
    rotationRangeMinDeg: "",
    rotationRangeMaxDeg: "",
  };
  setState({
    ...state,
    parts: [...state.parts, part],
    selectedId: part.id,
  });
  return part;
}

export function selectSubpart(id: string | null): void {
  setState({ ...state, selectedId: id });
}

export function updateSubpart(id: string, patch: Partial<SubpartRecord>): void {
  setState({
    ...state,
    parts: state.parts.map((part) => (part.id === id ? { ...part, ...patch, id: part.id } : part)),
  });
}

export function updateGeometryField(id: string, key: string, value: string): void {
  setState({
    ...state,
    parts: state.parts.map((part) =>
      part.id === id
        ? { ...part, geometry: { ...part.geometry, [key]: value } }
        : part
    ),
  });
}

export function duplicateSubpart(id: string): SubpartRecord | null {
  const source = state.parts.find((part) => part.id === id);
  if (!source) {
    return null;
  }
  const copy: SubpartRecord = {
    ...source,
    id: makeId(),
    name: source.name + " copy",
    geometry: { ...source.geometry },
  };
  setState({
    ...state,
    parts: [...state.parts, copy],
    selectedId: copy.id,
  });
  return copy;
}

export function deleteSubpart(id: string): void {
  const parts = state.parts.filter((part) => part.id !== id);
  const selectedId =
    state.selectedId === id ? (parts[0]?.id ?? null) : state.selectedId;
  setState({ ...state, parts, selectedId });
}

export function useSubpartsSession(): SubpartsSessionState {
  return useSyncExternalStore(
    subscribeSubpartsSession,
    getSubpartsSession,
    getSubpartsSession
  );
}
