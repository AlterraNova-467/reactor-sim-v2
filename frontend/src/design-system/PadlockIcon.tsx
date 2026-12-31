import React from "react";

export const PadlockIcon: React.FC<{ className?: string }> = ({ className }) => {
  return (
    <svg
      className={className}
      width={14}
      height={14}
      viewBox="0 0 14 14"
      aria-hidden="true"
      focusable="false"
      data-testid="gated-padlock"
    >
      <rect
        x="3"
        y="6.5"
        width="8"
        height="6"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.2"
      />
      <path
        d="M4.6 6.5 V4.6 A2.4 2.4 0 0 1 9.4 4.6 V6.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.2"
      />
      <rect x="6.4" y="8.4" width="1.2" height="2.2" fill="currentColor" />
    </svg>
  );
};
