import React, { useEffect, useMemo, useState } from "react";
import {
  getMaterial,
  type CatalogMaterial,
} from "../../api/materialsCatalogClient";
import { Button } from "../../design-system/Button";
import { useRouter } from "../../shell/router";
import { GatedActionButton } from "./GatedActionButton";
import { LivePreview } from "./LivePreview";
import { MaterialsCatalogDialog } from "./MaterialsCatalogDialog";
import { PropertySlab } from "./PropertySlab";
import {
  DESIGN_NAME_FALLBACK,
  SUBPART_KINDS,
  kindDef,
  type SubpartKind,
} from "./subpartTypes";
import {
  createSubpart,
  deleteSubpart,
  duplicateSubpart,
  selectSubpart,
  updateGeometryField,
  updateSubpart,
  useSubpartsSession,
} from "./subpartsSession";
import { validateSubpart } from "./validation";
import "./subparts.css";

export const SubpartsPage: React.FC = () => {
  const { navigate } = useRouter();
  const session = useSubpartsSession();
  const [filter, setFilter] = useState("");
  const [previewMode, setPreviewMode] = useState<"2d" | "3d">("2d");
  const [zoomPct, setZoomPct] = useState(100);
  const [catalogOpen, setCatalogOpen] = useState(false);
  const [newOpen, setNewOpen] = useState(false);
  const [newKind, setNewKind] = useState<SubpartKind>("fuel_pellet");
  const [newName, setNewName] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [material, setMaterial] = useState<CatalogMaterial | null>(null);

  const selected = session.parts.find((part) => part.id === session.selectedId) ?? null;
  const issues = selected ? validateSubpart(selected) : [];
  const visibleIssues = issues.filter((issue) => !issue.message.endsWith(" is required."));
  const designName = session.designName.trim() || DESIGN_NAME_FALLBACK;

  const visibleParts = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) {
      return session.parts;
    }
    return session.parts.filter((part) => part.name.toLowerCase().includes(q));
  }, [session.parts, filter]);

  useEffect(() => {
    if (!selected?.materialId) {
      setMaterial(null);
      return;
    }
    let cancelled = false;
    void getMaterial(selected.materialId)
      .then((record) => {
        if (!cancelled) {
          setMaterial(record);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setMaterial(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selected?.materialId]);

  const allValid =
    session.parts.length > 0 && session.parts.every((part) => validateSubpart(part).length === 0);

  return (
    <section
      className="rs-subparts-page"
      data-testid="subparts-page"
      data-built="true"
      data-route-id="subparts"
    >
      <div className="rs-subparts-actions">
        <Button
          onClick={() => selected && duplicateSubpart(selected.id)}
          data-testid="duplicate-subpart"
        >
          Duplicate
        </Button>
        <Button
          onClick={() => selected && setDeleteOpen(true)}
          data-testid="delete-subpart"
        >
          Delete
        </Button>
        <p className="rs-subparts-lead">
          Define each sub-part: its geometry, cited material and fuel isotopics. Then continue to
          Assembly.
        </p>
        <Button onClick={() => setCatalogOpen(true)} data-testid="toolbar-materials-catalog">
          Materials Catalog
        </Button>
        <span className="rs-subparts-crumb">
          {designName}
          {selected ? "  /  " + selected.name : ""}
        </span>
      </div>

      <div className="rs-subparts-body">
        <aside className="rs-subparts-list" data-testid="subparts-list">
          <header className="rs-subparts-panel-header">
            <span>SUB-PARTS</span>
            <span data-testid="subparts-count">{session.parts.length}</span>
          </header>
          <input
            className="rs-subparts-filter"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            placeholder="Filter sub-parts..."
            aria-label="Filter sub-parts"
          />
          <div className="rs-subparts-cards">
            {visibleParts.map((part) => (
              <button
                key={part.id}
                type="button"
                className={
                  "rs-subparts-card" + (part.id === session.selectedId ? " is-selected" : "")
                }
                onClick={() => selectSubpart(part.id)}
                data-testid={"subpart-card-" + part.id}
              >
                <strong>{part.name}</strong>
                <span>
                  {kindDef(part.kind).categoryLabel} / {kindDef(part.kind).label}
                </span>
              </button>
            ))}
            <button
              type="button"
              className="rs-subparts-card rs-subparts-new"
              onClick={() => {
                setNewName("");
                setNewKind("fuel_pellet");
                setNewOpen(true);
              }}
              data-testid="new-subpart"
            >
              + New Sub-part
            </button>
          </div>
          <div className="rs-subparts-used-in">
            <div className="rs-subparts-section-title">USED IN</div>
            <p>Not used in an assembly yet.</p>
            <p>{designName}</p>
          </div>
        </aside>

        <div className="rs-subparts-center">
          <div className="rs-subparts-preview" data-testid="live-preview">
            <header className="rs-subparts-panel-header">
              <span>LIVE PREVIEW</span>
              <span className="rs-subparts-preview-toggle">
                <Button
                  latched={previewMode === "2d"}
                  onClick={() => setPreviewMode("2d")}
                  data-testid="preview-mode-2d"
                >
                  2D
                </Button>
                <Button
                  latched={previewMode === "3d"}
                  onClick={() => setPreviewMode("3d")}
                  data-testid="preview-mode-3d"
                >
                  3D
                </Button>
              </span>
            </header>
            <div className="rs-subparts-preview-canvas">
              <LivePreview part={selected} mode={previewMode} zoomPct={zoomPct} />
            </div>
            <div className="rs-subparts-preview-tools">
              <Button onClick={() => setZoomPct((value) => Math.max(50, value - 10))}>-</Button>
              <span>{zoomPct}%</span>
              <Button onClick={() => setZoomPct((value) => Math.min(200, value + 10))}>+</Button>
              <Button onClick={() => setZoomPct(100)}>Fit</Button>
              <span>Units: mm</span>
            </div>
          </div>
        </div>

        <PropertySlab
          part={selected}
          material={material}
          issues={visibleIssues}
          onNameChange={(name) => selected && updateSubpart(selected.id, { name })}
          onGeometryChange={(key, value) =>
            selected && updateGeometryField(selected.id, key, value)
          }
          onEnrichmentChange={(value) =>
            selected && updateSubpart(selected.id, { enrichmentWtPct: value })
          }
          onRotationAngleChange={(value) =>
            selected && updateSubpart(selected.id, { rotationAngleDeg: value })
          }
          onRotationRangeMinChange={(value) =>
            selected && updateSubpart(selected.id, { rotationRangeMinDeg: value })
          }
          onRotationRangeMaxChange={(value) =>
            selected && updateSubpart(selected.id, { rotationRangeMaxDeg: value })
          }
          onOpenCatalog={() => setCatalogOpen(true)}
        />
      </div>

      <footer className="rs-subparts-footer">
        <span data-testid="subpart-check-status">
          {selected
            ? issues.length === 0
              ? "Sub-part checks valid"
              : "Sub-part checks incomplete"
            : "No sub-part selected"}
        </span>
        {allValid ? (
          <Button
            onClick={() => navigate("/assembly", "continue-assembly")}
            data-testid="continue-assembly"
          >
            Continue to Assembly
          </Button>
        ) : (
          <GatedActionButton
            label="Continue to Assembly"
            title="Every sub-part needs valid geometry, a cited material, and required isotopics."
            testId="continue-assembly"
          />
        )}
      </footer>

      {newOpen ? (
        <div className="rs-catalog-scrim" data-testid="new-subpart-dialog">
          <div className="rs-new-dialog" role="dialog" aria-label="New Sub-part">
            <h2>New Sub-part</h2>
            <label>
              Type
              <select
                value={newKind}
                onChange={(event) => setNewKind(event.target.value as SubpartKind)}
                data-testid="new-subpart-kind"
              >
                {SUBPART_KINDS.map((item) => (
                  <option key={item.kind} value={item.kind}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Name
              <input
                value={newName}
                onChange={(event) => setNewName(event.target.value)}
                data-testid="new-subpart-name"
              />
            </label>
            <div className="rs-new-dialog-actions">
              <Button onClick={() => setNewOpen(false)}>Cancel</Button>
              <Button
                onClick={() => {
                  createSubpart(newKind, newName);
                  setNewOpen(false);
                }}
                data-testid="new-subpart-create"
              >
                Create
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      {deleteOpen && selected ? (
        <div className="rs-catalog-scrim" data-testid="delete-confirm-dialog">
          <div className="rs-new-dialog" role="dialog" aria-label="Delete sub-part">
            <h2>Delete sub-part</h2>
            <p>{"Delete " + selected.name + " from this design?"}</p>
            <div className="rs-new-dialog-actions">
              <Button onClick={() => setDeleteOpen(false)}>Cancel</Button>
              <Button
                onClick={() => {
                  deleteSubpart(selected.id);
                  setDeleteOpen(false);
                }}
                data-testid="delete-confirm"
              >
                Delete
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      <MaterialsCatalogDialog
        open={catalogOpen}
        onClose={() => setCatalogOpen(false)}
        onAssign={(record) => {
          if (selected) {
            updateSubpart(selected.id, {
              materialId: record.material_id ?? record.id,
            });
          }
          setMaterial(record);
          setCatalogOpen(false);
        }}
      />
    </section>
  );
};
