import React, { useEffect, useRef, useState } from "react";
import { Button } from "../../design-system/Button";
import { PadlockIcon } from "../../design-system/PadlockIcon";
import { useSetupSession } from "../../state/setupSession";
import { GOAL_CATEGORY_LABEL, goalById } from "./goalCatalog";
import { visibleGoalCategories } from "./goalsCatalogFilter";
import {
  purposeIncludesPowerPlant,
  useGoalsContextChip,
} from "./goalsContext";
import { evaluateGoalWithoutRun } from "./goalEvaluation";
import {
  addGoal,
  isGoalAdded,
  removeGoal,
  setGoalBandText,
  setGoalCondition,
  setGoalTargetText,
  useGoalsSession,
} from "./goalsSession";
import {
  GOAL_CONDITION_LABEL,
  type GoalCondition,
  type GoalDefinition,
} from "./goalTypes";
import "./goals.css";

export const GOALS_HEADER = "Set optional target limits for your design";
export const GOALS_SUBTITLE =
  "Starts empty — add only the goals you want to track. Missed goals warn only and never block runs.";
export const GOALS_ADD_LABEL = "+ Add goal";
export const GOALS_PICKER_TITLE = "Choose a goal to add";
export const GOALS_PICKER_HINT = "Select + to add a goal to the table";
export const GOALS_FOOTER_EDIT = "Edit anytime from the Goals panel.";
export const GOALS_FOOTER_PRIORITY_LABEL = "Conflict Priority:";
export const GOALS_FOOTER_PRIORITY_VALUE = "Primary > Secondary";
export const GOALS_SKIP_LABEL = "Skip for now";
export const GOALS_CONTINUE_LABEL = "Continue to Plant PFD";

export interface DesignGoalsPanelProps {
  contextChip?: string;
  onSkip?: () => void;
  onContinue?: () => void;
  skipLatched?: boolean;
  continueLatched?: boolean;
}

function ChipIcon(): React.ReactElement {
  return (
    <svg
      className="rs-goals-chip-icon"
      width="15"
      height="15"
      viewBox="0 0 15 15"
      aria-hidden="true"
      focusable="false"
    >
      <circle
        cx="7.5"
        cy="7.5"
        r="4.375"
        fill="none"
        stroke="#4C5968"
        strokeWidth="1.4"
      />
      <path
        d="M4.375 7.5C5.3125 4.6875 6.5625 4.6875 7.5 7.5C8.4375 10.3125 9.6875 10.3125 10.625 7.5M1.25 7.5H3.125M11.875 7.5H13.75"
        fill="none"
        stroke="#4C5968"
        strokeWidth="1.4"
      />
    </svg>
  );
}

function CheckIcon(): React.ReactElement {
  return (
    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" focusable="false">
      <path
        d="M1.875 5.125L4 7.1875L8.125 2.8125"
        fill="none"
        stroke="#1B4875"
        strokeWidth="1.6"
      />
    </svg>
  );
}

function PlusMark(): React.ReactElement {
  return (
    <span className="rs-goals-plus" aria-hidden="true">
      +
    </span>
  );
}

function GoalPickerRow({
  goal,
  added,
  onAdd,
}: {
  goal: GoalDefinition;
  added: boolean;
  onAdd: (id: GoalDefinition["id"]) => void;
}): React.ReactElement {
  const locked = goal.availability !== "available";
  return (
    <button
      type="button"
      className={
        "rs-goals-picker-row" +
        (added ? " is-added" : "") +
        (locked ? " is-locked" : "")
      }
      data-testid={"goals-picker-" + goal.id}
      data-added={added ? "true" : "false"}
      data-locked={locked ? "true" : "false"}
      aria-disabled={locked || added ? true : undefined}
      onClick={() => {
        if (locked || added) {
          return;
        }
        onAdd(goal.id);
      }}
    >
      <span className="rs-goals-picker-mark">
        {locked ? (
          <PadlockIcon className="rs-goals-lock" />
        ) : added ? (
          <CheckIcon />
        ) : (
          <PlusMark />
        )}
      </span>
      <span className="rs-goals-picker-name">{goal.pickerLabel}</span>
      {added ? <span className="rs-goals-picker-added">Added</span> : null}
      {goal.lockReason ? (
        <span className="rs-goals-picker-lock-reason">{goal.lockReason}</span>
      ) : null}
    </button>
  );
}

