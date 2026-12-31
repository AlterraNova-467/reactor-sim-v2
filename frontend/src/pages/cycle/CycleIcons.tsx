import React from "react";
import type { HeatRejectionId, PowerCycleId } from "./cycleCatalog";

export const CycleDiagramIcon: React.FC<{
  cycle: PowerCycleId;
}> = ({ cycle }) => {
  if (cycle === "rankine") {
    return (
      <svg width="28" height="23" viewBox="0 0 23 18" aria-hidden="true">
        <path d="M0.4 0 V17.4 H23" fill="none" stroke="currentColor" strokeWidth="0.75" />
        <path
          d="M7.8 15 C7.8 12.2 8.1 9.4 8.6 7.2 C9.1 5.0 10.0 3.8 11.4 3.4 C12.0 3.4 12.6 3.4 13.2 3.4 C14.6 3.8 15.5 5.0 16.0 7.2 C16.5 9.4 16.8 12.2 16.8 15"
          fill="none"
          stroke="currentColor"
          strokeWidth="0.9"
        />
        <path
          d="M4 15 V11.4 L8.3 7.6 H14.4 L19.2 4.8 V15 Z"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.25"
        />
      </svg>
    );
  }
  if (cycle === "brayton") {
    return (
      <svg width="28" height="23" viewBox="0 0 23 18" aria-hidden="true">
        <path d="M0.4 0 V17.4 H23" fill="none" stroke="currentColor" strokeWidth="0.75" />
        <path
          d="M5.8 13.6 V8.4 C10 7.2 14.8 5 20.2 1.8 V10.6 C15.4 11.8 10.6 12.8 5.8 13.6 Z"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.25"
        />
      </svg>
    );
  }
  return (
    <svg width="25" height="27" viewBox="0 0 21 23" aria-hidden="true">
      <path
        d="M4.4 7.9 V5.1 C8.4 4.3 13 2.9 18.4 0.9 V6.1 C13.8 6.9 9 7.5 4.4 7.9 Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.25"
      />
      <path
        d="M0 9.7 H0.8 M20.8 9.7 H20 M2.1 9.7 H3.8 M5.1 9.7 H6.8 M8.1 9.7 H9.8 M11.1 9.7 H12.7 M14 9.7 H15.7 M17 9.7 H18.7"
        fill="none"
        stroke="currentColor"
        strokeWidth="0.75"
      />
      <path
        d="M6.4 21.9 C6.6 14.9 7.6 12.5 10.6 12.5 C13.6 12.5 14.6 14.9 14.8 21.9"
        fill="none"
        stroke="currentColor"
        strokeWidth="0.8"
      />
      <path
        d="M3 21.9 V19.1 L7.2 15.9 H13 L17.8 13.3 V21.9 Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.25"
      />
    </svg>
  );
};

export const HeatRejectionIcon: React.FC<{
  heat: HeatRejectionId;
}> = ({ heat }) => {
  if (heat === "cooling_tower") {
    return (
      <svg width="22" height="20" viewBox="0 0 18 15" aria-hidden="true">
        <path d="M0.5 14.6 H17.5" fill="none" stroke="currentColor" strokeWidth="1.15" />
        <path
          d="M3.8 0.6 L4.2 1.5 L4.5 2.3 L4.7 3.2 L4.9 4.1 L4.9 5 L4.8 5.8 L4.7 6.7 L4.5 7.6 L4.2 8.5 L3.8 9.3 L3.4 10.2 L3 11.1 L2.5 12 L2 12.8 L1.5 13.7 L1 14.6 H17 L16.5 13.7 L16 12.8 L15.5 12 L15 11.1 L14.6 10.2 L14.2 9.3 L13.8 8.5 L13.6 7.6 L13.3 6.7 L13.2 5.8 L13.1 5 L13.1 4.1 L13.3 3.2 L13.5 2.3 L13.8 1.5 L14.2 0.6 Z"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.15"
        />
      </svg>
    );
  }
  if (heat === "once_through") {
    return (
      <svg width="21" height="19" viewBox="0 0 17 14" aria-hidden="true">
        <path
          d="M0 3.4 H16 M13 6.4 L16 3.4 L13 0.4 M0 8.4 H16 M0 13.4 H16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.15"
        />
      </svg>
    );
  }
  return (
    <svg width="22" height="20" viewBox="0 0 17 15" aria-hidden="true">
      <rect
        x="0.6"
        y="0.6"
        width="16"
        height="14"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.15"
      />
      <circle
        cx="8.6"
        cy="7.6"
        r="5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.15"
      />
      <path d="M8.6 2.6 V12.6 M3.6 7.6 H13.6" fill="none" stroke="currentColor" strokeWidth="1.15" />
    </svg>
  );
};

export const FooterInfoIcon: React.FC = () => (
  <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
    <circle cx="6" cy="6" r="5.2" fill="none" stroke="#46505C" strokeWidth="0.95" />
    <path d="M6 5.3 V8.7" stroke="#46505C" strokeLinecap="square" />
    <circle cx="6" cy="3.3" r="0.65" fill="#46505C" />
  </svg>
);

export const ContinueArrowIcon: React.FC = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
    <path
      d="M1.8 8 H14.2 M9.3 12.9 L14.2 8 L9.3 3.1"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="square"
    />
  </svg>
);
