"""Provenance schema and automated provenance scan tests (M1-T08).

Records built inside this module are SCHEMA-TEST STRUCTURAL FIXTURES. Their
values exist only to exercise schema structure. They are not material data or
physics results, and none of them is written into data/.
"""

from __future__ import annotations

import copy
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data import schema_validator as sv
from physics.worker.job_folder import JobFolder

SCHEMA_DIR = REPO_ROOT / "docs" / "schemas"
FIXTURE = "schema-test structural fixture (no material claim)"

SECTION_2_4_FIELDS = [
    "material_id",
    "name",
    "category",
    "rank",
    "ranking_basis",
    "isotopics_or_composition",
    "nominal_density_g_cm3",
    "nominal_temp_K",
    "density_correlation",
    "valid_temp_range_K",
    "valid_pressure_range_MPa",
    "s_alpha_beta_table",
    "source_citation",
    "source_page_or_table",
    "date_added",
    "verified_by",
]


def property_fixture(unit: str) -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for a property-level provenance record."""
    return {
        "value": 1,
        "unit": unit,
        "valid_temp_range_K": [1, 2],
        "valid_pressure_range_MPa": [1, 2],
        "source": FIXTURE,
        "page_or_table_ref": FIXTURE,
        "date_added": "2026-12-17",
        "verification_status": "pending_review",
    }


def material_fixture() -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for material.schema.json (no material values)."""
    return {
        "schema_version": "1.0.0",
        "material_id": "schema-test-structural-fixture",
        "name": FIXTURE,
        "category": "fuel",
        "rank": 1,
        "ranking_basis": FIXTURE,
        "isotopics_or_composition": {
            "basis": "wt%",
            "entries": [
                {
                    "constituent": "schema-test-structural-fixture-a",
                    "fraction": 60,
                    "basis": "wt%",
                    "provenance": property_fixture("wt%"),
                },
                {
                    "constituent": "schema-test-structural-fixture-b",
                    "fraction": 40,
                    "basis": "wt%",
                    "provenance": property_fixture("wt%"),
                },
            ],
        },
        "nominal_density_g_cm3": property_fixture("g/cm^3"),
        "nominal_temp_K": property_fixture("K"),
        "density_correlation": {
            "correlation_id": "schema-test-structural-fixture-correlation",
            "provenance": property_fixture("g/cm^3"),
        },
        "valid_temp_range_K": [1, 2],
        "valid_pressure_range_MPa": [1, 2],
        "s_alpha_beta_table": {"applies": False, "provenance": property_fixture("dimensionless")},
        "source_citation": FIXTURE,
        "source_page_or_table": FIXTURE,
        "date_added": "2026-12-17",
        "verified_by": "pending_nuclear_engineer_review",
    }


