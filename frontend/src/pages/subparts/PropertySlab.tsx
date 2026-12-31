import React from "react";
import type { CatalogMaterial } from "../../api/materialsCatalogClient";
import { Button } from "../../design-system/Button";
import {
  OPTIMIZER_UNAVAILABLE,
  kindDef,
  type SubpartRecord,
} from "./subpartTypes";
import type { FieldIssue } from "./validation";

export interface PropertySlabProps {
  part: SubpartRecord | null;
  material: CatalogMaterial | null;
  issues: FieldIssue[];
  onNameChange: (name: string) => void;
  onGeometryChange: (key: string, value: string) => void;
  onEnrichmentChange: (value: string) => void;
  onRotationAngleChange: (value: string) => void;
  onRotationRangeMinChange: (value: string) => void;
  onRotationRangeMaxChange: (value: string) => void;
  onOpenCatalog: () => void;
}

function issueFor(issues: FieldIssue[], field: string): string | null {
  return issues.find((item) => item.field === field)?.message ?? null;
}

export const PropertySlab: React.FC<PropertySlabProps> = ({
  part,
  material,
  issues,
  onNameChange,
  onGeometryChange,
  onEnrichmentChange,
  onRotationAngleChange,
  onRotationRangeMinChange,
  onRotationRangeMaxChange,
  onOpenCatalog,
}) => {
  if (!part) {
    return (
      <aside className="rs-subparts-properties" data-testid="property-slab">
        <header className="rs-subparts-panel-header">SUB-PART PROPERTIES</header>
        <p className="rs-subparts-empty">Select or create a sub-part.</p>
      </aside>
    );
  }

  const def = kindDef(part.kind);

  return (
    <aside className="rs-subparts-properties" data-testid="property-slab">
      <header className="rs-subparts-panel-header">
        <span>{part.name}</span>
        <span>SUB-PART PROPERTIES</span>
      </header>

      <label className="rs-subparts-name-row">
        Name
        <input
          value={part.name}
          onChange={(event) => onNameChange(event.target.value)}
          data-testid="subpart-name"
        />
      </label>

      <section className="rs-subparts-material" data-testid="material-picker">
        <div className="rs-subparts-section-title">CITED MATERIAL</div>
        <p data-testid="assigned-material">
          {material
            ? (material.name ?? material.material_id) +
              (material.source_citation ? " — " + material.source_citation : "")
            : "No cited material assigned."}
        </p>
        <Button onClick={onOpenCatalog} data-testid="open-materials-catalog">
          Materials Catalog
        </Button>
        {issueFor(issues, "material_id") ? (
          <p className="rs-subparts-issue">{issueFor(issues, "material_id")}</p>
        ) : null}
      </section>

      <section className="rs-subparts-geometry" data-testid="geometry-section">
        <div className="rs-subparts-section-title">
          GEOMETRY <span>mm</span>
        </div>
        {def.geometryFields.map((field) => (
          <label key={field.key} className="rs-subparts-field">
            <span>{field.label}</span>
            <input
              value={part.geometry[field.key] ?? ""}
              onChange={(event) => onGeometryChange(field.key, event.target.value)}
              inputMode="decimal"
              data-testid={"geom-" + field.key}
            />
            <span>{field.unit}</span>
          </label>
        ))}
        {def.geometryFields.map((field) => {
          const message = issueFor(issues, field.key);
          return message ? (
            <p key={field.key + "-issue"} className="rs-subparts-issue">
              {message}
            </p>
          ) : null;
        })}
        {def.dishOptimizer ? (
          <Button
            gated
            gatedReason={OPTIMIZER_UNAVAILABLE}
            title={OPTIMIZER_UNAVAILABLE}
            data-testid="optimize-dish-volume"
          >
            Optimize Dish Volume
          </Button>
        ) : null}
      </section>

      {part.kind === "control_drum" ? (
        <section className="rs-subparts-control-range" data-testid="control-range-section">
          <div className="rs-subparts-section-title">
            CONTROL RANGE <span>deg</span>
          </div>
          <label className="rs-subparts-field">
            <span>Rotation Angle</span>
            <input
              value={part.rotationAngleDeg}
              onChange={(event) => onRotationAngleChange(event.target.value)}
              inputMode="decimal"
              data-testid="drum-rotation-angle"
            />
            <span>deg</span>
          </label>
          <label className="rs-subparts-field" data-testid="drum-rotation-range-row">
            <span>Rotation Range</span>
            <span className="rs-subparts-range-inputs">
              <input
                value={part.rotationRangeMinDeg}
                onChange={(event) => onRotationRangeMinChange(event.target.value)}
                inputMode="decimal"
                data-testid="drum-rotation-range-min"
                aria-label="Rotation Range minimum"
              />
              <span>-</span>
              <input
                value={part.rotationRangeMaxDeg}
                onChange={(event) => onRotationRangeMaxChange(event.target.value)}
                inputMode="decimal"
                data-testid="drum-rotation-range-max"
                aria-label="Rotation Range maximum"
              />
            </span>
            <span>deg</span>
          </label>
          {issueFor(issues, "rotation_range_min_deg") ? (
            <p className="rs-subparts-issue">{issueFor(issues, "rotation_range_min_deg")}</p>
          ) : null}
          {issueFor(issues, "rotation_range_max_deg") ? (
            <p className="rs-subparts-issue">{issueFor(issues, "rotation_range_max_deg")}</p>
          ) : null}
          {issueFor(issues, "rotation_angle_deg") ? (
            <p className="rs-subparts-issue">{issueFor(issues, "rotation_angle_deg")}</p>
          ) : null}
        </section>
      ) : null}

      {def.fuelIsotopics ? (
        <section className="rs-subparts-isotopics" data-testid="fuel-isotopics">
          <div className="rs-subparts-section-title">
            ENRICHMENT <span>wt%</span>
          </div>
          <label className="rs-subparts-field">
            <span>U-235</span>
            <input
              value={part.enrichmentWtPct}
              onChange={(event) => onEnrichmentChange(event.target.value)}
              inputMode="decimal"
              data-testid="enrichment-u235"
            />
            <span>wt%</span>
          </label>
          {issueFor(issues, "enrichment_wt_pct") ? (
            <p className="rs-subparts-issue">{issueFor(issues, "enrichment_wt_pct")}</p>
          ) : null}
          {def.enrichmentOptimizer ? (
            <Button
              gated
              gatedReason={OPTIMIZER_UNAVAILABLE}
              title={OPTIMIZER_UNAVAILABLE}
              data-testid="optimize-enrichment"
            >
              Enrichment
            </Button>
          ) : null}
        </section>
      ) : null}

      {def.absorberIsotopics ? (
        <section className="rs-subparts-isotopics" data-testid="absorber-isotopics">
          <div className="rs-subparts-section-title">ABSORBER</div>
          <p>
            {material
              ? "Composition is taken from the cited catalog record."
              : "Assign a cited absorber material to read its composition."}
          </p>
        </section>
      ) : null}
    </aside>
  );
};
