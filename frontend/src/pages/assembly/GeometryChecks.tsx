import React from "react";
import type { PreRunFinding, PreRunGateReport } from "../../api/prerunGateClient";
import { parseFindingCell } from "./designPayload";

export type ChecksState =
  | { status: "idle" }
  | { status: "pending" }
  | { status: "offline" }
  | { status: "error"; message: string }
  | { status: "ready"; report: PreRunGateReport };

export interface GeometryChecksProps {
  state: ChecksState;
  onLocate: (row: number, col: number) => void;
}

function findingKey(finding: PreRunFinding, index: number): string {
  return finding.rule_id + "-" + finding.code + "-" + index;
}

export const GeometryChecks: React.FC<GeometryChecksProps> = ({ state, onLocate }) => {
  return (
    <section className="rs-assembly-checks" data-testid="geometry-checks">
      <header className="rs-assembly-panel-header">GEOMETRY CHECKS</header>
      {state.status === "idle" ? (
        <p className="rs-assembly-muted">Enter a square lattice to run geometry checks.</p>
      ) : null}
      {state.status === "pending" ? (
        <p className="rs-assembly-muted">Running geometry checks.</p>
      ) : null}
      {state.status === "offline" ? (
        <p className="rs-assembly-offline" data-testid="checks-offline">
          Checks unavailable (backend offline)
        </p>
      ) : null}
      {state.status === "error" ? (
        <p className="rs-assembly-offline" data-testid="checks-error">
          {state.message}
        </p>
      ) : null}
      {state.status === "ready" ? (
        <ul className="rs-assembly-check-list" data-testid="geometry-findings">
          {state.report.findings.length === 0 ? (
            <li data-testid="geometry-clear">No geometry findings from the pre-run gate.</li>
          ) : (
            state.report.findings.map((finding, index) => {
              const cell = parseFindingCell(finding.location || finding.path);
              return (
                <li key={findingKey(finding, index)} data-testid={"finding-" + index}>
                  <span>
                    {finding.severity === "hard_block" ? "Hard block: " : "Warning: "}
                    {finding.message}
                    {finding.location ? " (" + finding.location + ")" : ""}
                  </span>
                  {cell ? (
                    <button
                      type="button"
                      className="rs-assembly-locate"
                      data-testid={"locate-" + index}
                      onClick={() => onLocate(cell.row, cell.col)}
                    >
                      Locate
                    </button>
                  ) : null}
                </li>
              );
            })
          )}
        </ul>
      ) : null}
    </section>
  );
};
