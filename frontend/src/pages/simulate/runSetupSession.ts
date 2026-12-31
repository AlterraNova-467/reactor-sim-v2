/**
 * App-memory Step 11 Run Setup session for v2.0.
 * Run Quality, power-limit mode, reference control state, and quick-edit
 * drafts stay in app memory only (OQ-4). This store does not write the
 * design schema, localStorage, or the backend.
 */

import { useSyncExternalStore } from "react";

export type RunQualityId = "quick" | "standard" | "high" | "custom";
export type PowerLimitMode = "max_operating" | "max_safe";
export type ReferenceControlState = "all_out" | "nominal_insertion";
export type ExecutionMode = "local" | "export";

export interface RunSetupSessionState {
  runQuality: RunQualityId;
  powerLimitMode: PowerLimitMode;
  nominalDisplayEnabled: boolean;
  nominalDisplayMwtText: string;
  referenceControlState: ReferenceControlState;
  executionMode: ExecutionMode;
  quickEditEnrichmentText: string;
  quickEditInsertionText: string;
  activeRunId: string | null;
}

const EMPTY: RunSetupSessionState = {
  runQuality: "standard",
  powerLimitMode: "max_operating",
  nominalDisplayEnabled: false,
  nominalDisplayMwtText: "",
  referenceControlState: "all_out",
  executionMode: "local",
  quickEditEnrichmentText: "",
  quickEditInsertionText: "",
  activeRunId: null,
};

let state: RunSetupSessionState = { ...EMPTY };
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

function setState(next: RunSetupSessionState): void {
  state = next;
  emit();
}

export function getRunSetupSession(): RunSetupSessionState {
  return state;
}

export function subscribeRunSetupSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function resetRunSetupSession(): void {
  setState({ ...EMPTY });
}

export function setRunQuality(runQuality: RunQualityId): void {
  setState({ ...state, runQuality });
}

export function setPowerLimitMode(powerLimitMode: PowerLimitMode): void {
  setState({ ...state, powerLimitMode });
}

export function setNominalDisplayEnabled(nominalDisplayEnabled: boolean): void {
  setState({ ...state, nominalDisplayEnabled });
}

export function setNominalDisplayMwtText(nominalDisplayMwtText: string): void {
  setState({ ...state, nominalDisplayMwtText });
}

export function setReferenceControlState(
  referenceControlState: ReferenceControlState
): void {
  setState({ ...state, referenceControlState });
}

export function setExecutionMode(executionMode: ExecutionMode): void {
  setState({ ...state, executionMode });
}

export function setQuickEditEnrichmentText(quickEditEnrichmentText: string): void {
  setState({ ...state, quickEditEnrichmentText });
}

export function setQuickEditInsertionText(quickEditInsertionText: string): void {
  setState({ ...state, quickEditInsertionText });
}

export function setActiveRunId(activeRunId: string | null): void {
  setState({ ...state, activeRunId });
}

export function useRunSetupSession(): RunSetupSessionState {
  return useSyncExternalStore(
    subscribeRunSetupSession,
    getRunSetupSession,
    getRunSetupSession
  );
}
