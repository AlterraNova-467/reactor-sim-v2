import React from "react";
import type { SubpartRecord } from "../subparts/subpartTypes";
import { dimensionsFromSubpart } from "../../viewer/geometryFromSubparts";
import { kindDef } from "../subparts/subpartTypes";

export interface UnitCellPanelProps {
  part: SubpartRecord | null;
  pitchMm: number | null;
  archetypeLabel: string;
}

export const UnitCellPanel: React.FC<UnitCellPanelProps> = ({
  part,
  pitchMm,
  archetypeLabel,
}) => {
  const dims = part ? dimensionsFromSubpart(part) : null;
  const box = 127;
  const cx = 63.5;
  const cy = 52;
  const pitch = pitchMm ?? 0;
  const scale = dims && pitch > 0 ? 78 / Math.max(pitch, dims.radialMm * 2) : 0;
  const radius = dims && scale > 0 ? dims.radialMm * scale : 0;
  const pitchPx = pitch > 0 && scale > 0 ? pitch * scale : 0;

  return (
    <div className="rs-assembly-unit" data-testid="unit-cell">
      <svg
        className="rs-assembly-unit-svg"
        viewBox={"0 0 " + box + " " + box}
        data-testid="unit-cell-svg"
        aria-label="Unit cell"
      >
        <rect x="0" y="0" width={box} height={box} fill="#e9edf1" />
        {pitchPx > 0 ? (
          <rect
            x={cx - pitchPx / 2}
            y={cy - pitchPx / 2}
            width={pitchPx}
            height={pitchPx}
            fill="#f4f6f8"
            stroke="#536579"
          />
        ) : null}
        {dims && radius > 0 ? (
          dims.shape === "box" ? (
            <rect
              x={cx - radius}
              y={cy - radius}
              width={radius * 2}
              height={radius * 2}
              fill="#5c564e"
              data-testid="unit-cell-shape"
              data-radial-mm={String(dims.radialMm)}
            />
          ) : (
            <circle
              cx={cx}
              cy={cy}
              r={radius}
              fill="#5c564e"
              data-testid="unit-cell-shape"
              data-radial-mm={String(dims.radialMm)}
            />
          )
        ) : null}
        {dims ? (
          <text x="6" y="120" className="rs-assembly-map-label" data-testid="unit-cell-dim">
            {"R " + dims.radialMm + " mm"}
          </text>
        ) : (
          <text x="6" y="120" className="rs-assembly-map-label">
            No geometry
          </text>
        )}
      </svg>
      <dl className="rs-assembly-unit-meta">
        <div>
          <dt>Fuel arrangement</dt>
          <dd>{part ? kindDef(part.kind).label : "User-defined"}</dd>
        </div>
        <div>
          <dt>Cell arrangement</dt>
          <dd>Square lattice</dd>
        </div>
        <div>
          <dt>Control insertion</dt>
          <dd>
            {part && (part.kind === "control_rod" || part.kind === "control_drum")
              ? part.name
              : "Follows control device"}
          </dd>
        </div>
        <div>
          <dt>Core layout</dt>
          <dd>{archetypeLabel}</dd>
        </div>
        <div>
          <dt>Containment and internals</dt>
          <dd>Post-v2.0</dd>
        </div>
      </dl>
    </div>
  );
};
