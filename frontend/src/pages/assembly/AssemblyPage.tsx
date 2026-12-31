import React, { useEffect, useMemo, useState } from "react";
import {
  PreRunGateError,
  validatePreRunGate,
  type PreRunGateClientOptions,
} from "../../api/prerunGateClient";
import { Button } from "../../design-system/Button";
import { AssemblyViewer } from "../../viewer/AssemblyViewer";
import { ARCHETYPE_CATALOG } from "../archetype/archetypeCatalog";
import { useArchetypeSession } from "../archetype/archetypeSession";
import { GatedActionButton } from "../subparts/GatedActionButton";
import { DESIGN_NAME_FALLBACK, kindDef } from "../subparts/subpartTypes";
import { readDesignName, useSubpartsSession } from "../subparts/subpartsSession";
import "../subparts/subparts.css";
import {
  highlightCell,
  latticeSize,
  placeSelectedPart,
  requestFit,
  selectToolboxPart,
  setLatticeColsText,
  setLatticeRowsText,
  setPitchMmText,
  setViewerTab,
  setViewPreset,
  useAssemblySession,
  type ViewPreset,
} from "./assemblySession";
import { CoreMap } from "./CoreMap";
import { buildAssemblyDesignPayload } from "./designPayload";
import { GeometryChecks, type ChecksState } from "./GeometryChecks";
import { UnitCellPanel } from "./UnitCellPanel";
import "./assembly.css";

const VIEW_PRESETS: { id: ViewPreset; label: string }[] = [
  { id: "iso", label: "Iso" },
  { id: "front", label: "Front" },
  { id: "top", label: "Top" },
  { id: "right", label: "Right" },
];

export interface AssemblyPageProps {
  gateOptions?: PreRunGateClientOptions;
}

