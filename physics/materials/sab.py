"""Automatic S(alpha,beta) thermal scattering attachment (M2-T16).

Section 2.4 binding contract:
- Automatically attach the matching S(alpha,beta) table(s) for every bound moderator/reflector:
  H in H2O, D in D2O, graphite, Be, BeO, H and Zr in ZrH (and H/Y in YH2).
- If a required table is missing from the active nuclear data library, BLOCK the run with a
  clear MissingThermalScatteringError. Never silently fall back to free-gas scattering.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


class MissingThermalScatteringError(RuntimeError):
    """Raised when a required S(alpha,beta) table is absent in the active nuclear data library."""

    def __init__(self, material_id: str, missing_tables: list[str], library_name: str) -> None:
        self.material_id = material_id
        self.missing_tables = missing_tables
        self.library_name = library_name
        super().__init__(
            f"BLOCKED: Material {material_id!r} requires thermal scattering S(alpha,beta) table(s) "
            f"{missing_tables} which are missing from active library {library_name!r}. "
            "Free-gas fallback is forbidden (Section 2.4)."
        )


def required_sab_tables_for_material(record: dict[str, Any]) -> list[str]:
    """Return all mandatory S(alpha,beta) table names declared on a catalog material record."""
    sab = record.get("s_alpha_beta_table", {})
    if not isinstance(sab, dict) or not sab.get("applies"):
        return []
    tables = [str(sab["table"])]
    secondary = (
        record.get("thermophysical_properties", {})
        .get("secondary_sab_table", {})
        .get("value")
    )
    if isinstance(secondary, str) and secondary.strip():
        tables.append(secondary.strip())
    return tables


def available_sab_tables_from_cross_sections_xml(xml_path: Path) -> set[str]:
    """Parse OpenMC cross_sections.xml and return all available thermal scattering table names."""
    tree = ET.parse(xml_path)
    root = tree.getroot()
    tables: set[str] = set()
    for elem in root.findall("library"):
        if elem.attrib.get("type") == "thermal":
            materials = elem.attrib.get("materials", "")
            for tok in materials.split():
                if tok.strip():
                    tables.add(tok.strip())
    return tables


def resolve_sab_tables(
    record: dict[str, Any],
    available_tables: set[str],
    *,
    library_name: str = "active_library",
) -> list[str]:
    """Return verified S(alpha,beta) tables to attach, or raise MissingThermalScatteringError."""
    required = required_sab_tables_for_material(record)
    if not required:
        return []
    missing = [t for t in required if t not in available_tables]
    if missing:
        raise MissingThermalScatteringError(str(record["material_id"]), missing, library_name)
    return required
