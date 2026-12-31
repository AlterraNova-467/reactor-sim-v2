import React from "react";
import { PadlockIcon } from "../../design-system/PadlockIcon";

export interface SimulateGatedButtonProps {
  label: string;
  title: string;
  testId: string;
  className?: string;
}

export const SimulateGatedButton: React.FC<SimulateGatedButtonProps> = ({
  label,
  title,
  testId,
  className,
}) => {
  return (
    <button
      type="button"
      className={
        "rs-button is-gated rs-simulate-gated" + (className ? " " + className : "")
      }
      aria-disabled="true"
      title={title}
      data-gated="true"
      data-latched="false"
      data-testid={testId}
      onClick={(event) => {
        event.preventDefault();
        event.stopPropagation();
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          event.stopPropagation();
        }
      }}
    >
      <PadlockIcon className="rs-simulate-gated-padlock" />
      <span className="rs-button-label">{label}</span>
    </button>
  );
};
