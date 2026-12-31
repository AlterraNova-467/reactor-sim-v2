/**
 * App-memory setup session for v2.0.
 *
 * Setup choices are not saved in v2.0. Purpose and multi-purpose selections
 * live in app memory only. This store does not write the design schema,
 * localStorage, or the backend.
 */

import { useSyncExternalStore } from "react";

export type PurposeId =
  | "power_plant"
  | "transmutation"
  | "multi_purpose"
  | "process_heat"
  | "space_based";

export type ActivePurposeId = "power_plant" | "transmutation";

export type SpaceMissionRoleId = "space_power" | "ntp" | "nep";

export interface SetupSessionState {
  purpose: PurposeId | null;
  primary: ActivePurposeId | SpaceMissionRoleId | null;
  secondaries: Array<ActivePurposeId | SpaceMissionRoleId>;
  spaceMissionRoles: SpaceMissionRoleId[];
}

const EMPTY_STATE: SetupSessionState = {
  purpose: null,
  primary: null,
  secondaries: [],
  spaceMissionRoles: [],
};

let state: SetupSessionState = { ...EMPTY_STATE, secondaries: [], spaceMissionRoles: [] };
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

function setState(next: SetupSessionState): void {
  state = next;
  emit();
}

export function getSetupSession(): SetupSessionState {
  return state;
}

export function subscribeSetupSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function resetSetupSession(): void {
  setState({
    purpose: null,
    primary: null,
    secondaries: [],
    spaceMissionRoles: [],
  });
}

export function setPurpose(purpose: PurposeId | null): void {
  setState({
    ...state,
    purpose,
    primary: purpose === "multi_purpose" ? state.primary : null,
    secondaries: purpose === "multi_purpose" ? state.secondaries : [],
  });
}

export function setPrimary(
  primary: ActivePurposeId | SpaceMissionRoleId | null
): void {
  const secondaries = state.secondaries.filter((item) => item !== primary);
  setState({
    ...state,
    purpose: "multi_purpose",
    primary,
    secondaries,
  });
}

export function toggleSecondary(
  secondary: ActivePurposeId | SpaceMissionRoleId
): void {
  if (state.primary === secondary) {
    return;
  }
  const exists = state.secondaries.includes(secondary);
  const secondaries = exists
    ? state.secondaries.filter((item) => item !== secondary)
    : [...state.secondaries, secondary];
  setState({
    ...state,
    purpose: "multi_purpose",
    secondaries,
  });
}

export function setSpaceMissionRoles(roles: SpaceMissionRoleId[]): void {
  setState({
    ...state,
    spaceMissionRoles: [...roles],
  });
}

export function canContinueMultiPurpose(
  snapshot: SetupSessionState = state
): boolean {
  if (snapshot.primary === null) {
    return false;
  }
  if (snapshot.secondaries.length < 1) {
    return false;
  }
  if (snapshot.secondaries.includes(snapshot.primary)) {
    return false;
  }
  return true;
}

export function multiPurposeGateReason(
  snapshot: SetupSessionState = state
): string | null {
  if (canContinueMultiPurpose(snapshot)) {
    return null;
  }
  if (snapshot.primary === null && snapshot.secondaries.length < 1) {
    return "Select exactly one Primary purpose and at least one Secondary purpose to continue.";
  }
  if (snapshot.primary === null) {
    return "Select exactly one Primary purpose to continue.";
  }
  return "Select at least one secondary purpose to continue.";
}

export function useSetupSession(): SetupSessionState {
  return useSyncExternalStore(
    subscribeSetupSession,
    getSetupSession,
    getSetupSession
  );
}
