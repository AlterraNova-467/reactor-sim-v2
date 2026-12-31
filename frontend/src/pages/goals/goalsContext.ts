/**
 * Context chip parts for Step 5.
 *
 * Purpose comes from the Steps 2-3A app-memory session. Cycle and HX count
 * come from the Step 3B app-memory session. Missing parts are omitted.
 * Nothing is invented.
 */

import {
  getSetupSession,
  useSetupSession,
  type ActivePurposeId,
  type SetupSessionState,
  type SpaceMissionRoleId,
} from "../../state/setupSession";
import { cycleById, hxCountLabel } from "../cycle/cycleCatalog";
import {
  getCycleSession,
  useCycleSession,
  type CycleSessionState,
} from "../cycle/cycleSession";
import { purposeById } from "../purpose/purposeCatalog";

export interface CycleContextSnapshot {
  cycleLabel: string | null;
  hxCountLabel: string | null;
}

function purposeLabel(
  id: ActivePurposeId | SpaceMissionRoleId | SetupSessionState["purpose"]
): string | null {
  if (id === null) {
    return null;
  }
  if (id === "space_power") {
    return "Space Power";
  }
  if (id === "ntp") {
    return "Nuclear Thermal Propulsion (NTP)";
  }
  if (id === "nep") {
    return "Nuclear Electric Propulsion (NEP)";
  }
  return purposeById(id).label;
}

export function purposeIncludesPowerPlant(
  snapshot: SetupSessionState = getSetupSession()
): boolean {
  if (snapshot.purpose === "power_plant") {
    return true;
  }
  if (snapshot.purpose !== "multi_purpose") {
    return false;
  }
  if (snapshot.primary === "power_plant") {
    return true;
  }
  return snapshot.secondaries.includes("power_plant");
}

export function purposeChipParts(
  snapshot: SetupSessionState = getSetupSession()
): string[] {
  const parts: string[] = [];
  if (snapshot.purpose === "multi_purpose") {
    const primary = purposeLabel(snapshot.primary);
    if (primary) {
      parts.push(primary);
    }
    for (const secondary of snapshot.secondaries) {
      const label = purposeLabel(secondary);
      if (label) {
        parts.push(label);
      }
    }
    if (parts.length === 0) {
      parts.push(purposeById("multi_purpose").label);
    }
    return parts;
  }
  const label = purposeLabel(snapshot.purpose);
  if (label) {
    parts.push(label);
  }
  return parts;
}

export function buildContextChip(
  purposeParts: string[],
  cycle: CycleContextSnapshot | null
): string {
  const parts = [...purposeParts];
  if (cycle?.cycleLabel) {
    parts.push(cycle.cycleLabel);
  }
  if (cycle?.hxCountLabel) {
    parts.push(cycle.hxCountLabel);
  }
  return parts.join(" · ");
}

export function cycleContextFromSession(
  snapshot: CycleSessionState = getCycleSession()
): CycleContextSnapshot {
  return {
    cycleLabel: cycleById(snapshot.cycle).label,
    hxCountLabel: hxCountLabel(snapshot.hx),
  };
}

export function readCycleContext(): CycleContextSnapshot | null {
  return cycleContextFromSession();
}

export function useGoalsContextChip(): string {
  const setup = useSetupSession();
  const cycle = useCycleSession();
  return buildContextChip(purposeChipParts(setup), cycleContextFromSession(cycle));
}
