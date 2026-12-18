"""Loader for Reactor Sim v2 provenance-checked JSON material catalogs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
MATERIALS_DIR = REPO_ROOT / "data" / "materials"

CATALOG_CATEGORIES = (
    "fuels",
    "clad_structure",
    "moderators",
    "coolants",
    "absorbers",
    "reflectors",
)


def load_all_materials(root: Path = MATERIALS_DIR) -> dict[str, dict[str, Any]]:
    """Load every catalog material JSON record keyed by material_id."""
    records: dict[str, dict[str, Any]] = {}
    for folder in CATALOG_CATEGORIES:
        cat_dir = root / folder
        if not cat_dir.is_dir():
            continue
        for path in sorted(cat_dir.glob("*.json")):
            rec = json.loads(path.read_text(encoding="utf-8"))
            mid = rec["material_id"]
            if mid in records:
                raise ValueError(f"Duplicate material_id {mid!r} in {path}")
            records[mid] = rec
    return records


def load_material(material_id: str, root: Path = MATERIALS_DIR) -> dict[str, Any]:
    """Return one catalog material record by material_id."""
    catalog = load_all_materials(root)
    if material_id not in catalog:
        raise KeyError(f"Material {material_id!r} not found in catalog at {root}")
    return catalog[material_id]
