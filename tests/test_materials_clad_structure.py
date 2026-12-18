"""Tests for M2-T12 baseline clad and structure catalog provenance and schema compliance."""

from __future__ import annotations

import json
from pathlib import Path

from data.schema_validator import scan_data_tree, validate_record

CLAD_DIR = Path(__file__).resolve().parents[1] / "data" / "materials" / "clad_structure"

REQUIRED_CLAD_FILES = {
    "zircaloy_4.json", "zircaloy_2.json",
    "zirlo.json", "m5.json",
    "ss304.json", "ss304l.json",
    "ss316.json", "ss316l.json",
    "sa508_gr3.json", "sa533b_cl1.json",
    "ht9.json",
    "inconel_718.json", "inconel_600.json",
    "hastelloy_n.json",
    "sic_sic.json",
}


def test_m2_t12_all_clad_structure_present_and_valid() -> None:
    present = {p.name for p in CLAD_DIR.glob("*.json")}
    assert REQUIRED_CLAD_FILES.issubset(present)
    report = scan_data_tree(CLAD_DIR)
    assert report.ok, f"Clad/structure catalog validation failed: {report.failures}"


def test_m2_t12_ranking_basis_explicitly_labeled() -> None:
    for path in sorted(CLAD_DIR.glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        assert rec["category"] == "clad_structure"
        assert "nuclear engineer" in rec["ranking_basis"].lower()
        assert validate_record(path, rec) == []
