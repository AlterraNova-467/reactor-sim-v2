/**
 * App-memory Step 3B session for v2.0.
 *
 * Setup choices are held in app memory only and are not saved in v2.0 (OQ-4).
 * This store does not write the design schema, localStorage, or the backend.
 */

import { useSyncExternalStore } from "react";
import type { HeatRejectionId, HxStageId, PowerCycleId } from "./cycleCatalog";

export interface CycleSessionState {
  cycle: PowerCycleId;
  hx: HxStageId;
  heatRejection: HeatRejectionId;
}

const DEFAULT_STATE: CycleSessionState = {
  cycle: "rankine",
  hx: 1,
  heatRejection: "cooling_tower",
};

let state: CycleSessionState = { ...DEFAULT_STATE };
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

function setState(next: CycleSessionState): void {
  state = next;
  emit();
}

export function getCycleSession(): CycleSessionState {
  return state;
}

export function subscribeCycleSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function resetCycleSession(): void {
  setState({ ...DEFAULT_STATE });
}

export function setPowerCycle(cycle: PowerCycleId): void {
  setState({ ...state, cycle });
}

export function setHxStage(hx: HxStageId): void {
  setState({ ...state, hx });
}

export function setHeatRejection(heatRejection: HeatRejectionId): void {
  setState({ ...state, heatRejection });
}

export function useCycleSession(): CycleSessionState {
  return useSyncExternalStore(
    subscribeCycleSession,
    getCycleSession,
    getCycleSession
  );
}
