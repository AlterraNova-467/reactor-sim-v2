"""Validation tests for the M1 formal JSON Schemas in docs/schemas/.

Every JSON document built in this module is a SCHEMA-TEST STRUCTURAL FIXTURE.
Fixture values exist only to exercise schema structure (types, enums, required
fields). They are not physics results, material data, or design data, and they
are never written into the repository or shown to users.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = REPO_ROOT / "docs" / "schemas"

M1_T07_SCHEMAS = [
    "design.schema.json",
    "job_folder.schema.json",
    "events.schema.json",
    "result_summary.schema.json",
]


def load_schema(name: str) -> dict[str, Any]:
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


def registry() -> Registry:
    resources = []
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(schema)
        resources.append((path.name, resource))
        if "$id" in schema:
            resources.append((schema["$id"], resource))
    return Registry().with_resources(resources)


def validator(name: str) -> Draft202012Validator:
    schema = load_schema(name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(
        schema,
        registry=registry(),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def assert_valid(name: str, instance: Any) -> None:
    errors = sorted(validator(name).iter_errors(instance), key=lambda e: list(e.path))
    assert not errors, "; ".join(f"{list(e.path)}: {e.message}" for e in errors)


def assert_invalid(name: str, instance: Any) -> None:
    assert not validator(name).is_valid(instance), "expected schema validation to fail"


def fixture_sha(label: str) -> str:
    """Deterministic hex digest derived from a fixture label (structure only)."""
    return hashlib.sha256(f"schema-test-structural-fixture:{label}".encode()).hexdigest()


def design_fixture() -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for design.schema.json (no physics claims)."""
    return {
        "schema_version": "1.0.0",
        "design_id": "schema-test-structural-fixture-design",
        "name": "Schema-test structural fixture (not a design)",
        "units": "nuclear-si",
        "archetype": "square_pin_lattice",
        "hierarchy": {
            "sub_parts": [
                {
                    "component_id": "fixture-sub-part-a",
                    "name": "Schema-test structural fixture sub-part",
                    "kind": "other_user_defined",
                    "shape": "user_defined",
                    "geometry": {"fixture_dimension_cm": 1},
                }
            ],
            "pellets": [],
            "pins": [],
        },
        "materials": {
            "references": [
                {
                    "material_id": "schema-test-structural-fixture-material-ref",
                    "provenance": {
                        "source": "schema-test structural fixture (no material claim)",
                        "page_or_table_ref": "schema-test structural fixture (no material claim)",
                        "date_added": "2026-12-17",
                        "verification_status": "verified",
                    },
                }
            ]
        },
        "thermal_hydraulics": {},
        "power_conversion": {},
        "content_hash": fixture_sha("design"),
    }


def job_folder_fixture() -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for job_folder.schema.json."""
    return {
        "schema_version": "1.0.0",
        "layout_version": "p7.v1",
        "run_id": "schema-test-structural-fixture-run",
        "input_design": {
            "path": "input_design.json",
            "sha256": fixture_sha("input"),
            "read_only": True,
        },
        "openmc_xml": {"path": "openmc_xml", "files": []},
        "events_jsonl": {"path": "events.jsonl", "present": True},
        "result_summary": {"path": "result_summary.json", "present": False},
        "tally_summary": {"path": "tally_summary.json", "present": False},
        "provenance": {"path": "provenance.json", "present": True},
        "worker_log": {"path": "worker.log", "present": True},
    }


def event_fixture() -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for events.schema.json."""
    return {
        "ts_utc": "2026-12-17T23:00:00Z",
        "run_id": "schema-test-structural-fixture-run",
        "event_type": "stage_start",
        "stage": "schema-test",
        "progress_pct": 0,
        "payload": {},
    }


