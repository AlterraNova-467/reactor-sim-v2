"""Tests for M2-T13 moderator, coolant, absorber/burnable poison, and reflector catalogs."""

from __future__ import annotations

import json
from pathlib import Path

from data.schema_validator import scan_data_tree, validate_record

MAT_ROOT = Path(__file__).resolve().parents[1] / "data" / "materials"


def test_m2_t13_catalog_counts_and_schema() -> None:
    expected = {
        "moderators": ("moderator", 9),
        "coolants": ("coolant", 10),
        "absorbers": ("absorber_burnable_poison", 9),
        "reflectors": ("reflector", 12),
    }
    for folder, (category, count) in expected.items():
        cat_dir = MAT_ROOT / folder
        files = sorted(cat_dir.glob("*.json"))
        assert len(files) == count, f"{folder}: expected {count}, got {len(files)}"
        report = scan_data_tree(cat_dir)
        assert report.ok, f"{folder} failed validation: {report.failures}"
        for path in files:
            rec = json.loads(path.read_text(encoding="utf-8"))
            assert rec["category"] == category
            assert validate_record(path, rec) == []


def test_m2_t13_configurable_ranges_and_graphite_densities() -> None:
    h2o = json.loads((MAT_ROOT / "moderators" / "h2o.json").read_text(encoding="utf-8"))
    assert h2o["thermophysical_properties"]["dissolved_boron_range_ppm"]["value"] == [0.0, 4000.0]
    d2o = json.loads((MAT_ROOT / "moderators" / "d2o.json").read_text(encoding="utf-8"))
    assert d2o["thermophysical_properties"]["d2o_purity_range_wt_pct"]["value"] == [99.0, 99.95]
    ig110 = json.loads((MAT_ROOT / "moderators" / "graphite_ig110.json").read_text(encoding="utf-8"))
    gr280 = json.loads((MAT_ROOT / "moderators" / "graphite_gr280.json").read_text(encoding="utf-8"))
    assert ig110["nominal_density_g_cm3"]["value"] == 1.77
    assert gr280["nominal_density_g_cm3"]["value"] == 1.67
    flibe = json.loads((MAT_ROOT / "coolants" / "flibe.json").read_text(encoding="utf-8"))
    assert flibe["thermophysical_properties"]["li7_enrichment_range_at_pct"]["value"] == [92.41, 99.995]
    b4c = json.loads((MAT_ROOT / "absorbers" / "b4c.json").read_text(encoding="utf-8"))
    assert b4c["thermophysical_properties"]["b10_enrichment_range_at_pct"]["value"] == [19.9, 99.0]
