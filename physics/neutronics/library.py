"""Nuclear data library selection from data/nuclear_data_manifest.json (M3-T04).

Every call reloads the manifest and cross_sections.xml fresh from disk; no warm cache is kept.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from physics.materials.sab import available_sab_tables_from_cross_sections_xml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST_PATH = REPO_ROOT / "data" / "nuclear_data_manifest.json"


@dataclass(frozen=True)
class NuclearDataSelection:
    name: str
    role: str
    cross_sections_xml: Path
    sha256: str
    available_sab_tables: frozenset[str]
    manifest_path: Path

    def to_provenance_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "role": self.role,
            "cross_sections_xml": str(self.cross_sections_xml),
            "sha256": self.sha256,
            "manifest_path": str(self.manifest_path),
            "thermal_scattering_table_count": len(self.available_sab_tables),
        }


def select_nuclear_data_library(
    *,
    library_name: str | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> NuclearDataSelection:
    """Load nuclear_data_manifest.json fresh and resolve the requested or primary library."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    libraries = manifest.get("libraries", [])
    if not libraries:
        raise ValueError(f"No libraries listed in nuclear data manifest {manifest_path}")

    chosen = None
    if library_name is None:
        for entry in libraries:
            if entry.get("role") == "primary":
                chosen = entry
                break
        if chosen is None:
            raise ValueError(f"No primary nuclear data library found in {manifest_path}")
    else:
        for entry in libraries:
            if entry.get("name") == library_name:
                chosen = entry
                break
        if chosen is None:
            available = [e.get("name") for e in libraries]
            raise KeyError(
                f"Nuclear data library {library_name!r} not in manifest (available: {available})"
            )

    xml_path = Path(str(chosen["local_path"]))
    if not xml_path.is_file():
        raise FileNotFoundError(
            f"Nuclear data cross_sections.xml for {chosen['name']!r} not found at {xml_path}"
        )
    available_sab = frozenset(available_sab_tables_from_cross_sections_xml(xml_path))
    return NuclearDataSelection(
        name=str(chosen["name"]),
        role=str(chosen.get("role", "")),
        cross_sections_xml=xml_path,
        sha256=str(chosen.get("sha256", "")),
        available_sab_tables=available_sab,
        manifest_path=manifest_path,
    )