def provenance_fixture() -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for the result provenance block."""
    return {
        "solver": "schema-test-structural-fixture-solver",
        "version": "schema-test-structural-fixture-version",
        "library": "schema-test-structural-fixture-library",
        "seed": 1,
        "batches": 1,
        "particles": 1,
        "hardware": {"fixture": "schema-test structural fixture"},
    }


def result_fixture() -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for result_summary.schema.json (no physics claims)."""
    return {
        "schema_version": "1.0.0",
        "run_id": "schema-test-structural-fixture-run",
        "status": "completed",
        "verified": {"value": False, "reason": "schema-test structural fixture"},
        "accuracy_tier": "screening",
        "keff": {"mean": 1, "std_dev": 1, "six_sigma": 6},
        "shannon_entropy": {"per_batch": [1], "source_converged": False},
        "provenance": provenance_fixture(),
    }


def walk_schema_nodes(node: Any):
    """Yield schema nodes, skipping the subschema under "not" (used to forbid null)."""
    if isinstance(node, dict):
        yield node
        for key, value in node.items():
            if key == "not":
                continue
            yield from walk_schema_nodes(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_schema_nodes(value)


@pytest.mark.parametrize("name", M1_T07_SCHEMAS)
def test_schemas_are_valid_draft_2020_12(name: str) -> None:
    schema = load_schema(name)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize("name", M1_T07_SCHEMAS)
def test_schemas_never_permit_null_placeholder_types(name: str) -> None:
    for node in walk_schema_nodes(load_schema(name)):
        node_type = node.get("type")
        types = node_type if isinstance(node_type, list) else [node_type]
        assert "null" not in types, f"{name} permits a null type"
        assert "default" not in node, f"{name} declares a default value"


def test_schemas_design_required_fields_match_section_1_4() -> None:
    schema = load_schema("design.schema.json")
    assert set(schema["required"]) == {
        "schema_version",
        "design_id",
        "name",
        "units",
        "archetype",
        "hierarchy",
        "materials",
        "thermal_hydraulics",
        "power_conversion",
        "content_hash",
    }
    assert schema["properties"]["units"]["const"] == "nuclear-si"


def test_schemas_events_enum_matches_section_1_4() -> None:
    schema = load_schema("events.schema.json")
    assert schema["properties"]["event_type"]["enum"] == [
        "stage_start",
        "batch_update",
        "entropy_update",
        "heartbeat",
        "warning",
        "checkpoint",
        "complete",
        "error",
    ]
    assert schema["required"] == [
        "ts_utc",
        "run_id",
        "event_type",
        "stage",
        "progress_pct",
        "payload",
    ]


def test_schemas_result_status_enum_matches_section_1_4() -> None:
    schema = load_schema("result_summary.schema.json")
    assert schema["properties"]["status"]["enum"] == [
        "completed",
        "paused",
        "failed",
        "cancelled",
    ]


def test_schemas_valid_structural_fixtures_pass() -> None:
    assert_valid("design.schema.json", design_fixture())
    assert_valid("job_folder.schema.json", job_folder_fixture())
    assert_valid("events.schema.json", event_fixture())
    assert_valid("result_summary.schema.json", result_fixture())


DESIGN_REQUIRED = [
    "schema_version",
    "design_id",
    "name",
    "units",
    "archetype",
    "hierarchy",
    "materials",
    "thermal_hydraulics",
    "power_conversion",
    "content_hash",
]


@pytest.mark.parametrize("field", DESIGN_REQUIRED)
def test_schemas_design_missing_required_field_fails(field: str) -> None:
    doc = design_fixture()
    del doc[field]
    assert_invalid("design.schema.json", doc)


@pytest.mark.parametrize("field", DESIGN_REQUIRED)
def test_schemas_design_null_required_field_fails(field: str) -> None:
    doc = design_fixture()
    doc[field] = None
    assert_invalid("design.schema.json", doc)


def test_schemas_design_wrong_units_or_archetype_fails() -> None:
    doc = design_fixture()
    doc["units"] = "si"
    assert_invalid("design.schema.json", doc)
    doc = design_fixture()
    doc["archetype"] = "homogeneous_core"
    assert_invalid("design.schema.json", doc)


def test_schemas_design_bad_content_hash_fails() -> None:
    doc = design_fixture()
    doc["content_hash"] = "not-a-sha256"
    assert_invalid("design.schema.json", doc)
    doc = design_fixture()
    doc["content_hash"] = fixture_sha("design").upper()
    assert_invalid("design.schema.json", doc)


def test_schemas_design_rejects_templates_unknown_fields_and_nested_nulls() -> None:
    doc = design_fixture()
    doc["template_id"] = "starter"
    assert_invalid("design.schema.json", doc)
    doc = design_fixture()
    doc["hierarchy"]["sub_parts"][0]["material_id"] = None
    assert_invalid("design.schema.json", doc)
    doc = design_fixture()
    doc["hierarchy"]["sub_parts"][0]["geometry"]["fixture_dimension_cm"] = None
    assert_invalid("design.schema.json", doc)


def test_schemas_design_material_reference_requires_provenance() -> None:
    doc = design_fixture()
    del doc["materials"]["references"][0]["provenance"]
    assert_invalid("design.schema.json", doc)
    doc = design_fixture()
    del doc["materials"]["references"][0]["provenance"]["source"]
    assert_invalid("design.schema.json", doc)


def test_schemas_design_accepts_m5_t29_reconciled_builder_fields() -> None:
    doc = design_fixture()
    doc["archetype_config"] = {
        "pitch_cm": 1.26,
        "height_cm": 20.0,
        "map": [["fixture-sub-part-a"]],
        "coolant_material_id": "schema-test-structural-fixture-material-ref",
    }
    doc["hierarchy"]["sub_parts"][0]["origin"] = "user_defined"
    doc["hierarchy"]["sub_parts"][0]["enrichment_wt_pct"] = 4.5
    doc["hierarchy"]["radial_layers"] = [
        {
            "layer_id": "fixture-reflector",
            "role": "reflector",
            "inner_radius_cm": 1.0,
            "outer_radius_cm": 2.0,
            "material_id": "schema-test-structural-fixture-material-ref",
        }
    ]
    assert_valid("design.schema.json", doc)


def test_schemas_design_accepts_m5_t16_optional_plant_subparts() -> None:
    doc = design_fixture()
    doc["hierarchy"]["plant_subparts"] = [
        {
            "component_id": "user-containment-shell",
            "name": "Schema-test structural fixture plant sub-part",
            "kind": "containment_shell",
            "plant_role": "drywell",
            "shape": "sphere",
            "geometry": {
                "radius_cm": {
                    "value": 2.0,
                    "source": {
                        "document": "schema-test structural fixture (no plant claim)",
                        "identifier": "schema-test-structural-fixture",
                        "table_or_figure": "schema-test structural fixture",
                        "page": "schema-test structural fixture",
                    },
                }
            },
            "origin": "user_defined",
        }
    ]
    assert_valid("design.schema.json", doc)
    unknown = copy.deepcopy(doc)
    unknown["hierarchy"]["plant_subparts"][0]["template_id"] = "starter"
    assert_invalid("design.schema.json", unknown)
    bare = copy.deepcopy(doc)
    bare["hierarchy"]["plant_subparts"][0]["geometry"]["radius_cm"] = 2.0
    assert_invalid("design.schema.json", bare)
    unidentified = copy.deepcopy(doc)
    unidentified["hierarchy"]["plant_subparts"][0]["geometry"]["radius_cm"] = {
        "source": "source to be identified"
    }
    assert_valid("design.schema.json", unidentified)


def test_schemas_design_future_slots_accept_real_values_only() -> None:
    doc = design_fixture()
    doc["depletion"] = {"enabled": False}
    doc["solver_adapter"] = {"ignore": True}
    assert_valid("design.schema.json", doc)
    doc["depletion"] = None
    assert_invalid("design.schema.json", doc)


JOB_REQUIRED = [
    "schema_version",
    "layout_version",
    "run_id",
    "input_design",
    "openmc_xml",
    "events_jsonl",
    "result_summary",
    "tally_summary",
    "provenance",
    "worker_log",
]


@pytest.mark.parametrize("field", JOB_REQUIRED)
def test_schemas_job_folder_missing_required_entry_fails(field: str) -> None:
    doc = job_folder_fixture()
    del doc[field]
    assert_invalid("job_folder.schema.json", doc)


def test_schemas_job_folder_optional_checkpoints_and_constraints() -> None:
    doc = job_folder_fixture()
    doc["checkpoints"] = {"path": "checkpoints", "present": True}
    assert_valid("job_folder.schema.json", doc)
    doc = job_folder_fixture()
    doc["input_design"]["read_only"] = False
    assert_invalid("job_folder.schema.json", doc)
    doc = job_folder_fixture()
    doc["input_design"]["sha256"] = "bad"
    assert_invalid("job_folder.schema.json", doc)
    doc = job_folder_fixture()
    doc["openmc_xml"]["files"] = ["plots.xml"]
    assert_invalid("job_folder.schema.json", doc)
    doc = job_folder_fixture()
    doc["extra_file.txt"] = {"present": True}
    assert_invalid("job_folder.schema.json", doc)


EVENT_REQUIRED = ["ts_utc", "run_id", "event_type", "stage", "progress_pct", "payload"]


@pytest.mark.parametrize("field", EVENT_REQUIRED)
def test_schemas_events_missing_or_null_field_fails(field: str) -> None:
    doc = event_fixture()
    del doc[field]
    assert_invalid("events.schema.json", doc)
    doc = event_fixture()
    doc[field] = None
    assert_invalid("events.schema.json", doc)


def test_schemas_events_all_eight_types_pass_and_invalid_values_fail() -> None:
    for event_type in load_schema("events.schema.json")["properties"]["event_type"]["enum"]:
        doc = event_fixture()
        doc["event_type"] = event_type
        assert_valid("events.schema.json", doc)
    doc = event_fixture()
    doc["event_type"] = "progress"
    assert_invalid("events.schema.json", doc)
    for pct in (-1, 100.5):
        doc = event_fixture()
        doc["progress_pct"] = pct
        assert_invalid("events.schema.json", doc)
    doc = event_fixture()
    doc["ts_utc"] = "2026-12-17 18:00:00Z"
    assert_invalid("events.schema.json", doc)
    doc = event_fixture()
    doc["payload"] = ["not", "an", "object"]
    assert_invalid("events.schema.json", doc)


def test_schemas_events_worker_writer_output_validates(tmp_path: Path) -> None:
    import sys

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from physics.worker.events import VALID_EVENT_TYPES, EventWriter, read_events_jsonl

    writer = EventWriter(tmp_path / "events.jsonl", run_id="schema-test-writer-run")
    for event_type in sorted(VALID_EVENT_TYPES):
        writer.emit(event_type, stage="schema-test", progress_pct=50.0, payload={"fixture": True})
    records = read_events_jsonl(tmp_path / "events.jsonl")
    assert len(records) == 8
    for record in records:
        assert_valid("events.schema.json", record)


RESULT_REQUIRED = ["schema_version", "run_id", "status", "verified", "accuracy_tier"]


@pytest.mark.parametrize("field", RESULT_REQUIRED)
def test_schemas_result_missing_required_field_fails(field: str) -> None:
    doc = result_fixture()
    del doc[field]
    assert_invalid("result_summary.schema.json", doc)


def test_schemas_result_completed_requires_keff_entropy_and_provenance() -> None:
    for field in ("keff", "shannon_entropy", "provenance"):
        doc = result_fixture()
        del doc[field]
        assert_invalid("result_summary.schema.json", doc)
    for field in ("mean", "std_dev", "six_sigma"):
        doc = result_fixture()
        del doc["keff"][field]
        assert_invalid("result_summary.schema.json", doc)
    for field in ("solver", "version", "library", "seed", "batches", "particles", "hardware"):
        doc = result_fixture()
        del doc["provenance"][field]
        assert_invalid("result_summary.schema.json", doc)


def test_schemas_result_invalid_enums_and_nulls_fail() -> None:
    doc = result_fixture()
    doc["status"] = "interrupted"
    assert_invalid("result_summary.schema.json", doc)
    doc = result_fixture()
    doc["accuracy_tier"] = "high"
    assert_invalid("result_summary.schema.json", doc)
    doc = result_fixture()
    doc["verified"] = True
    assert_invalid("result_summary.schema.json", doc)
    doc = result_fixture()
    doc["keff"]["std_dev"] = None
    assert_invalid("result_summary.schema.json", doc)
    doc = result_fixture()
    doc["keff"]["std_dev"] = -1
    assert_invalid("result_summary.schema.json", doc)


def test_schemas_result_lifecycle_states() -> None:
    paused = {
        "schema_version": "1.0.0",
        "run_id": "schema-test-structural-fixture-run",
        "status": "paused",
        "verified": {"value": False, "reason": "paused by user; partial results checkpointed"},
        "accuracy_tier": "screening",
    }
    assert_valid("result_summary.schema.json", paused)
    cancelled = copy.deepcopy(paused)
    cancelled["status"] = "cancelled"
    cancelled["verified"]["reason"] = "cancelled by user; partial results discarded"
    assert_valid("result_summary.schema.json", cancelled)
    failed = copy.deepcopy(paused)
    failed["status"] = "failed"
    assert_invalid("result_summary.schema.json", failed)
    failed["failure_reason"] = "interrupted: worker process exited"
    assert_valid("result_summary.schema.json", failed)
    verified_paused = copy.deepcopy(paused)
    verified_paused["verified"]["value"] = True
    assert_invalid("result_summary.schema.json", verified_paused)


def verified_result_fixture() -> dict[str, Any]:
    """SCHEMA-TEST STRUCTURAL FIXTURE for a verified completed result (structure only)."""
    doc = result_fixture()
    doc["verified"] = {"value": True, "reason": "schema-test structural fixture"}
    doc["keff"] = {"mean": 1, "std_dev": 0.00005, "six_sigma": 0.0003}
    doc["shannon_entropy"] = {"per_batch": [1], "source_converged": True}
    return doc


# B1: verified results must be completed, converged, and within six_sigma <= 0.0005.


def test_schemas_result_verified_fixture_passes() -> None:
    assert_valid("result_summary.schema.json", verified_result_fixture())
    doc = verified_result_fixture()
    doc["accuracy_tier"] = "verification"
    assert_valid("result_summary.schema.json", doc)


def test_schemas_result_verified_rejects_large_six_sigma_or_unconverged_source() -> None:
    doc = verified_result_fixture()
    doc["keff"] = {"mean": 1, "std_dev": 0.01, "six_sigma": 0.06}
    assert_invalid("result_summary.schema.json", doc)
    doc = verified_result_fixture()
    doc["keff"] = {"mean": 1, "std_dev": 0.00009, "six_sigma": 0.00054}
    assert_invalid("result_summary.schema.json", doc)
    doc = verified_result_fixture()
    doc["shannon_entropy"]["source_converged"] = False
    assert_invalid("result_summary.schema.json", doc)
    for missing in ("keff", "shannon_entropy"):
        doc = verified_result_fixture()
        del doc[missing]
        doc["status"] = "paused"
        assert_invalid("result_summary.schema.json", doc)


def test_schemas_result_verification_tier_accepts_unverified_with_reason() -> None:
    """Section 2.5 / 0.8 / NN-26: a verification-tier run that misses the six-sigma limit, ends
    with unconverged source, or is paused is saved with verified.value false and a reason."""
    missed = result_fixture()
    missed["accuracy_tier"] = "verification"
    missed["verified"] = {
        "value": False,
        "reason": "Unverified: six_sigma exceeds 0.0005 at the maximum batch cap",
    }
    missed["keff"] = {"mean": 1, "std_dev": 0.01, "six_sigma": 0.06}
    assert_valid("result_summary.schema.json", missed)
    unconverged = result_fixture()
    unconverged["accuracy_tier"] = "verification"
    unconverged["verified"] = {"value": False, "reason": "Unverified: Shannon entropy source not converged"}
    unconverged["shannon_entropy"]["source_converged"] = False
    assert_valid("result_summary.schema.json", unconverged)
    paused = {
        "schema_version": "1.0.0",
        "run_id": "schema-test-structural-fixture-run",
        "status": "paused",
        "verified": {"value": False, "reason": "Unverified: paused by user"},
        "accuracy_tier": "verification",
    }
    assert_valid("result_summary.schema.json", paused)
    # The rules that apply when verified.value is true are unchanged.
    bad = verified_result_fixture()
    bad["accuracy_tier"] = "verification"
    bad["keff"] = {"mean": 1, "std_dev": 0.01, "six_sigma": 0.06}
    assert_invalid("result_summary.schema.json", bad)


def test_schemas_result_verification_tier_unverified_passes_validator() -> None:
    import sys

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from data import schema_validator as sv

    doc = result_fixture()
    doc["accuracy_tier"] = "verification"
    doc["verified"] = {"value": False, "reason": "Unverified: six_sigma exceeds 0.0005 at the maximum batch cap"}
    doc["keff"] = {"mean": 1, "std_dev": 0.01, "six_sigma": 0.06}
    assert sv.validate_result_summary(doc) == []
    doc["verified"]["reason"] = ""
    assert sv.validate_result_summary(doc), "empty reason must fail"


def test_schemas_result_cancelled_rejects_keff() -> None:
    doc = result_fixture()
    doc["status"] = "cancelled"
    assert_invalid("result_summary.schema.json", doc)
    del doc["keff"]
    assert_valid("result_summary.schema.json", doc)


def test_schemas_result_reactivity_coefficient_units_restricted_to_section_2_5() -> None:
    allowed = ["(dk/k)/K", "(dk/k)/% void", "dk/k"]
    coefficients = load_schema("result_summary.schema.json")["properties"]["reactivity_coefficients"]
    for name, coef in coefficients["properties"].items():
        assert coef["properties"]["unit"]["enum"] == allowed, name
    for unit in allowed:
        doc = result_fixture()
        doc["reactivity_coefficients"] = {"fuel_doppler": {"value": -1, "std_dev": 0, "unit": unit}}
        assert_valid("result_summary.schema.json", doc)
    doc = result_fixture()
    doc["reactivity_coefficients"] = {"fuel_doppler": {"value": -1, "std_dev": 0, "unit": "pcm/K"}}
    assert_invalid("result_summary.schema.json", doc)


def test_schemas_result_physical_bounds() -> None:
    doc = result_fixture()
    doc["keff"]["mean"] = 0
    assert_invalid("result_summary.schema.json", doc)
    doc = result_fixture()
    doc["keff"]["six_sigma"] = -1
    assert_invalid("result_summary.schema.json", doc)
    doc = result_fixture()
    doc["peaking_factors"] = {"F_Q": {"value": 0, "std_dev": 0}}
    assert_invalid("result_summary.schema.json", doc)
    doc["peaking_factors"] = {"F_Q": {"value": 1, "std_dev": 0}}
    assert_valid("result_summary.schema.json", doc)


def test_schemas_result_six_sigma_consistency_checked_by_validator() -> None:
    import sys

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from data import schema_validator as sv

    doc = result_fixture()
    assert sv.validate_result_summary(doc) == []
    doc["keff"] = {"mean": 1, "std_dev": 0.01, "six_sigma": 0.05}
    errors = sv.validate_result_summary(doc)
    assert any("6 * std_dev" in m for m in errors), errors
    doc["keff"] = {"mean": 1, "std_dev": 0.01, "six_sigma": 0.06 + 5e-10}
    assert sv.validate_result_summary(doc) == []
    verified = verified_result_fixture()
    assert sv.validate_result_summary(verified) == []
    verified["shannon_entropy"]["source_converged"] = False
    assert sv.validate_result_summary(verified)


# B3: design material reference provenance requires the page or table reference.


def test_schemas_design_material_reference_source_requires_page_or_table_ref() -> None:
    doc = design_fixture()
    del doc["materials"]["references"][0]["provenance"]["page_or_table_ref"]
    assert_invalid("design.schema.json", doc)
    doc = design_fixture()
    prov = doc["materials"]["references"][0]["provenance"]
    del prov["source"]
    del prov["page_or_table_ref"]
    prov["source_citation"] = "schema-test structural fixture (no material claim)"
    assert_invalid("design.schema.json", doc)
    prov["source_page_or_table"] = "schema-test structural fixture (no material claim)"
    assert_valid("design.schema.json", doc)
    prov = doc["materials"]["references"][0]["provenance"]
    del prov["source_citation"]
    del prov["source_page_or_table"]
    prov["computed_by"] = "schema-test structural fixture module"
    assert_valid("design.schema.json", doc)


def test_schemas_design_date_added_pattern_and_positive_override_temperature() -> None:
    doc = design_fixture()
    doc["materials"]["references"][0]["provenance"]["date_added"] = "2026-12-17T00:00:00Z"
    assert_invalid("design.schema.json", doc)
    doc = design_fixture()
    doc["materials"]["density_overrides"] = [
        {
            "material_id": "schema-test-structural-fixture-material-ref",
            "density_g_cm3": 1,
            "temperature_K": 0,
            "verification_status": "unverified_user_override",
        }
    ]
    assert_invalid("design.schema.json", doc)
    doc["materials"]["density_overrides"][0]["temperature_K"] = 1
    assert_valid("design.schema.json", doc)


def test_schemas_design_preserves_depletion_ready_fields() -> None:
    depletion = load_schema("design.schema.json")["properties"]["depletion"]["properties"]
    assert "burnup_steps" in depletion
    assert "track_nuclide_inventory" in depletion
    doc = design_fixture()
    doc["depletion"] = {
        "enabled": False,
        "burnup_steps": [{"duration_days": 1, "power_w": 0}],
        "track_nuclide_inventory": True,
    }
    assert_valid("design.schema.json", doc)


# B5 and date-time hardening.


def test_schemas_placeholder_strings_rejected_in_design_and_result_provenance() -> None:
    for text in ("TBD", "placeholder"):
        doc = design_fixture()
        doc["materials"]["references"][0]["provenance"]["source"] = text
        assert_invalid("design.schema.json", doc)
        doc = result_fixture()
        doc["provenance"]["solver"] = text
        assert_invalid("result_summary.schema.json", doc)


def test_schemas_events_timestamp_accepts_python_and_rust_rfc3339_forms() -> None:
    for good in (
        "2026-12-17T23:00:00Z",
        "2026-12-17T23:00:00.123456Z",
        "2026-12-17T23:00:00.123456789+00:00",
    ):
        doc = event_fixture()
        doc["ts_utc"] = good
        assert_valid("events.schema.json", doc)
    for bad in ("2026-12-17 23:00:00Z", "2026-12-17T23:00Z", "yesterday"):
        doc = event_fixture()
        doc["ts_utc"] = bad
        assert_invalid("events.schema.json", doc)
