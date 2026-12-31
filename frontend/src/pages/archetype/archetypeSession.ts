/**
 * App-memory Step 7 archetype selection for v2.0.
 *
 * Setup choices are not saved in v2.0. The selected archetype lives in app
 * memory only. This store does not write the design schema, localStorage,
 * sessionStorage, or the backend. Selecting an archetype does not load a
 * prebuilt design or parameters.
 */

import { useSyncExternalStore } from "react";
import type { ArchetypeId } from "./archetypeCatalog";

export interface ArchetypeSessionState {
  selected: ArchetypeId | null;
}

const EMPTY_STATE: ArchetypeSessionState = {
  selected: null,
};

let state: ArchetypeSessionState = { ...EMPTY_STATE };
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

function setState(next: ArchetypeSessionState): void {
  state = next;
  emit();
}

export function getArchetypeSession(): ArchetypeSessionState {
  return state;
}

export function subscribeArchetypeSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function resetArchetypeSession(): void {
  setState({ ...EMPTY_STATE });
}

export function setSelectedArchetype(selected: ArchetypeId | null): void {
  setState({ selected });
}

export function canOpenReactorWorkspace(
  snapshot: ArchetypeSessionState = state
): boolean {
  return snapshot.selected !== null;
}

export function useArchetypeSession(): ArchetypeSessionState {
  return useSyncExternalStore(
    subscribeArchetypeSession,
    getArchetypeSession,
    getArchetypeSession
  );
}