export const AssemblyPage: React.FC<AssemblyPageProps> = ({ gateOptions }) => {
  const subparts = useSubpartsSession();
  const assembly = useAssemblySession();
  const archetype = useArchetypeSession();
  const [checks, setChecks] = useState<ChecksState>({ status: "idle" });
  const parts = subparts.parts;
  const designName = readDesignName().trim() || DESIGN_NAME_FALLBACK;
  const size = latticeSize(assembly);
  const selectedPart =
    parts.find((part) => part.id === (assembly.selectedPartId ?? subparts.selectedId)) ??
    parts[0] ??
    null;
  const archetypeLabel =
    ARCHETYPE_CATALOG.find((item) => item.id === archetype.selected)?.name ??
    "Follows Step 7 lattice";

  const payload = useMemo(
    () => buildAssemblyDesignPayload(parts, assembly, archetype.selected),
    [parts, assembly, archetype.selected]
  );
  const payloadKey = payload === null ? "" : JSON.stringify(payload);

  useEffect(() => {
    if (!payloadKey) {
      setChecks({ status: "idle" });
      return;
    }
    const snapshot = JSON.parse(payloadKey) as Record<string, unknown>;
    let cancelled = false;
    setChecks({ status: "pending" });
    void validatePreRunGate(snapshot, gateOptions ?? {})
      .then((report) => {
        if (!cancelled) {
          setChecks({ status: "ready", report });
        }
      })
      .catch((err: unknown) => {
        if (cancelled) {
          return;
        }
        if (err instanceof PreRunGateError && err.code === "transport_error") {
          setChecks({ status: "offline" });
          return;
        }
        if (err instanceof PreRunGateError && err.httpStatus === null) {
          setChecks({ status: "offline" });
          return;
        }
        const message = err instanceof Error ? err.message : "Geometry checks failed.";
        setChecks({ status: "error", message });
      });
    return () => {
      cancelled = true;
    };
  }, [payloadKey, gateOptions]);

  const placedCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const row of assembly.map) {
      for (const cell of row) {
        if (!cell) {
          continue;
        }
        counts.set(cell, (counts.get(cell) ?? 0) + 1);
      }
    }
    return counts;
  }, [assembly.map]);

  return (
    <section
      className="rs-assembly-page"
      data-testid="assembly-page"
      data-built="true"
      data-route-id="assembly"
    >
      <div className="rs-assembly-lead">
        <strong>Assembly</strong>
        <span>
          Drag sub-parts from the toolbox into the vessel, or click a lattice cell to place one.
          Unfilled cells block a run.
        </span>
        <span className="rs-assembly-design" data-testid="assembly-design-name">
          {designName}
        </span>
      </div>

      <div className="rs-assembly-body">
        <aside className="rs-assembly-left">
          <header className="rs-assembly-panel-header">SUB-PARTS TOOLBOX</header>
          <div className="rs-assembly-toolbox" data-testid="subparts-toolbox">
            {parts.length === 0 ? (
              <p className="rs-assembly-muted">Entries come from your Step 8 sub-parts.</p>
            ) : (
              parts.map((part) => (
                <button
                  key={part.id}
                  type="button"
                  className={
                    "rs-assembly-tool" +
                    (assembly.selectedPartId === part.id ? " is-selected" : "")
                  }
                  draggable
                  onDragStart={(event) => {
                    selectToolboxPart(part.id);
                    event.dataTransfer.setData("text/plain", part.id);
                  }}
                  onClick={() => selectToolboxPart(part.id)}
                  data-testid={"toolbox-" + part.id}
                >
                  <strong>{part.name}</strong>
                  <span>
                    {kindDef(part.kind).categoryLabel} / {kindDef(part.kind).label}
                  </span>
                </button>
              ))
            )}
          </div>

          <header className="rs-assembly-panel-header">ASSEMBLY TREE</header>
          <div className="rs-assembly-tree" data-testid="assembly-tree">
            <div className="rs-assembly-tree-row is-selected">Core Lattice (user-defined)</div>
            {parts.map((part) => (
              <div key={part.id} className="rs-assembly-tree-row">
                {part.name + " (" + String(placedCounts.get(part.id) ?? 0) + ")"}
              </div>
            ))}
            {parts.length === 0 ? (
              <p className="rs-assembly-muted">No sub-parts placed.</p>
            ) : null}
          </div>

          <div className="rs-assembly-lattice-fields">
            <label>
              Rows
              <input
                value={assembly.rowsText}
                onChange={(event) => setLatticeRowsText(event.target.value)}
                data-testid="lattice-rows"
                inputMode="numeric"
              />
            </label>
            <label>
              Columns
              <input
                value={assembly.colsText}
                onChange={(event) => setLatticeColsText(event.target.value)}
                data-testid="lattice-cols"
                inputMode="numeric"
              />
            </label>
            <label>
              Pitch (mm)
              <input
                value={assembly.pitchMmText}
                onChange={(event) => setPitchMmText(event.target.value)}
                data-testid="lattice-pitch"
                inputMode="decimal"
              />
            </label>
          </div>

          <GeometryChecks
            state={checks}
            onLocate={(row, col) => highlightCell({ row, col })}
          />
        </aside>

        <div className="rs-assembly-center">
          <header className="rs-assembly-view-header">
            <span>3D VIEWER</span>
            <span data-testid="viewer-design-name">{designName}</span>
          </header>
          <div className="rs-assembly-view-tools">
            <Button
              latched={assembly.viewerTab === "cutaway"}
              onClick={() => setViewerTab("cutaway")}
              data-testid="viewer-tab-cutaway"
            >
              Cutaway
            </Button>
            <Button
              latched={assembly.viewerTab === "exploded"}
              onClick={() => setViewerTab("exploded")}
              data-testid="viewer-tab-exploded"
            >
              Exploded
            </Button>
            <label className="rs-assembly-view-label">
              View
              <select
                value={assembly.viewPreset}
                onChange={(event) => setViewPreset(event.target.value as ViewPreset)}
                data-testid="viewer-preset"
              >
                {VIEW_PRESETS.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <Button onClick={() => requestFit()} data-testid="viewer-fit">
              Fit
            </Button>
            <GatedActionButton
              label="Sector Symmetry (1/N) Post-v2.0"
              title="Sector Symmetry is Post-v2.0."
              testId="sector-symmetry-slot"
            />
          </div>
          <div className="rs-assembly-viewport">
            <div className="rs-assembly-core-plan">
              <header>
                <span>CORE PLAN</span>
                <span>Axial</span>
              </header>
              <CoreMap
                parts={parts}
                map={assembly.map}
                pitchMm={size?.pitchMm ?? null}
                selectedCell={assembly.selectedCell}
                highlightedCell={assembly.highlightedCell}
                compact
                onPlace={placeSelectedPart}
              />
            </div>
            {size ? (
              <AssemblyViewer
                parts={parts}
                map={assembly.map}
                pitchMm={size.pitchMm}
                tab={assembly.viewerTab}
                preset={assembly.viewPreset}
                fitSerial={assembly.fitSerial}
              />
            ) : (
              <div className="rs-assembly-map-empty" data-testid="assembly-viewer-empty">
                Enter lattice rows, columns, and pitch to build the 3D view from your sub-parts.
              </div>
            )}
            <div className="rs-assembly-triad" data-testid="orientation-triad" aria-hidden="true">
              <span className="rs-assembly-triad-axis rs-assembly-triad-z-axis" />
              <span className="rs-assembly-triad-axis rs-assembly-triad-y-axis" />
              <span className="rs-assembly-triad-axis rs-assembly-triad-x-axis" />
              <span className="rs-assembly-triad-z">Z</span>
              <span className="rs-assembly-triad-y">Y</span>
              <span className="rs-assembly-triad-x">X</span>
            </div>
            <footer className="rs-assembly-view-footer" data-testid="viewer-footer">
              {assembly.viewerTab === "cutaway"
                ? "Cutaway | Quarter section | Reactor building: Post-v2.0"
                : "Exploded | 5 axial slices | Reactor building: Post-v2.0"}
            </footer>
          </div>
        </div>

        <aside className="rs-assembly-right">
          <header className="rs-assembly-view-header">
            <span>2D CORE MAP</span>
            <span>
              {size ? size.rows + " x " + size.cols + " | Top view" : "User-defined count | Top view"}
            </span>
          </header>
          <div className="rs-assembly-lattice-banner">
            <span>Lattice: Square</span>
            <span>Counts follow your design</span>
          </div>
          <div
            className="rs-assembly-map-host"
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
            }}
          >
            <CoreMap
              parts={parts}
              map={assembly.map}
              pitchMm={size?.pitchMm ?? null}
              selectedCell={assembly.selectedCell}
              highlightedCell={assembly.highlightedCell}
              onPlace={placeSelectedPart}
            />
          </div>
          <div className="rs-assembly-legend">
            <span>Placed sub-part</span>
            <span>Blank cell</span>
          </div>
          <header className="rs-assembly-view-header">
            <span>UNIT CELL</span>
            <span>Follows Step 7</span>
          </header>
          <UnitCellPanel
            part={selectedPart}
            pitchMm={size?.pitchMm ?? null}
            archetypeLabel={archetypeLabel}
          />
        </aside>
      </div>
    </section>
  );
};
