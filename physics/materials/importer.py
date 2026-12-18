"""Official-library material importer (M2-T16).

Section 2.4 no-hand-defined-materials rule:
- Users cannot hand-define materials.
- New material families arrive strictly as provenance-checked JSON files from official libraries,
  validated against material.schema.json, sum-to-100%, T/P bounds, non-placeholder citation and
  page/table reference, and registered density correlation / plugin allowlist.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from data.schema_validator import validate_record

from physics.materials.density import CORRELATION_REGISTRY


class MaterialImportError(ValueError):
    """Raised when an imported material JSON fails official-library provenance or schema checks."""


def validate_official_material_for_import(
    source_path: Path,
    *,
    allowed_plugins: set[str] | None = None,
) -> dict[str, Any]:
    """Validate an official-library material JSON file before importing it into the catalog."""
    if not source_path.is_file():
        raise MaterialImportError(f"Source material file does not exist: {source_path}")
    try:
        record = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MaterialImportError(f"Unreadable material JSON {source_path}: {exc}") from exc

    if not isinstance(record, dict):
        raise MaterialImportError("Material JSON root must be an object")

    errors = validate_record(source_path, record)
    if errors:
        raise MaterialImportError(
            f"Material {source_path.name} failed schema/provenance validation: {'; '.join(errors)}"
        )

    # Reject hand-defined / user-override materials in the official catalog
    if record.get("nominal_density_g_cm3", {}).get("verification_status") == "unverified_user_override":
        raise MaterialImportError(
            "Hand-defined or unverified_user_override materials cannot be imported into the catalog (Section 2.4)."
        )

    corr = record["density_correlation"]
    cid = corr["correlation_id"]
    plugin = corr.get("plugin")
    if cid not in CORRELATION_REGISTRY:
        if plugin and allowed_plugins and plugin in allowed_plugins:
            pass
        else:
            raise MaterialImportError(
                f"Correlation {cid!r} is not registered and plugin {plugin!r} is not in allowed_plugins."
            )

    return record


def import_official_material(
    source_path: Path,
    target_catalog_dir: Path,
    *,
    allowed_plugins: set[str] | None = None,
) -> Path:
    """Validate and copy an official-library material JSON into target_catalog_dir."""
    record = validate_official_material_for_import(source_path, allowed_plugins=allowed_plugins)
    target_catalog_dir.mkdir(parents=True, exist_ok=True)
    dest = target_catalog_dir / f"{record['material_id'].replace('.', '_')}.json"
    shutil.copy2(source_path, dest)
    return dest