def write_json(path: Path, record: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return path


def restore_writable(root: Path) -> None:
    for path in root.rglob("*"):
        if path.is_file():
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


MATERIAL_PATH = Path("data/materials/schema-test-structural-fixture.json")


@pytest.mark.parametrize("name", ["provenance.schema.json", "material.schema.json"])
def test_provenance_schemas_are_valid_draft_2020_12(name: str) -> None:
    schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    Draft202012Validator.check_schema(schema)


def test_provenance_material_schema_requires_all_section_2_4_fields() -> None:
    schema = sv.load_schema("material.schema.json")
    for name in SECTION_2_4_FIELDS:
        assert name in schema["required"], f"material.schema.json does not require {name}"


def test_provenance_property_record_requires_section_0_2_fields() -> None:
    prop = sv.load_schema("provenance.schema.json")["$defs"]["property_provenance"]
    for name in (
        "value",
        "unit",
        "valid_temp_range_K",
        "valid_pressure_range_MPa",
        "date_added",
        "verification_status",
    ):
        assert name in prop["required"]
    alternatives = {tuple(option["required"]) for option in prop["anyOf"]}
    assert ("source",) in alternatives
    assert ("computed_by",) in alternatives
    assert prop["properties"]["verification_status"]["enum"][:3] == [
        "verified",
        "unverified_user_override",
        "extrapolated",
    ]


def test_provenance_structural_fixtures_validate() -> None:
    assert sv.schema_errors("material.schema.json", material_fixture()) == []
    assert sv.validate_record(MATERIAL_PATH, material_fixture()) == []
    computed = property_fixture("g/cm^3")
    del computed["source"]
    computed["computed_by"] = "schema-test structural fixture module"
    assert sv.schema_errors_for_property(computed) == []


def test_provenance_property_record_without_source_or_computed_by_fails_schema() -> None:
    record = property_fixture("g/cm^3")
    del record["source"]
    assert sv.schema_errors_for_property(record)


def test_provenance_shipped_data_tree_passes_scan() -> None:
    report = sv.scan_data_tree(REPO_ROOT / "data")
    assert report.ok, report.failures


def test_provenance_shipped_data_tree_contains_no_material_values() -> None:
    data_files = [p for p in (REPO_ROOT / "data").rglob("*") if p.is_file()]
    json_files = [p for p in data_files if p.suffix == ".json"]
    assert json_files == [], f"M1 must not ship material values, found {json_files}"


def test_provenance_scan_accepts_complete_fixture_record(tmp_path: Path) -> None:
    write_json(tmp_path / "materials" / "fixture.json", material_fixture())
    report = sv.scan_data_tree(tmp_path)
    assert report.ok, report.failures
    assert len(report.scanned_files) == 1


def test_provenance_scan_rejects_material_missing_source_and_computed_by(tmp_path: Path) -> None:
    record = material_fixture()
    del record["nominal_density_g_cm3"]["source"]
    write_json(tmp_path / "materials" / "fixture.json", record)
    report = sv.scan_data_tree(tmp_path)
    assert not report.ok
    messages = next(iter(report.failures.values()))
    assert any("lacks provenance metadata" in m for m in messages), messages


def test_provenance_scan_rejects_nested_composition_entry_without_provenance_source(
    tmp_path: Path,
) -> None:
    record = material_fixture()
    del record["isotopics_or_composition"]["entries"][1]["provenance"]["source"]
    write_json(tmp_path / "materials" / "fixture.json", record)
    assert not sv.scan_data_tree(tmp_path).ok


@pytest.mark.parametrize("missing", SECTION_2_4_FIELDS)
def test_provenance_scan_rejects_material_missing_section_2_4_field(
    tmp_path: Path, missing: str
) -> None:
    record = material_fixture()
    del record[missing]
    write_json(tmp_path / "materials" / "fixture.json", record)
    assert not sv.scan_data_tree(tmp_path).ok


def test_provenance_scan_rejects_null_placeholder_and_bad_composition_sum(tmp_path: Path) -> None:
    record = material_fixture()
    record["nominal_density_g_cm3"]["value"] = None
    write_json(tmp_path / "materials" / "null.json", record)
    assert not sv.scan_data_tree(tmp_path).ok

    record = material_fixture()
    record["isotopics_or_composition"]["entries"][1]["fraction"] = 30
    other = tmp_path / "sum"
    write_json(other / "materials" / "sum.json", record)
    report = sv.scan_data_tree(other)
    assert not report.ok
    assert any("sum to" in m for m in next(iter(report.failures.values())))


def test_provenance_scan_rejects_constant_without_provenance(tmp_path: Path) -> None:
    write_json(
        tmp_path / "constants" / "fixture.json",
        {"constant_id": "schema-test-structural-fixture", "value": 1, "unit": "dimensionless"},
    )
    assert not sv.scan_data_tree(tmp_path).ok
    good = property_fixture("dimensionless")
    write_json(tmp_path / "constants" / "fixture.json", good)
    assert sv.scan_data_tree(tmp_path).ok


def test_provenance_command_line_exit_codes(tmp_path: Path) -> None:
    write_json(tmp_path / "materials" / "fixture.json", material_fixture())
    assert sv.main(["schema_validator", str(tmp_path)]) == 0
    bad = material_fixture()
    del bad["verified_by"]
    write_json(tmp_path / "materials" / "fixture.json", bad)
    assert sv.main(["schema_validator", str(tmp_path)]) == 1


def test_provenance_python_job_folder_archive_validates(tmp_path: Path) -> None:
    folder = JobFolder.initialize(
        tmp_path,
        run_id="provenance-py-01",
        input_design={"schema_version": "1.0.0", "fixture": "schema-test structural fixture"},
    )
    try:
        record = json.loads(folder.provenance_path.read_text(encoding="utf-8"))
        assert sv.schema_errors("provenance.schema.json", record) == []
        assert record["run_id"] == "provenance-py-01"
        assert record["execution_state"] == "initialized"
        assert record["input_design_sha256"] == folder.verify_input_design_hash()[1]
        assert record["created_utc"].endswith("Z")
        assert record["hardware"]
        assert record["toolchain_versions"]
        executed = copy.deepcopy(record)
        executed["execution_state"] = "executed"
        assert sv.schema_errors("provenance.schema.json", executed), (
            "executed archive without solver metadata must fail"
        )
    finally:
        restore_writable(tmp_path)


def test_provenance_rust_job_folder_archive_validates(tmp_path: Path) -> None:
    """Build and run the Rust job_folder tests, which export the provenance.json they wrote."""
    import shutil
    import subprocess

    pre_exported = os.environ.get("RSV2_PROVENANCE_EXPORT_DIR")
    if pre_exported and (Path(pre_exported) / "provenance.json").is_file():
        record = json.loads((Path(pre_exported) / "provenance.json").read_text(encoding="utf-8"))
        assert sv.schema_errors("provenance.schema.json", record) == []
        assert record["execution_state"] == "initialized"
        return
    cargo = shutil.which("cargo")
    if cargo is None:
        pytest.skip("cargo is not on PATH in this environment; run cargo test --locked separately")
    export_dir = tmp_path / "rust-export"
    env = dict(os.environ, RSV2_PROVENANCE_EXPORT_DIR=str(export_dir))
    completed = subprocess.run(
        [cargo, "test", "--locked", "--test", "job_folder"],
        check=False,
        cwd=REPO_ROOT / "src-tauri",
        env=env,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    exported = export_dir / "provenance.json"
    assert exported.is_file(), "Rust job_folder test did not export provenance.json"
    record = json.loads(exported.read_text(encoding="utf-8"))
    assert sv.schema_errors("provenance.schema.json", record) == []
    assert record["execution_state"] == "initialized"


def test_provenance_initialized_archive_rejects_placeholder_solver_fields() -> None:
    record = {
        "schema_version": "1.0.0",
        "run_id": "schema-test-structural-fixture-run",
        "execution_state": "initialized",
        "hardware": {"fixture": FIXTURE},
        "input_design_sha256": "0" * 64,
        "created_utc": "2026-12-17T23:00:00Z",
        "toolchain_versions": {"fixture": "schema-test"},
        "solver": None,
    }
    assert sv.schema_errors("provenance.schema.json", record)
