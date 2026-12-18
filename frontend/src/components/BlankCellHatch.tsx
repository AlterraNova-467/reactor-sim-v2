import React from "react";

export interface BlankCellHatchProps {
  cellLabel: string;
  sizePx?: number;
}

/**
 * Conspicuous error hatch and label for unfilled blank/void cells (Section 2.3).
 * Uses a high-contrast diagonal magenta/charcoal hazard stripe that never mimics
 * any real nuclear material.
 */
export const BlankCellHatch: React.FC<BlankCellHatchProps> = ({
  cellLabel,
  sizePx = 48,
}) => {
  return (
    <div
      data-testid="blank-cell-hatch"
      data-cell-state="void"
      aria-label={`Unfilled void cell ${cellLabel}`}
      style={{
        width: `${sizePx}px`,
        height: `${sizePx}px`,
        backgroundImage:
          "repeating-linear-gradient(45deg, #d90077, #d90077 6px, #18181b 6px, #18181b 12px)",
        border: "2px solid #ff2a9d",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        color: "#ffffff",
        fontWeight: 700,
        fontSize: "10px",
        textAlign: "center",
        padding: "2px",
      }}
    >
      <span
        style={{
          backgroundColor: "rgba(0, 0, 0, 0.85)",
          padding: "1px 3px",
          borderRadius: "2px",
        }}
      >
        VOID ({cellLabel})
      </span>
    </div>
  );
};

export interface BlankCellRunWarningProps {
  blankCount: number;
  quickFixLabel?: string;
  onQuickFix?: () => void;
}

/**
 * Pre-run warning banner and Quick-Fix button shown on the simulation page
 * whenever blank/void cells block a simulation run (Section 2.3).
 */
export const BlankCellRunWarning: React.FC<BlankCellRunWarningProps> = ({
  blankCount,
  quickFixLabel,
  onQuickFix,
}) => {
  if (blankCount <= 0) {
    return null;
  }
  const label =
    quickFixLabel ?? `Fill ${blankCount} blank cell(s) with user sub-part`;
  return (
    <div
      role="alert"
      data-testid="blank-cell-run-warning"
      data-run-blocked="true"
      style={{
        border: "2px solid #ff2a9d",
        backgroundColor: "#2a0a1c",
        color: "#ffe4f2",
        padding: "12px 16px",
        borderRadius: "6px",
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: "12px",
      }}
    >
      <div>
        <strong>Run blocked: {blankCount} unfilled blank cell(s)</strong>
        <p style={{ margin: "4px 0 0 0", fontSize: "13px" }}>
          Blank cells stay void in the design file and physics model. Assign a
          user-defined sub-part before starting OpenMC.
        </p>
      </div>
      <button
        type="button"
        data-testid="blank-cell-quick-fix"
        onClick={onQuickFix}
        style={{
          backgroundColor: "#d90077",
          color: "#ffffff",
          border: "none",
          borderRadius: "4px",
          padding: "8px 12px",
          fontWeight: 600,
          cursor: "pointer",
        }}
      >
        {label}
      </button>
    </div>
  );
};
