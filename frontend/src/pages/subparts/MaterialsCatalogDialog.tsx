import React, { useEffect, useMemo, useState } from "react";
import {
  getMaterial,
  listMaterials,
  type CatalogMaterial,
} from "../../api/materialsCatalogClient";
import { Button } from "../../design-system/Button";

const CATEGORY_TABS: Array<{ id: string; label: string }> = [
  { id: "fuel", label: "Fuels" },
  { id: "clad_structure", label: "Cladding" },
  { id: "moderator", label: "Moderators" },
  { id: "coolant", label: "Coolants" },
  { id: "absorber_burnable_poison", label: "Absorbers" },
  { id: "reflector", label: "Reflectors" },
];

export interface MaterialsCatalogDialogProps {
  open: boolean;
  onClose: () => void;
  onAssign: (material: CatalogMaterial) => void;
}

function cited(material: CatalogMaterial): boolean {
  return Boolean(material.source_citation && material.source_citation.trim() !== "");
}

function compositionEntries(material: CatalogMaterial): Array<{ name: string; fraction: string }> {
  const composition = material.composition ?? material.isotopics_or_composition;
  if (!composition || typeof composition !== "object") {
    return [];
  }
  const entries = (composition as { entries?: unknown }).entries;
  if (!Array.isArray(entries)) {
    return [];
  }
  return entries
    .map((entry) => {
      if (!entry || typeof entry !== "object") {
        return null;
      }
      const row = entry as { constituent?: unknown; fraction?: unknown };
      const name = typeof row.constituent === "string" ? row.constituent : "";
      if (name === "U-238" || name === "U238") {
        return null;
      }
      const fraction =
        typeof row.fraction === "number" ? String(row.fraction) : String(row.fraction ?? "");
      return name ? { name, fraction } : null;
    })
    .filter((row): row is { name: string; fraction: string } => row !== null);
}

export const MaterialsCatalogDialog: React.FC<MaterialsCatalogDialogProps> = ({
  open,
  onClose,
  onAssign,
}) => {
  const [materials, setMaterials] = useState<CatalogMaterial[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("fuel");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<CatalogMaterial | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    let cancelled = false;
    setError(null);
    void listMaterials()
      .then((payload) => {
        if (cancelled) {
          return;
        }
        const citedOnly = payload.materials.filter(cited);
        setMaterials(citedOnly);
        setSelectedId(citedOnly[0]?.material_id ?? citedOnly[0]?.id ?? null);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setMaterials([]);
          setError(err instanceof Error ? err.message : "Catalog request failed.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  useEffect(() => {
    if (!open || !selectedId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    void getMaterial(selectedId)
      .then((material) => {
        if (!cancelled) {
          setDetail(material);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setDetail(materials.find((item) => (item.material_id ?? item.id) === selectedId) ?? null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, selectedId, materials]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return materials.filter((item) => {
      if (item.category !== category) {
        return false;
      }
      if (!q) {
        return true;
      }
      const hay = ((item.name ?? "") + " " + (item.material_id ?? "")).toLowerCase();
      return hay.includes(q);
    });
  }, [materials, category, query]);

  if (!open) {
    return null;
  }

  const selected = detail;

  return (
    <div className="rs-catalog-scrim" data-testid="materials-catalog-dialog">
      <div
        className="rs-catalog-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Materials Catalog"
      >
        <header className="rs-catalog-header">
          <h2>Materials Catalog</h2>
          <Button onClick={onClose} data-testid="catalog-close">
            Close
          </Button>
        </header>
        <div className="rs-catalog-toolbar">
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search cited materials..."
            aria-label="Search cited materials"
            data-testid="catalog-search"
          />
        </div>
        <div className="rs-catalog-tabs" role="tablist">
          {CATEGORY_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              className={category === tab.id ? "is-active" : ""}
              onClick={() => setCategory(tab.id)}
              data-testid={"catalog-tab-" + tab.id}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <div className="rs-catalog-body" data-testid="catalog-body">
          {error ? (
            <p className="rs-catalog-error" data-testid="catalog-error">
              {error}
            </p>
          ) : (
            <table className="rs-catalog-table">
              <thead>
                <tr>
                  <th>Material</th>
                  <th>Category</th>
                  <th>Data source</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((item) => {
                  const id = item.material_id ?? item.id ?? "";
                  return (
                    <tr
                      key={id}
                      className={selectedId === id ? "is-selected" : ""}
                      onClick={() => setSelectedId(id)}
                      data-testid={"catalog-row-" + id}
                    >
                      <td>{item.name}</td>
                      <td>{item.category}</td>
                      <td>{item.source_citation}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          <aside className="rs-catalog-provenance" data-testid="catalog-provenance">
            <h3>Provenance</h3>
            {selected ? (
              <>
                <p data-testid="catalog-selected-name">{selected.name}</p>
                <dl>
                  <div>
                    <dt>Citation</dt>
                    <dd>{selected.source_citation ?? "Unavailable"}</dd>
                  </div>
                  <div>
                    <dt>Page or table</dt>
                    <dd>{selected.source_page_or_table ?? "Unavailable"}</dd>
                  </div>
                  <div>
                    <dt>Date added</dt>
                    <dd>{selected.date_added ?? "Unavailable"}</dd>
                  </div>
                  <div>
                    <dt>Verified by</dt>
                    <dd>{selected.verified_by ?? "Unavailable"}</dd>
                  </div>
                  <div>
                    <dt>Density</dt>
                    <dd>
                      {selected.density?.value != null
                        ? String(selected.density.value) +
                          (selected.density.unit ? " " + selected.density.unit : "")
                        : "Unavailable"}
                    </dd>
                  </div>
                </dl>
                {compositionEntries(selected).length > 0 ? (
                  <ul data-testid="catalog-composition">
                    {compositionEntries(selected).map((row) => (
                      <li key={row.name}>
                        {row.name}: {row.fraction}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </>
            ) : (
              <p>Select a cited material.</p>
            )}
          </aside>
        </div>
        <footer className="rs-catalog-footer">
          <p>Catalog materials only. Custom hand-defined materials disabled.</p>
          <div>
            <Button onClick={onClose}>Cancel</Button>
            <Button
              onClick={() => {
                if (selected) {
                  onAssign(selected);
                }
              }}
              data-testid="catalog-assign"
            >
              Assign Material
            </Button>
          </div>
        </footer>
      </div>
    </div>
  );
};
