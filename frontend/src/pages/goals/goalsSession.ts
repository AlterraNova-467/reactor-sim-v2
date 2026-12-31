/**
 * App-memory Step 5 goals for v2.0.
 *
 * Setup choices are not saved in v2.0 (OQ-4). Goals live in app memory only.
 * This store does not write the design schema, localStorage, sessionStorage,
 * or the backend. A new session starts with no goals.
 */

import { useSyncExternalStore } from "react";
import { defaultCondition, goalById, isConditionAllowed } from "./goalCatalog";
import type {
  GoalCondition,
  GoalId,
  GoalRecord,
} from "./goalTypes";

export interface GoalDraft {
  id: GoalId;
  condition: GoalCondition;
  targetText: string;
  lowerText: string;
  upperText: string;
}

export interface GoalsSessionState {
  goals: GoalDraft[];
}

const EMPTY_STATE: GoalsSessionState = {
  goals: [],
};

let state: GoalsSessionState = { goals: [] };
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

function setState(next: GoalsSessionState): void {
  state = next;
  emit();
}

function parseOptionalNumber(text: string): number | null {
  const trimmed = text.trim();
  if (trimmed === "") {
    return null;
  }
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
}

export function getGoalsSession(): GoalsSessionState {
  return state;
}

export function subscribeGoalsSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function resetGoalsSession(): void {
  setState({ goals: [] });
}

export function isGoalAdded(
  id: GoalId,
  snapshot: GoalsSessionState = state
): boolean {
  return snapshot.goals.some((goal) => goal.id === id);
}

export function addGoal(id: GoalId): void {
  const definition = goalById(id);
  if (definition.availability !== "available") {
    return;
  }
  if (isGoalAdded(id)) {
    return;
  }
  setState({
    goals: [
      ...state.goals,
      {
        id,
        condition: defaultCondition(definition),
        targetText: "",
        lowerText: "",
        upperText: "",
      },
    ],
  });
}

export function removeGoal(id: GoalId): void {
  setState({
    goals: state.goals.filter((goal) => goal.id !== id),
  });
}

export function setGoalCondition(id: GoalId, condition: GoalCondition): void {
  const definition = goalById(id);
  if (!isConditionAllowed(definition, condition)) {
    return;
  }
  setState({
    goals: state.goals.map((goal) =>
      goal.id === id ? { ...goal, condition } : goal
    ),
  });
}

export function setGoalTargetText(id: GoalId, targetText: string): void {
  setState({
    goals: state.goals.map((goal) =>
      goal.id === id ? { ...goal, targetText } : goal
    ),
  });
}

export function setGoalBandText(
  id: GoalId,
  field: "lowerText" | "upperText",
  value: string
): void {
  setState({
    goals: state.goals.map((goal) =>
      goal.id === id ? { ...goal, [field]: value } : goal
    ),
  });
}

export function exportGoalRecords(
  snapshot: GoalsSessionState = state
): GoalRecord[] {
  return snapshot.goals.map((goal) => {
    const definition = goalById(goal.id);
    return {
      id: goal.id,
      condition: goal.condition,
      target: parseOptionalNumber(goal.targetText),
      lower: parseOptionalNumber(goal.lowerText),
      upper: parseOptionalNumber(goal.upperText),
      unit: definition.unit,
      sourceField: definition.sourceField,
    };
  });
}

export function useGoalsSession(): GoalsSessionState {
  return useSyncExternalStore(
    subscribeGoalsSession,
    getGoalsSession,
    getGoalsSession
  );
}
