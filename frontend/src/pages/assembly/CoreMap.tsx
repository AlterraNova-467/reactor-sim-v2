import React from "react";
import type { SubpartRecord } from "../subparts/subpartTypes";
import { dimensionsFromSubpart, svgRadiusPx } from "../../viewer/geometryFromSubparts";
import type { CellRef } from "./assemblySession";

export interface CoreMapProps {
  parts: SubpartRecord[];
  map: string[][];
  pitchMm: number | null;
  selectedCell: CellRef | null;
  highlightedCell: CellRef | null;
  compact?: boolean;
  onPlace: (row: number, col: number) => void;
}

function partById(parts: SubpartRecord[], id: string): SubpartRecord | undefined {
  return parts.find((part) => part.id === id);
}

export const CoreMap: React.FC<CoreMapProps> = ({
  parts,
  map,
  pitchMm,
  selectedCell,
  highlightedCell,
  compact = false,
  onPlace,
}) => {
  const rows = map.length;
  const cols = rows > 0 ? map[0].length : 0;
  if (rows === 0 || cols === 0 || pitchMm === null) {
    return (
      <div className="rs-assembly-map-empty" data-testid={compact ? "core-plan-empty" : "core-map-empty"}>
        Enter lattice rows, columns, and pitch to draw the square core map.
      </div>
    );
  }

  const size = compact ? 118 : 420;
  const pad = compact ? 8 : 36;
  const cell = Math.min((size - pad * 2) / cols, (size - pad * 2) / rows);
  const gridW = cell * cols;
  const gridH = cell * rows;
  const ox = (size - gridW) / 2;
  const oy = (size - gridH) / 2;

  return (
    <svg
      className="rs-assembly-map-svg"
      viewBox={"0 0 " + size + " " + size}
      data-testid={compact ? "core-plan" : "core-map"}
      data-rows={String(rows)}
      data-cols={String(cols)}
      data-pitch-mm={String(pitchMm)}
      role="grid"
      aria-label={compact ? "Core plan axial inset" : "2D square core map"}
    >
      <rect x="0" y="0" width={size} height={size} fill="#e9edf1" />
      {map.map((line, row) =>
        line.map((partId, col) => {
          const x = ox + col * cell;
          const y = oy + row * cell;
          const part = partId ? partById(parts, partId) : undefined;
          const dims = part ? dimensionsFromSubpart(part) : null;
          const highlighted =
            highlightedCell?.row === row && highlightedCell?.col === col;
          const selected = selectedCell?.row === row && selectedCell?.col === col;
          const radius = dims ? svgRadiusPx(dims.radialMm, pitchMm, cell) : 0;
          return (
            <g key={row + "-" + col}>
              <rect
                x={x}
                y={y}
                width={Math.max(cell - 1, 1)}
                height={Math.max(cell - 1, 1)}
                fill={partId ? "#d5dce4" : "#f4f6f8"}
                stroke={highlighted ? "#a43d36" : selected ? "#1b4875" : "#8c97a4"}
                strokeWidth={highlighted ? 2 : 1}
                data-testid={(compact ? "core-plan-cell-" : "core-map-cell-") + row + "-" + col}
                data-blank={partId ? "false" : "true"}
                data-highlighted={highlighted ? "true" : "false"}
                data-part-id={partId}
                data-part-radial-mm={dims ? String(dims.radialMm) : ""}
                data-svg-radius={radius ? String(radius) : ""}
                onClick={() => onPlace(row, col)}
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => {
                  event.preventDefault();
                  onPlace(row, col);
                }}
                style={{ cursor: "pointer" }}
              />
              {dims && radius > 0 ? (
                dims.shape === "box" ? (
                  <rect
                    x={x + cell / 2 - radius}
                    y={y + cell / 2 - radius}
                    width={radius * 2}
                    height={radius * 2}
                    fill="#5c564e"
                    pointerEvents="none"
                  />
                ) : (
                  <circle
                    cx={x + cell / 2}
                    cy={y + cell / 2}
                    r={Math.max(radius, 0.6)}
                    fill={
                      part?.kind === "control_rod" || part?.kind === "control_drum"
                        ? "#2b3138"
                        : "#5c564e"
                    }
                    pointerEvents="none"
                  />
                )
              ) : null}
            </g>
          );
        })
      )}
      {!compact ? (
        <>
          <text x={ox} y={size - 10} className="rs-assembly-map-label">
            {"Columns " + cols}
          </text>
          <text x={8} y={16} className="rs-assembly-map-label">
            {"Rows " + rows}
          </text>
        </>
      ) : null}
    </svg>
  );
};
