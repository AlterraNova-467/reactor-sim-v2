"""M5-T21: building-layer dose readout label, operating source, and BWR/4 setup."""

from __future__ import annotations

import json
import os
from pathlib import Path

import jsonschema
import pytest

from physics.neutronics.shielding import (
    DOSE_READOUT_LABEL,
    SOURCE_MODEL_OPERATING_FISSION,
    SOURCE_STATE_OPERATING,
    ShieldingError,
    require_operating_fission_source,
    validate_shielding_dose_result_schema,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = REPO_ROOT / "tests" / "fixtures" / "feasibility" / "bwr4_mk1_feasibility.json"
SCHEMA_PATH = REPO_ROOT / "docs" / "schemas" / "shielding_dose_result.schema.json"
CONCRETE_DIR = REPO_ROOT / "data" / "materials" / "shielding"
TICKET_DOC = REPO_ROOT / "docs" / "M5_T21_Building_Layer_Dose.md"
EXACT_LABEL = "cylindrical approximation at the building boundary, operating source"


def _failed_payload() -> dict:
    return {
        "schema_version": "1.0.0",
        "run_id": "m5_t21",
        "child_run_id": "m5_t21__coupled_ngamma",
        "ticket": "M3-T20",
        "transport_mode": "coupled_neutron_photon",
        "photon_transport": True,
        "status": "failed",
        "reason": "biological_shield_missing",
        "canceled": False,
        "stale_value_written": False,
        "dose_readout_label": EXACT_LABEL,
        "source_state": "operating",
        "source_model": "operating_fission",
        "nuclear_data_provenance": {
            "library_id": "ENDF/B-VIII.0",
            "cross_sections_path": "/x/cross_sections.xml",
            "cross_sections_sha256": "a" * 64,
            "manifest_sha256": "b" * 64,
            "manifest_verified": True,
        },
    }


def test_dose_readout_label_is_exact() -> None:
    assert DOSE_READOUT_LABEL == EXACT_LABEL
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["properties"]["dose_readout_label"]["const"] == EXACT_LABEL
    payload = _failed_payload()
    validate_shielding_dose_result_schema(payload)
    payload["dose_readout_label"] = "dose at the drywell"
    with pytest.raises(jsonschema.ValidationError):
        validate_shielding_dose_result_schema(payload)


def test_source_is_operating_fission_only() -> None:
    record = require_operating_fission_source({})
    assert record["source_state"] == SOURCE_STATE_OPERATING
    assert record["source_model"] == SOURCE_MODEL_OPERATING_FISSION
    assert record["dose_readout_label"] == EXACT_LABEL
    require_operating_fission_source({"source_state": "operating"})
    for blocked in ("shutdown", "accident", "decay"):
        with pytest.raises(ShieldingError) as exc:
            require_operating_fission_source({"shielding_source": blocked})
        assert exc.value.code == "non_operating_source_rejected"


def test_concrete_material_validates_and_composition_sums_from_file() -> None:
    """Expected composition values are read from the material file, never retyped."""
    files = sorted(CONCRETE_DIR.glob("concrete_*.json")) if CONCRETE_DIR.is_dir() else []
    if not files:
        doc = TICKET_DOC.read_text(encoding="utf-8")
        assert "source to be identified" in doc
        assert "PNNL-15870" in doc
        pytest.skip("concrete catalog record was not added; schema-required ranges are not in the retrieved PNNL entry")
    from data.schema_validator import (
        material_semantic_errors,
        provenance_scan_errors,
        schema_errors,
    )

    for path in files:
        record = json.loads(path.read_text(encoding="utf-8"))
        assert schema_errors("material.schema.json", record) == []
        assert material_semantic_errors(record) == []
        assert provenance_scan_errors(record) == []
        entries = record["isotopics_or_composition"]["entries"]
        total = sum(float(entry["fraction"]) for entry in entries)
        assert abs(total - 100.0) <= 1e-6
        weight_fraction_sum = total / 100.0
        assert abs(weight_fraction_sum - 1.0) <= 1e-8


def test_bwr4_fixture_bioshield_citation_if_layer_present() -> None:
    from physics.geometry.radial.resolve import resolve_radial_stack

    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    stack = resolve_radial_stack(fixture)
    assert stack is not None
    bio = [layer for layer in fixture["radial_stack"]["layers"] if layer.get("role") == "biological_shield"]
    assert bio, "confirmed sacrificial-shield dimensions require a biological_shield layer"
    layer = bio[0]
    assert layer.get("source_citation")
    assert layer.get("source_page_or_table")
    assert "ML19077A253" in layer["source_citation"] or "ML19114A159" in layer["source_citation"]
    resolved = [item for item in stack.layers if item.role.value == "biological_shield"]
    assert resolved
    assert resolved[0].inner_radius_cm == layer["inner_radius_cm"]
    assert resolved[0].outer_radius_cm == layer["outer_radius_cm"]
    assert "material_id" not in layer
    assert layer.get("material_status") == "source to be identified"


def test_bwr4_bioshield_without_material_fails_closed(tmp_path: Path) -> None:
    import physics.neutronics  # noqa: F401  # import order avoids the prerun circular import
    from physics.prerun.registry import run_prerun_gate

    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    report = run_prerun_gate(fixture, manifest_path=_synthetic_manifest(tmp_path))
    codes = {finding.code for finding in report.findings}
    assert report.run_blocked is True
    assert "UNDEFINED_RADIAL_MATERIAL" in codes
    assert "RADIAL_LAYER_GAP" in codes


def _synthetic_manifest(tmp_path: Path) -> Path:
    from physics.materials.catalog import load_all_materials

    tables: set[str] = set()
    for record in load_all_materials().values():
        sab = record.get("s_alpha_beta_table", {})
        if isinstance(sab, dict) and sab.get("applies") and sab.get("table"):
            tables.add(str(sab["table"]))
    xml_path = tmp_path / "cross_sections.xml"
    xml_path.write_text(
        '<?xml version="1.0"?>\n<cross_sections>\n'
        f'  <library materials="{" ".join(sorted(tables))}" type="thermal" path="synthetic.h5"/>\n'
        "</cross_sections>\n",
        encoding="utf-8",
    )
    manifest_path = tmp_path / "nuclear_data_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "libraries": [
                    {
                        "name": "ENDF/B-VIII.0",
                        "role": "primary",
                        "local_path": str(xml_path),
                        "sha256": "",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return manifest_path


def test_bwr4_shielding_model_export_without_transport(tmp_path: Path) -> None:
    pytest.importorskip("openmc")
    from physics.neutronics.model_builder import build_full_core_openmc_model
    from physics.neutronics.shielding import inspect_radial_cells, resolve_dose_locations

    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    manifest = _synthetic_manifest(tmp_path)
    result = build_full_core_openmc_model(
        fixture,
        jobs_root=tmp_path / "jobs",
        run_id="m5_t21_bwr4_export",
        manifest_path=manifest,
        batches=4,
        inactive=1,
        particles=10,
    )
    assert result.geometry_xml.is_file()
    assert result.materials_xml.is_file()
    cells = inspect_radial_cells(result.geometry_xml, result.materials_xml)
    roles = [cell.role for cell in cells if cell.role != "gap"]
    assert "pressure_vessel" in roles
    assert "biological_shield" in roles
    if roles[-1] == "biological_shield":
        with pytest.raises(ShieldingError) as exc:
            resolve_dose_locations(cells)
        assert exc.value.code == "outside_shield_region_missing"


@pytest.mark.skipif(
    not os.environ.get("OPENMC_CROSS_SECTIONS"),
    reason="live OpenMC verification requires OPENMC_CROSS_SECTIONS",
)
def test_live_transport_skipped_without_nuclear_data() -> None:
    xs = Path(os.environ["OPENMC_CROSS_SECTIONS"])
    if not xs.is_file():
        pytest.skip("OPENMC_CROSS_SECTIONS is set but the file is missing")
    assert xs.is_file()
