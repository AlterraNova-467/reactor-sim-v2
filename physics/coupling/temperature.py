"""Approved OpenMC windowed-multipole / interpolation temperature treatment (M4-T14)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from physics.coupling.records import WMP_RECORD_ID, ApprovedRecordError, load_approved_record

# Exact approved settings from docs/M4_Correlation_Approval_Record.md item 19
# and Astra approval 4. Loaded values are checked against this dict at runtime.
APPROVED_OPENMC_TEMPERATURE: dict[str, Any] = {
    "method": "interpolation",
    "multipole": True,
    "range": (250.0, 2500.0),
}

WMP_DISABLED_REASON_PHOTON_TRANSPORT = "openmc_disallows_multipole_with_photon_transport"


class TemperatureTreatmentError(ValueError):
    """Raised when the approved temperature treatment cannot be applied."""


def load_wmp_record() -> dict[str, Any]:
    record = load_approved_record(WMP_RECORD_ID)
    params = record.get("parameters")
    if not isinstance(params, dict):
        raise ApprovedRecordError(f"{WMP_RECORD_ID} is missing parameters")
    method = str(params["method"])
    multipole = bool(params["multipole"])
    range_k = params["range_K"]
    approved = {
        "method": method,
        "multipole": multipole,
        "range": (float(range_k[0]), float(range_k[1])),
    }
    if approved != APPROVED_OPENMC_TEMPERATURE:
        raise TemperatureTreatmentError(
            "WMP-TEMPERATURE-TREATMENT parameters do not match the approved "
            "settings.temperature dict"
        )
    if params.get("nearest_temperature_allowed") is not False:
        raise TemperatureTreatmentError("nearest-temperature lookup is not approved")
    return record


def inspect_wmp_availability(cross_sections_xml: Path) -> dict[str, Any]:
    """Inspect whether windowed-multipole data files listed by the library are present."""
    xml_path = Path(cross_sections_xml)
    if not xml_path.is_file():
        raise TemperatureTreatmentError(
            f"cross_sections.xml not found at {xml_path}; WMP availability cannot be assumed"
        )
    tree = ET.parse(xml_path)
    root = tree.getroot()
    listed = 0
    present = 0
    missing: list[str] = []
    base = xml_path.parent
    for library in root.findall("library"):
        lib_type = str(library.attrib.get("type", "")).lower()
        if lib_type != "wmp":
            continue
        listed += 1
        rel = library.attrib.get("path")
        if not rel:
            missing.append("<missing path>")
            continue
        candidate = (base / rel).resolve()
        if candidate.is_file():
            present += 1
        else:
            missing.append(rel)
    wmp_dir = base / "wmp"
    dir_files = 0
    if wmp_dir.is_dir():
        dir_files = sum(1 for path in wmp_dir.iterdir() if path.is_file())
    available = listed > 0 and present == listed and not missing
    return {
        "cross_sections_xml": str(xml_path),
        "wmp_libraries_listed": listed,
        "wmp_files_present": present,
        "wmp_directory_file_count": dir_files,
        "wmp_data_available": available,
        "missing_wmp_files": missing[:20],
    }


def resolve_temperature_treatment(
    *,
    library_name: str,
    cross_sections_xml: Path,
    photon_transport: bool = False,
) -> dict[str, Any]:
    """Return approved OpenMC temperature settings and provenance flags.

    Does not fall back to nearest-temperature lookup. ENDF/B-VIII.0 logs
    wmp_active false with continuous interpolation, as approved. ENDF/B-VII.1
    requires WMP data to be present.
    """
    record = load_wmp_record()
    inspection = inspect_wmp_availability(cross_sections_xml)
    settings = {
        "method": APPROVED_OPENMC_TEMPERATURE["method"],
        "multipole": APPROVED_OPENMC_TEMPERATURE["multipole"],
        "range": APPROVED_OPENMC_TEMPERATURE["range"],
    }
    wmp_disabled_reason: str | None = None
    if photon_transport:
        settings["multipole"] = False
        wmp_disabled_reason = WMP_DISABLED_REASON_PHOTON_TRANSPORT
    wmp_available = bool(inspection["wmp_data_available"])
    library = str(library_name)
    if library == "ENDF/B-VII.1" and not wmp_available and settings["multipole"]:
        raise TemperatureTreatmentError(
            "ENDF/B-VII.1 WMP data is not available in the selected library; "
            "refusing silent fallback from the approved multipole treatment"
        )
    wmp_active = bool(settings["multipole"] and wmp_available)
    if library == "ENDF/B-VIII.0":
        # Approved: official VIII.0 HDF5 library has no WMP sublibrary.
        wmp_active = False
    if wmp_disabled_reason is not None:
        wmp_active = False
    payload: dict[str, Any] = {
        "settings_temperature": settings,
        "temperature_method": settings["method"],
        "multipole_requested": settings["multipole"],
        "temperature_range_K": [settings["range"][0], settings["range"][1]],
        "nuclear_data_library": library,
        "wmp_data_available": wmp_available,
        "wmp_active": wmp_active,
        "nearest_temperature_allowed": False,
        "inspection": inspection,
        "source_citation": record["source_citation"],
        "source_page_or_table": record["source_page_or_table"],
        "approval_record_path": "docs/M4_Correlation_Approval_Record.md item 19",
    }
    if wmp_disabled_reason is not None:
        payload["wmp_disabled_reason"] = wmp_disabled_reason
    return payload


def temperature_range_flags(temperature_K: float, treatment: dict[str, Any]) -> list[dict[str, Any]]:
    lo, hi = treatment["temperature_range_K"]
    if lo <= float(temperature_K) <= hi:
        return []
    return [
        {
            "flag": "out_of_validity_range",
            "correlation": WMP_RECORD_ID,
            "variable": "temperature",
            "value": float(temperature_K),
            "valid_range": [lo, hi],
        }
    ]
