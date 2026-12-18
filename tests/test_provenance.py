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
        "verification_status": "verified",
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
        "verified_by": "schema-test structural fixture reviewer",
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
    assert prop["properties"]["verification_status"]["enum"] == [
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


def test_provenance_shipped_data_tree_all_records_have_verified_provenance() -> None:
    data_files = [p for p in (REPO_ROOT / "data").rglob("*") if p.is_file()]
    json_files = [p for p in data_files if p.suffix == ".json"]
    assert len(json_files) >= 1, "M2 material catalog JSON records expected under data/"
    from data.schema_validator import scan_data_tree
    report = scan_data_tree(REPO_ROOT / "data")
    assert report.ok, f"Provenance scan failed on data/: {report.failures}"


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


EXECUTION_FIELDS = ["solver", "version", "library", "seed", "batches", "particles"]
SPEC_STATUSES = ["verified", "unverified_user_override", "extrapolated"]


def initialized_archive_fixture() -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for an initialized run-archive provenance.json."""
    return {
        "schema_version": "1.0.0",
        "run_id": "schema-test-structural-fixture-run",
        "execution_state": "initialized",
        "hardware": {"fixture": FIXTURE},
        "input_design_sha256": "0" * 64,
        "created_utc": "2026-12-17T23:00:00Z",
        "toolchain_versions": {"fixture": "schema-test"},
    }


def executed_archive_fixture() -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for an executed run-archive provenance.json."""
    record = initialized_archive_fixture()
    record.update(
        {
            "execution_state": "executed",
            "solver": "schema-test-structural-fixture-solver",
            "version": "schema-test-structural-fixture-version",
            "library": "schema-test-structural-fixture-library",
            "seed": 1,
            "batches": 1,
            "particles": 1,
        }
    )
    return record


def walk_dicts(node: Any):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk_dicts(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_dicts(value)


# B2: pending_review removed from every shipped schema; scan hard-fails on pre-sign-off markers.


def test_provenance_no_shipped_schema_allows_pending_review() -> None:
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        for node in walk_dicts(schema):
            enum = node.get("enum")
            if isinstance(enum, list):
                assert "pending_review" not in enum, f"{path.name} still allows pending_review"
            assert node.get("const") != "pending_review", f"{path.name} still allows pending_review"
    design_status = sv.load_schema("design.schema.json")["$defs"]["material_reference"]["properties"][
        "provenance"
    ]["properties"]["verification_status"]["enum"]
    assert design_status == SPEC_STATUSES


def test_provenance_material_verified_by_description_has_no_pending_marker() -> None:
    text = (SCHEMA_DIR / "material.schema.json").read_text(encoding="utf-8")
    schema = json.loads(text)
    assert "pending_nuclear_engineer_review" not in schema["properties"]["verified_by"]["description"]


@pytest.mark.parametrize("status", ["pending_review", "approved"])
def test_provenance_property_record_rejects_non_spec_verification_status(status: str) -> None:
    record = property_fixture("g/cm^3")
    record["verification_status"] = status
    assert sv.schema_errors_for_property(record)


@pytest.mark.parametrize("status", SPEC_STATUSES)
def test_provenance_property_record_accepts_spec_verification_statuses(status: str) -> None:
    record = property_fixture("g/cm^3")
    record["verification_status"] = status
    assert sv.schema_errors_for_property(record) == []


def test_provenance_scan_hard_fails_on_pending_review_status(tmp_path: Path) -> None:
    record = material_fixture()
    record["nominal_density_g_cm3"]["verification_status"] = "pending_review"
    write_json(tmp_path / "materials" / "fixture.json", record)
    report = sv.scan_data_tree(tmp_path)
    assert not report.ok
    assert any("pending_review" in m for m in next(iter(report.failures.values())))


def test_provenance_scan_hard_fails_on_pending_reviewer_marker(tmp_path: Path) -> None:
    record = material_fixture()
    record["verified_by"] = "pending_nuclear_engineer_review"
    errors = sv.validate_record(MATERIAL_PATH, record)
    assert any("pending_nuclear_engineer_review" in m for m in errors), errors
    write_json(tmp_path / "materials" / "fixture.json", record)
    assert not sv.scan_data_tree(tmp_path).ok


def test_provenance_scan_hard_fails_on_pending_marker_in_generic_record(tmp_path: Path) -> None:
    write_json(tmp_path / "benchmarks" / "fixture.json", {"verification_status": "pending_review"})
    assert not sv.scan_data_tree(tmp_path).ok


# B3: page or table reference required whenever a source citation is present.


def test_provenance_property_source_requires_page_or_table_ref() -> None:
    record = property_fixture("g/cm^3")
    del record["page_or_table_ref"]
    assert sv.schema_errors_for_property(record)


def test_provenance_property_source_citation_requires_source_page_or_table() -> None:
    record = property_fixture("g/cm^3")
    del record["source"]
    del record["page_or_table_ref"]
    record["source_citation"] = FIXTURE
    assert sv.schema_errors_for_property(record)
    record["source_page_or_table"] = FIXTURE
    assert sv.schema_errors_for_property(record) == []


def test_provenance_property_computed_by_only_is_exempt_from_page_reference() -> None:
    record = property_fixture("g/cm^3")
    del record["source"]
    del record["page_or_table_ref"]
    record["computed_by"] = "schema-test structural fixture module"
    assert sv.schema_errors_for_property(record) == []


def test_provenance_material_nested_property_source_requires_page_or_table_ref() -> None:
    record = material_fixture()
    del record["isotopics_or_composition"]["entries"][0]["provenance"]["page_or_table_ref"]
    assert sv.schema_errors("material.schema.json", record)


# B4: material.schema.json covers materials only; constants use property_provenance.


def test_provenance_material_category_excludes_constant() -> None:
    enum = sv.load_schema("material.schema.json")["properties"]["category"]["enum"]
    assert "constant" not in enum
    assert enum == [
        "fuel",
        "clad_structure",
        "moderator",
        "coolant",
        "absorber_burnable_poison",
        "reflector",
    ]
    record = material_fixture()
    record["category"] = "constant"
    assert sv.schema_errors("material.schema.json", record)


def test_provenance_constant_validated_as_property_provenance(tmp_path: Path) -> None:
    incomplete = property_fixture("dimensionless")
    del incomplete["date_added"]
    write_json(tmp_path / "constants" / "fixture.json", incomplete)
    report = sv.scan_data_tree(tmp_path)
    assert not report.ok
    assert any("date_added" in m for m in next(iter(report.failures.values())))
    partial = {"constant_id": "schema-test-structural-fixture", "source": FIXTURE}
    write_json(tmp_path / "constants" / "fixture.json", partial)
    assert not sv.scan_data_tree(tmp_path).ok
    write_json(tmp_path / "constants" / "fixture.json", property_fixture("dimensionless"))
    assert sv.scan_data_tree(tmp_path).ok


# B5: initialized archives forbid the six execution fields; placeholder strings fail.


def test_provenance_initialized_and_executed_archive_fixtures_validate() -> None:
    assert sv.schema_errors("provenance.schema.json", initialized_archive_fixture()) == []
    assert sv.schema_errors("provenance.schema.json", executed_archive_fixture()) == []


@pytest.mark.parametrize("field", EXECUTION_FIELDS)
@pytest.mark.parametrize("value", [None, "TBD", "placeholder"])
def test_provenance_initialized_archive_forbids_execution_fields(field: str, value: Any) -> None:
    record = initialized_archive_fixture()
    record[field] = value
    assert sv.schema_errors("provenance.schema.json", record), f"{field}={value!r} accepted"


@pytest.mark.parametrize("field", EXECUTION_FIELDS)
def test_provenance_initialized_archive_forbids_real_execution_values(field: str) -> None:
    record = initialized_archive_fixture()
    record[field] = executed_archive_fixture()[field]
    assert sv.schema_errors("provenance.schema.json", record)


def test_provenance_python_writer_omits_execution_fields_when_initialized(tmp_path: Path) -> None:
    folder = JobFolder.initialize(
        tmp_path,
        run_id="provenance-py-02",
        input_design={"schema_version": "1.0.0", "fixture": "schema-test structural fixture"},
    )
    try:
        record = json.loads(folder.provenance_path.read_text(encoding="utf-8"))
        assert record["execution_state"] == "initialized"
        for field in EXECUTION_FIELDS:
            assert field not in record, f"initialized provenance.json contains {field}"
    finally:
        restore_writable(tmp_path)


PLACEHOLDERS = ["TBD", "tbd", "Placeholder", "placeholder", "TODO", "FIXME", "N/A", " TBD "]


@pytest.mark.parametrize("text", PLACEHOLDERS)
@pytest.mark.parametrize("field", ["source", "source_citation", "computed_by", "verified_by"])
def test_provenance_property_record_rejects_placeholder_strings(field: str, text: str) -> None:
    record = property_fixture("g/cm^3")
    if field == "source_citation":
        record["source_page_or_table"] = FIXTURE
    record[field] = text
    assert sv.schema_errors_for_property(record), f"{field}={text!r} accepted by schema"


@pytest.mark.parametrize("text", ["TBD", "placeholder"])
def test_provenance_executed_archive_rejects_placeholder_solver_and_library(text: str) -> None:
    record = executed_archive_fixture()
    record["solver"] = text
    assert sv.schema_errors("provenance.schema.json", record)
    record = executed_archive_fixture()
    record["library"] = [text]
    assert sv.schema_errors("provenance.schema.json", record)


@pytest.mark.parametrize("text", ["TBD", "placeholder"])
def test_provenance_material_rejects_placeholder_citation_and_reviewer(text: str) -> None:
    for field in ("source_citation", "verified_by", "ranking_basis"):
        record = material_fixture()
        record[field] = text
        assert sv.schema_errors("material.schema.json", record), f"{field}={text!r} accepted"


@pytest.mark.parametrize("text", ["TBD", "placeholder", "see placeholder table"])
def test_provenance_scan_rejects_placeholder_strings(tmp_path: Path, text: str) -> None:
    record = material_fixture()
    record["nominal_temp_K"]["source"] = text
    write_json(tmp_path / "materials" / "fixture.json", record)
    report = sv.scan_data_tree(tmp_path)
    assert not report.ok
    messages = next(iter(report.failures.values()))
    assert any("placeholder" in m for m in messages), messages


# Non-blocking hardening: physical bounds and date patterns.


def test_provenance_material_nominal_density_and_temperature_must_be_positive() -> None:
    for key in ("nominal_density_g_cm3", "nominal_temp_K"):
        for bad in (0, -1):
            record = material_fixture()
            record[key]["value"] = bad
            assert sv.schema_errors("material.schema.json", record), f"{key}={bad} accepted"


def test_provenance_validity_ranges_reject_non_physical_bounds() -> None:
    record = property_fixture("g/cm^3")
    record["valid_temp_range_K"] = [0, 2]
    assert sv.schema_errors_for_property(record)
    record = property_fixture("g/cm^3")
    record["valid_pressure_range_MPa"] = [-1, 2]
    assert sv.schema_errors_for_property(record)
    record = material_fixture()
    record["valid_temp_range_K"] = [-1, 2]
    assert sv.schema_errors("material.schema.json", record)


def test_provenance_date_added_requires_iso_calendar_date() -> None:
    for bad in ("2026-12-17T00:00:00Z", "17-12-2026", "2026/12/17"):
        record = property_fixture("g/cm^3")
        record["date_added"] = bad
        assert sv.schema_errors_for_property(record), bad


# --- M2-T01 watch-item tests (W1, W2, W3, job folder listing builder) ---


def test_w1_numeric_string_density_and_temp_rejected() -> None:
    record = material_fixture()
    record["nominal_density_g_cm3"]["value"] = "1.0"
    errors = sv.schema_errors("material.schema.json", record)
    assert any("nominal_density_g_cm3" in e for e in errors)
    sem_errors = sv.material_semantic_errors(record)
    assert any("nominal_density_g_cm3/value" in e for e in sem_errors)

    record2 = material_fixture()
    record2["nominal_temp_K"]["value"] = "300.0"
    errors2 = sv.schema_errors("material.schema.json", record2)
    assert any("nominal_temp_K" in e for e in errors2)


def test_w2_calendar_aware_dates_and_timestamps() -> None:
    bad_date = material_fixture()
    bad_date["date_added"] = "2026-02-30"
    errs = sv.calendar_timestamp_errors(bad_date)
    assert any("date_added" in e for e in errs)

    bad_ts = {"timestamp_utc": "2026-13-01T00:00:00Z", "ts_utc": "2026-04-31T12:00:00+00:00"}
    ts_errs = sv.calendar_timestamp_errors(bad_ts)
    assert any("timestamp_utc" in e for e in ts_errs)
    assert any("ts_utc" in e for e in ts_errs)

    good = {"date_added": "2024-02-29", "timestamp_utc": "2026-12-18T05:30:00Z"}
    assert sv.calendar_timestamp_errors(good) == []


def test_w3_placeholder_substring_rejected() -> None:
    assert sv.is_placeholder_string("Solver TBD")
    assert sv.is_placeholder_string("TODO: add citation")
    assert sv.is_placeholder_string("FIXME later")
    assert sv.is_placeholder_string("temporary placeholder string")
    assert sv.is_placeholder_string("N/A")
    assert not sv.is_placeholder_string("PNNL-15870 Rev. 2, Table 319")
    assert not sv.is_placeholder_string("standard")

    record = material_fixture()
    record["source_citation"] = "PNNL Table TBD"
    errs = sv.placeholder_and_status_errors(record)
    assert any("source_citation" in e for e in errs)


def test_job_folder_listing_builder_flags_unexpected_files(tmp_path: Path) -> None:
    job_root = tmp_path / "run-m2t01-listing"
    (job_root / "openmc_xml").mkdir(parents=True)
    (job_root / "checkpoints").mkdir(parents=True)
    (job_root / "input_design.json").write_text("{}", encoding="utf-8")
    (job_root / "extra_unexpected.txt").write_text("stray", encoding="utf-8")
    manifest, unexpected = sv.build_job_folder_listing(job_root)
    assert manifest["job_id"] == "run-m2t01-listing"
    assert any("extra_unexpected.txt" in item for item in unexpected)
