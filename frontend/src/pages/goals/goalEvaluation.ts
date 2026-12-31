/**
 * Live evaluation for Step 5.
 *
 * This setup flow has no run results. Every added goal is reported as
 * not evaluated. Nothing is computed or estimated here.
 */

import { NOT_EVALUATED_NO_RUN, type GoalEvaluation, type GoalId } from "./goalTypes";

export function evaluateGoalWithoutRun(id: GoalId): GoalEvaluation {
  return {
    id,
    status: "not_evaluated",
    reason: "no_run",
    label: NOT_EVALUATED_NO_RUN,
    value: null,
  };
}