export const DesignGoalsPanel: React.FC<DesignGoalsPanelProps> = ({
  contextChip,
  onSkip,
  onContinue,
  skipLatched = false,
  continueLatched = false,
}) => {
  const setup = useSetupSession();
  const session = useGoalsSession();
  const [pickerOpen, setPickerOpen] = useState(false);
  const pickerRef = useRef<HTMLDivElement | null>(null);
  const addButtonRef = useRef<HTMLButtonElement | null>(null);
  const powerPlant = purposeIncludesPowerPlant(setup);
  const categories = visibleGoalCategories(powerPlant);
  const leftCategories = categories.filter(
    (category) => category.id === "power_bop" || category.id === "neutronics"
  );
  const rightCategories = categories.filter(
    (category) =>
      category.id === "thermal_margins" || category.id === "geometry"
  );
  const transmutation = categories.find(
    (category) => category.id === "transmutation"
  );
  const sessionChip = useGoalsContextChip();
  const chip = contextChip ?? sessionChip;

  useEffect(() => {
    if (!pickerOpen) {
      return;
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setPickerOpen(false);
        addButtonRef.current?.focus();
      }
    };
    const onPointer = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (
        pickerRef.current &&
        target &&
        !pickerRef.current.contains(target) &&
        !addButtonRef.current?.contains(target)
      ) {
        setPickerOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onPointer);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onPointer);
    };
  }, [pickerOpen]);

  return (
    <section
      className="rs-goals-panel rs-p4"
      data-testid="goals-panel"
      data-goal-count={String(session.goals.length)}
    >
      <div className="rs-goals-accent" aria-hidden="true" />
      <header className="rs-goals-header">
        <div className="rs-goals-header-copy">
          <h1 className="rs-goals-title">{GOALS_HEADER}</h1>
          <p className="rs-goals-subtitle">{GOALS_SUBTITLE}</p>
        </div>
        {chip ? (
          <p className="rs-goals-chip" data-testid="goals-context-chip">
            <ChipIcon />
            <span>{chip}</span>
          </p>
        ) : (
          <p className="rs-goals-chip is-empty" data-testid="goals-context-chip">
            <ChipIcon />
          </p>
        )}
      </header>

      <div className="rs-goals-well rs-well">
        <div className="rs-goals-well-bar">
          <p className="rs-goals-active-label" data-testid="goals-active-count">
            {"ACTIVE GOALS (" + session.goals.length + ")"}
          </p>
          <button
            ref={addButtonRef}
            type="button"
            className="rs-goals-add"
            data-testid="goals-add"
            aria-expanded={pickerOpen}
            aria-haspopup="dialog"
            onClick={() => setPickerOpen((open) => !open)}
          >
            <span>{GOALS_ADD_LABEL}</span>
            <span className="rs-goals-add-caret" aria-hidden="true">
              ▾
            </span>
          </button>
        </div>

        <div className="rs-goals-table-wrap">
          <table className="rs-goals-table" data-testid="goals-table">
            <thead>
              <tr>
                <th>Goal</th>
                <th>Condition</th>
                <th>Target</th>
                <th>Unit</th>
                <th>
                  <span className="rs-visually-hidden">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {session.goals.length === 0 ? (
                <tr className="rs-goals-empty-row" data-testid="goals-empty">
                  <td colSpan={5}>No goals added.</td>
                </tr>
              ) : (
                session.goals.map((goal) => {
                  const definition = goalById(goal.id);
                  const evaluation = evaluateGoalWithoutRun(goal.id);
                  const band = goal.condition === "band";
                  return (
                    <tr
                      key={goal.id}
                      data-testid={"goals-row-" + goal.id}
                      data-condition={goal.condition}
                    >
                      <td>
                        <div className="rs-goals-name">{definition.name}</div>
                        <div
                          className="rs-goals-eval"
                          data-testid={"goals-eval-" + goal.id}
                        >
                          {evaluation.label}
                        </div>
                        {definition.reference ? (
                          <div
                            className="rs-goals-reference"
                            data-testid={"goals-reference-" + goal.id}
                          >
                            {"reference " + definition.reference.display}
                          </div>
                        ) : null}
                      </td>
                      <td>
                        {definition.conditions.length === 1 ? (
                          <span
                            className="rs-goals-condition-fixed"
                            data-testid={"goals-condition-" + goal.id}
                          >
                            {GOAL_CONDITION_LABEL[goal.condition]}
                          </span>
                        ) : (
                          <select
                            className="rs-goals-condition"
                            data-testid={"goals-condition-" + goal.id}
                            value={goal.condition}
                            aria-label={definition.name + " condition"}
                            onChange={(event) =>
                              setGoalCondition(
                                goal.id,
                                event.target.value as GoalCondition
                              )
                            }
                          >
                            {definition.conditions.map((condition) => (
                              <option key={condition} value={condition}>
                                {GOAL_CONDITION_LABEL[condition]}
                              </option>
                            ))}
                          </select>
                        )}
                      </td>
                      <td>
                        {band ? (
                          <span className="rs-goals-band">
                            <input
                              className="rs-goals-target"
                              data-testid={"goals-lower-" + goal.id}
                              inputMode="decimal"
                              aria-label={definition.name + " lower bound"}
                              value={goal.lowerText}
                              onChange={(event) =>
                                setGoalBandText(
                                  goal.id,
                                  "lowerText",
                                  event.target.value
                                )
                              }
                            />
                            <input
                              className="rs-goals-target"
                              data-testid={"goals-upper-" + goal.id}
                              inputMode="decimal"
                              aria-label={definition.name + " upper bound"}
                              value={goal.upperText}
                              onChange={(event) =>
                                setGoalBandText(
                                  goal.id,
                                  "upperText",
                                  event.target.value
                                )
                              }
                            />
                          </span>
                        ) : (
                          <input
                            className="rs-goals-target"
                            data-testid={"goals-target-" + goal.id}
                            inputMode="decimal"
                            aria-label={definition.name + " target"}
                            value={goal.targetText}
                            onChange={(event) =>
                              setGoalTargetText(goal.id, event.target.value)
                            }
                          />
                        )}
                      </td>
                      <td className="rs-goals-unit">{definition.unit}</td>
                      <td>
                        <button
                          type="button"
                          className="rs-goals-remove"
                          data-testid={"goals-remove-" + goal.id}
                          aria-label={"Remove " + definition.name}
                          onClick={() => removeGoal(goal.id)}
                        >
                          ×
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {pickerOpen ? (
          <div
            ref={pickerRef}
            className="rs-goals-picker"
            data-testid="goals-picker"
            role="dialog"
            aria-label={GOALS_PICKER_TITLE}
          >
            <div className="rs-goals-picker-header">
              <p className="rs-goals-picker-title">{GOALS_PICKER_TITLE}</p>
              <p className="rs-goals-picker-hint">{GOALS_PICKER_HINT}</p>
            </div>
            <div className="rs-goals-picker-body">
              <div className="rs-goals-picker-col">
                {leftCategories.map((category) => (
                  <div key={category.id} className="rs-goals-picker-group">
                    <p className="rs-goals-picker-heading">
                      {GOAL_CATEGORY_LABEL[category.id]}
                    </p>
                    {category.goals.map((goal) => (
                      <GoalPickerRow
                        key={goal.id}
                        goal={goal}
                        added={isGoalAdded(goal.id, session)}
                        onAdd={addGoal}
                      />
                    ))}
                  </div>
                ))}
              </div>
              <div className="rs-goals-picker-col">
                {rightCategories.map((category) => (
                  <div key={category.id} className="rs-goals-picker-group">
                    <p className="rs-goals-picker-heading">
                      {GOAL_CATEGORY_LABEL[category.id]}
                    </p>
                    {category.goals.map((goal) => (
                      <GoalPickerRow
                        key={goal.id}
                        goal={goal}
                        added={isGoalAdded(goal.id, session)}
                        onAdd={addGoal}
                      />
                    ))}
                  </div>
                ))}
              </div>
              {transmutation ? (
                <div className="rs-goals-picker-transmutation">
                  <div className="rs-goals-picker-transmutation-head">
                    <p className="rs-goals-picker-heading">
                      {GOAL_CATEGORY_LABEL.transmutation}
                    </p>
                    <span className="rs-goals-post-tag">
                      <PadlockIcon className="rs-goals-lock" />
                      Post-v2.0
                    </span>
                  </div>
                  <div className="rs-goals-picker-transmutation-rows">
                    {transmutation.goals.map((goal) => (
                      <GoalPickerRow
                        key={goal.id}
                        goal={goal}
                        added={false}
                        onAdd={addGoal}
                      />
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      <footer className="rs-goals-footer">
        <p className="rs-goals-footer-edit">{GOALS_FOOTER_EDIT}</p>
        <span className="rs-goals-footer-rule" aria-hidden="true" />
        <p className="rs-goals-footer-priority">
          <span>{GOALS_FOOTER_PRIORITY_LABEL}</span>
          <span className="rs-goals-footer-priority-value">
            {GOALS_FOOTER_PRIORITY_VALUE}
          </span>
        </p>
        <div className="rs-goals-footer-actions">
          <Button
            className="rs-goals-skip"
            data-testid="goals-skip"
            latched={skipLatched}
            onClick={onSkip}
          >
            {GOALS_SKIP_LABEL}
          </Button>
          <Button
            className="rs-goals-continue"
            data-testid="goals-continue"
            latched={continueLatched}
            onClick={onContinue}
          >
            {GOALS_CONTINUE_LABEL}
            <svg
              className="rs-goals-continue-arrow"
              width="14"
              height="14"
              viewBox="0 0 14 14"
              aria-hidden="true"
              focusable="false"
            >
              <path
                d="M1.55556 7H12.4444M8.16667 11.2778L12.4444 7L8.16667 2.72222"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
              />
            </svg>
          </Button>
        </div>
      </footer>
    </section>
  );
};
