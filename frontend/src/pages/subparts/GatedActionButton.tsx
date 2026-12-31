import React from "react";
import { PadlockIcon } from "../../design-system/PadlockIcon";

export interface GatedActionButtonProps {
  label: string;
  title: string;
  testId: string;
}

export const GatedActionButton: React.FC<GatedActionButtonProps> = ({
  label,
  title,
  testId,
}) => {
  return (
    <button
      type="button"
      className="rs-button is-gated rs-subparts-gated"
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
      <PadlockIcon className="rs-subparts-gated-padlock" />
      <span className="rs-button-label">{label}</span>
    </button>
  );
};
