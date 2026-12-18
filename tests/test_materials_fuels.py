"""Tests for M2-T11 baseline fuels catalog provenance and schema compliance."""

from __future__ import annotations

import json
from pathlib import Path

from data.schema_validator import scan_data_tree, validate_record

FUELS_DIR = Path(__file__).resolve().parents[1] / "data" / "materials" / "fuels"

REQUIRED_FUEL_FILES = {
    "uo2.json",
    "un.json",
    "uc.json",
    "u10zr.json",
    "triso_uo2_kernel.json",
    "triso_uco_kernel.json",
    "triso_buffer_pyc.json",
    "triso_ipyc.json",
    "triso_sic.json",
    "triso_opyc.json",
    "mox.json",
    "flibe_uf4.json",
}


def test_m2_t11_all_baseline_fuels_present_and_valid() -> None:
    present = {p.name for p in FUELS_DIR.glob("*.json")}
    assert REQUIRED_FUEL_FILES.issubset(present)
    report = scan_data_tree(FUELS_DIR)
    assert report.ok, f"Fuel catalog validation failed: {report.failures}"
    assert len(report.scanned_files) >= len(REQUIRED_FUEL_FILES)


def test_m2_t11_fuels_provenance_fields_and_category() -> None:
    for path in sorted(FUELS_DIR.glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        assert rec["category"] == "fuel"
        assert rec["source_citation"].strip()
        assert rec["source_page_or_table"].strip()
        assert validate_record(path, rec) == []
