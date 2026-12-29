"""Schema validation and automated provenance scan for Reactor Sim v2 data files.

This module contains schema and validation logic only. It ships no material
values; the material catalog arrives in Milestone M2 after Nuclear engineer
sign-off (Sections 0.2 and 2.4).

Command line (from the repository root):
    python data/schema_validator.py            scan data/ and exit non-zero on failure
    python data/schema_validator.py <path>     scan a specific file or directory
"""

from __future__ import annotations

import hashlib
import itertools
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = REPO_ROOT / "docs" / "schemas"
DATA_DIR = REPO_ROOT / "data"

SUM_TOLERANCE_PERCENT = 1e-6
SIX_SIGMA_TOLERANCE = 1e-9
VERIFICATION_SIX_SIGMA_LIMIT = 0.0005
PROVENANCE_KEYS = ("source", "source_citation", "computed_by")

# Section 0.2 verification statuses. "pending_review" is not a shipped status and always fails.
SPEC_VERIFICATION_STATUSES = frozenset({"verified", "unverified_user_override", "extrapolated"})
FORBIDDEN_VERIFICATION_STATUS = "pending_review"
FORBIDDEN_VERIFIED_BY = "pending_nuclear_engineer_review"

# Placeholder tokens (Section 0.2). A string fails when, after trimming and lower-casing,
# it equals one of these tokens, or when it contains "placeholder".
PLACEHOLDER_TOKENS = frozenset(
    {"tbd", "placeholder", "todo", "fixme", "n/a", FORBIDDEN_VERIFIED_BY}
)
PLACEHOLDER_SUBSTRING_RE = re.compile(
    r"(?:\btbd\b|\btodo\b|\bfixme\b|\bn/a\b|placeholder|pending_nuclear_engineer_review)",
    re.IGNORECASE,
)

DATE_FIELDS = frozenset({"date_added"})
DATETIME_FIELDS = frozenset(
    {
        "timestamp_utc",
        "ts_utc",
        "created_utc",
        "updated_utc",
        "started_utc",
        "finished_utc",
        "paused_utc",
        "resumed_utc",
        "initialized_utc",
        "completed_utc",
    }
)

# Fields whose string values are citations, sources, solver identifiers, or reviewer names.
TEXT_PROVENANCE_FIELDS = frozenset(
    {
        "source",
        "source_citation",
        "page_or_table_ref",
        "source_page_or_table",
        "computed_by",
        "verified_by",
        "solver",
        "version",
        "module_or_script",
        "library",
        "literature_citation",
        "literature_citations",
        "ranking_basis",
        "failure_reason",
    }
)

# Job folder layout (Playbook P.7, Section 1.4).
JOB_FOLDER_FILES = frozenset(
    {
        "input_design.json",
        "events.jsonl",
        "result_summary.json",
        "tally_summary.json",
        "provenance.json",
        "worker.log",
        "entropy_plot_data.json",
        "coupling_iteration_history.json",
        "control_sweep_result.json",
        "control_worth_curves_plot_data.json",
        "control_worth_curves.svg",
        "control_worth_curves.png",
        "coefficients_result.json",
        "two_library_sensitivity_result.json",
        "shielding_dose_result.json",
        "shielding_heatmap_data.json",
        "criticality_search_result.json",
        "criticality_search_pass_record.json",
        "moderation_optimizer_result.json",
        "reflector_optimizer_result.json",
        "sensitivity_sweep_result.json",
        "th_summary.json",
        "th_plot_data.json",
        "decay_heat_result.json",
        "decay_heat_plot_data.json",
        "mwt_bounds_result.json",
        "power_conversion_result.json",
        "power_conversion_plot_data.json",
    }
)
JOB_FOLDER_DIRS = frozenset({"openmc_xml", "checkpoints"})
# Transient control file written by the backend while a pause is pending (M1-T10).
JOB_FOLDER_TRANSIENT_FILES = frozenset({
    ".pause_request",
    # Written by the WSL2 solver runner (src-tauri/src/solver_runner/wsl2.rs) to launch and track the worker.
    ".worker_launch.sh",
    ".worker_wsl.pid",
})
OPENMC_XML_FILES = frozenset({"settings.xml", "materials.xml", "geometry.xml", "tallies.xml"})
OPENMC_XML_OUTPUT_NAMES = frozenset({"summary.h5", "tallies.out"})
CHECKPOINT_FILE_PATTERN = re.compile(r"^checkpoint\.json(\.tmp)?$")


def load_schema(name: str) -> dict[str, Any]:
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


def schema_registry() -> Registry:
    resources: list[tuple[str, Resource[Any]]] = []
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(schema)
        resources.append((path.name, resource))
        if "$id" in schema:
            resources.append((schema["$id"], resource))
    return Registry().with_resources(resources)


def make_validator(name: str) -> Draft202012Validator:
    schema = load_schema(name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(
        schema,
        registry=schema_registry(),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def schema_errors(name: str, instance: Any) -> list[str]:
    errors = sorted(make_validator(name).iter_errors(instance), key=lambda e: list(e.path))
    return [f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}" for e in errors]


def find_null_paths(node: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if node is None:
        found.append(path or "<root>")
    elif isinstance(node, dict):
        for key, value in node.items():
            found.extend(find_null_paths(value, f"{path}/{key}" if path else str(key)))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(find_null_paths(value, f"{path}/{index}" if path else str(index)))
    return found


def is_placeholder_string(value: str) -> bool:
    token = value.strip().lower()
    return token in PLACEHOLDER_TOKENS or bool(PLACEHOLDER_SUBSTRING_RE.search(token))


def placeholder_and_status_errors(record: Any) -> list[str]:
    """Hard-fail on non-spec verification statuses, the pre-sign-off reviewer marker,
    and placeholder strings in citation, source, solver, and reviewer fields."""
    errors: list[str] = []

    def check_text(value: Any, path: str) -> None:
        if isinstance(value, str) and is_placeholder_string(value):
            errors.append(f"{path}: placeholder string {value!r} is not allowed (Section 0.2)")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                check_text(item, f"{path}/{index}")

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                child = f"{path}/{key}" if path else str(key)
                if key == "verification_status":
                    if value == FORBIDDEN_VERIFICATION_STATUS:
                        errors.append(
                            f"{child}: 'pending_review' is not a shipped verification status; "
                            "use verified, unverified_user_override, or extrapolated (Section 0.2)"
                        )
                    elif isinstance(value, str) and value not in SPEC_VERIFICATION_STATUSES:
                        errors.append(f"{child}: unknown verification status {value!r} (Section 0.2)")
                if key == "verified_by" and isinstance(value, str) and (
                    value.strip().lower() == FORBIDDEN_VERIFIED_BY
                ):
                    errors.append(
                        f"{child}: 'pending_nuclear_engineer_review' is a pre-sign-off marker "
                        "and is not allowed in shipped data (Section 0.2)"
                    )
                elif key in TEXT_PROVENANCE_FIELDS:
                    check_text(value, child)
                walk(value, child)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}/{index}" if path else str(index))

    walk(record, "")
    return errors


def _is_valid_calendar_date(value: str) -> bool:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_valid_calendar_datetime(value: str) -> bool:
    if "T" not in value and "t" not in value:
        return False
    normalized = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return False
    return dt.tzinfo is not None


def calendar_timestamp_errors(record: Any) -> list[str]:
    """Validate calendar-real YYYY-MM-DD dates and RFC 3339 date-time fields (M2-T01 W2)."""
    errors: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                child = f"{path}/{key}" if path else str(key)
                if isinstance(value, str):
                    if key in DATE_FIELDS and not _is_valid_calendar_date(value):
                        errors.append(
                            f"{child}: invalid calendar date {value!r} (expected real YYYY-MM-DD)"
                        )
                    elif key in DATETIME_FIELDS and not _is_valid_calendar_datetime(value):
                        errors.append(
                            f"{child}: invalid calendar RFC 3339 timestamp {value!r}"
                        )
                walk(value, child)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}/{index}" if path else str(index))

    walk(record, "")
    return errors


def is_property_provenance(node: Any) -> bool:
    return isinstance(node, dict) and "value" in node and "unit" in node and "verification_status" in node


def has_provenance_metadata(node: dict[str, Any]) -> bool:
    return any(isinstance(node.get(k), str) and node.get(k, "").strip() for k in PROVENANCE_KEYS)


def provenance_scan_errors(record: Any) -> list[str]:
    """Fail when any property-level provenance record lacks source or computed_by metadata."""
    errors: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            if is_property_provenance(node) and not has_provenance_metadata(node):
                errors.append(f"{path or '<root>'}: property lacks provenance metadata (source or computed_by)")
            for key, value in node.items():
                walk(value, f"{path}/{key}" if path else str(key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}/{index}" if path else str(index))

    walk(record, "")
    return errors


def _range_errors(value: Any, path: str) -> list[str]:
    if (
        isinstance(value, list) and len(value) == 2 and all(isinstance(v, int | float) for v in value)
        and value[0] > value[1]
    ):
        return [f"{path}: range minimum {value[0]} exceeds maximum {value[1]}"]
    return []


def material_semantic_errors(record: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for key in ("valid_temp_range_K", "valid_pressure_range_MPa"):
        errors.extend(_range_errors(record.get(key), key))

    def walk_ranges(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key in ("valid_temp_range_K", "valid_pressure_range_MPa"):
                if key in node:
                    errors.extend(_range_errors(node[key], f"{path}/{key}" if path else key))
            for key, value in node.items():
                walk_ranges(value, f"{path}/{key}" if path else str(key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk_ranges(value, f"{path}/{index}" if path else str(index))

    walk_ranges(record, "")

    composition = record.get("isotopics_or_composition")
    if isinstance(composition, dict) and isinstance(composition.get("entries"), list):
        basis = composition.get("basis")
        total = 0.0
        numeric = True
        for index, entry in enumerate(composition["entries"]):
            if not isinstance(entry, dict):
                numeric = False
                continue
            if entry.get("basis") != basis:
                errors.append(
                    f"isotopics_or_composition/entries/{index}: basis {entry.get('basis')!r} "
                    f"differs from composition basis {basis!r}"
                )
            fraction = entry.get("fraction")
            if isinstance(fraction, int | float):
                total += float(fraction)
            else:
                numeric = False
        if numeric and abs(total - 100.0) > SUM_TOLERANCE_PERCENT:
            errors.append(f"isotopics_or_composition: fractions sum to {total!r}, not 100%")

    for prop_key in ("nominal_density_g_cm3", "nominal_temp_K"):
        prop = record.get(prop_key)
        if isinstance(prop, dict) and "value" in prop:
            val = prop["value"]
            if not _is_number(val) or float(val) <= 0.0:
                errors.append(
                    f"{prop_key}/value: must be a positive number, got {val!r} (M2-T01 W1)"
                )

    for key in ("source_citation", "source_page_or_table"):
        value = record.get(key)
        if not (isinstance(value, str) and value.strip()):
            errors.append(f"{key}: material record lacks citation metadata")
    return errors


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def result_summary_semantic_errors(record: Any) -> list[str]:
    """Cross-field checks for result_summary.json that JSON Schema cannot express."""
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["<root>: result summary is not a JSON object"]
    keff = record.get("keff")
    if isinstance(keff, dict):
        std_dev = keff.get("std_dev")
        six_sigma = keff.get("six_sigma")
        if (
            _is_number(std_dev)
            and _is_number(six_sigma)
            and abs(float(six_sigma) - 6.0 * float(std_dev)) > SIX_SIGMA_TOLERANCE
        ):
                errors.append(
                    f"keff/six_sigma: {six_sigma!r} is not 6 * std_dev ({std_dev!r}); "
                    f"difference exceeds {SIX_SIGMA_TOLERANCE}"
                )
    verified = record.get("verified")
    if isinstance(verified, dict) and verified.get("value") is True:
        if record.get("status") != "completed":
            errors.append("verified/value: true requires status 'completed'")
        if not isinstance(keff, dict):
            errors.append("verified/value: true requires keff")
        else:
            six_sigma = keff.get("six_sigma")
            if not (_is_number(six_sigma) and float(six_sigma) <= VERIFICATION_SIX_SIGMA_LIMIT):
                errors.append("verified/value: true requires keff.six_sigma <= 0.0005 (Section 2.5)")
        entropy = record.get("shannon_entropy")
        if not (isinstance(entropy, dict) and entropy.get("source_converged") is True):
            errors.append("verified/value: true requires shannon_entropy.source_converged true (Section 2.5)")
    if record.get("status") == "cancelled" and "keff" in record:
        errors.append("keff: cancelled runs discard partial results, so keff must be absent (Section 0.8)")
    return errors


def validate_result_summary(record: Any) -> list[str]:
    errors = [f"{p}: null placeholder value" for p in find_null_paths(record)]
    errors.extend(schema_errors("result_summary.schema.json", record))
    errors.extend(result_summary_semantic_errors(record))
    errors.extend(placeholder_and_status_errors(record))
    errors.extend(calendar_timestamp_errors(record))
    return errors


def job_folder_listing_errors(job_dir: Path) -> list[str]:
    """Flag entries in a job folder listing that are not part of the P.7 layout.

    Checks the folder root, openmc_xml/, and checkpoints/. Returns one message per
    unexpected entry; an empty list means the listing matches the layout.
    """
    errors: list[str] = []
    if not job_dir.is_dir():
        return [f"{job_dir}: not a directory"]
    for entry in sorted(job_dir.iterdir(), key=lambda p: p.name):
        name = entry.name
        if entry.is_dir():
            if name not in JOB_FOLDER_DIRS:
                errors.append(f"{name}/: unexpected extra directory in job folder listing")
        elif name not in JOB_FOLDER_FILES and name not in JOB_FOLDER_TRANSIENT_FILES:
            errors.append(f"{name}: unexpected extra file in job folder listing")
    xml_dir = job_dir / "openmc_xml"
    if xml_dir.is_dir():
        for entry in sorted(xml_dir.iterdir(), key=lambda p: p.name):
            is_statepoint = entry.name.startswith("statepoint.") and entry.name.endswith(".h5")
            allowed = entry.name in OPENMC_XML_FILES or entry.name in OPENMC_XML_OUTPUT_NAMES or is_statepoint
            if not allowed or not entry.is_file():
                errors.append(f"openmc_xml/{entry.name}: unexpected extra entry in job folder listing")
    checkpoints = job_dir / "checkpoints"
    if checkpoints.is_dir():
        for entry in sorted(checkpoints.iterdir(), key=lambda p: p.name):
            if not (entry.is_file() and CHECKPOINT_FILE_PATTERN.match(entry.name)):
                errors.append(f"checkpoints/{entry.name}: unexpected extra entry in job folder listing")
    return errors


def build_job_folder_listing(job_dir: Path) -> tuple[dict[str, Any], list[str]]:
    """Build a job_folder.schema.json manifest from disk and flag unexpected entries (M2-T01)."""
    unexpected = job_folder_listing_errors(job_dir)
    xml_dir = job_dir / "openmc_xml"
    xml_files = (
        sorted(p.name for p in xml_dir.iterdir() if p.is_file() and p.name in OPENMC_XML_FILES)
        if xml_dir.is_dir()
        else []
    )
    cp_dir = job_dir / "checkpoints"
    cp_files = (
        sorted(
            p.name
            for p in cp_dir.iterdir()
            if p.is_file() and CHECKPOINT_FILE_PATTERN.match(p.name)
        )
        if cp_dir.is_dir()
        else []
    )
    input_design_path = job_dir / "input_design.json"
    sha256 = ""
    read_only = False
    if input_design_path.is_file():
        sha256 = hashlib.sha256(input_design_path.read_bytes()).hexdigest()
        read_only = (input_design_path.stat().st_mode & 0o222) == 0
    manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "layout_version": "p7.v1",
        "run_id": job_dir.name,
        "job_id": job_dir.name,
        "input_design": {
            "path": "input_design.json",
            "sha256": sha256,
            "read_only": read_only,
        },
        "openmc_xml": {"path": "openmc_xml", "files": xml_files},
        "events_jsonl": {"path": "events.jsonl", "present": (job_dir / "events.jsonl").is_file()},
        "result_summary": {
            "path": "result_summary.json",
            "present": (job_dir / "result_summary.json").is_file(),
        },
        "tally_summary": {
            "path": "tally_summary.json",
            "present": (job_dir / "tally_summary.json").is_file(),
        },
        "provenance": {"path": "provenance.json", "present": (job_dir / "provenance.json").is_file()},
        "worker_log": {"path": "worker.log", "present": (job_dir / "worker.log").is_file()},
        "checkpoints": {
            "path": "checkpoints",
            "present": cp_dir.is_dir(),
            "files": cp_files,
        },
    }
    return manifest, unexpected


def record_kind(path: Path, record: Any) -> str:
    parts = {p.lower() for p in path.parts}
    if THERMAL_HYDRAULICS_DIR in parts:
        return "thermal_hydraulics"
    if path.name == "result_summary.json":
        return "result_summary"
    if "constants" in parts or "isotopics_presets" in parts or (isinstance(record, dict) and "constant_id" in record):
        return "constant"
    if isinstance(record, dict):
        if "material_id" in record or "materials" in parts:
            return "material"
        if path.name == "provenance.json":
            return "run_provenance"
    return "generic"


@dataclass
class ScanReport:
    scanned_files: list[str] = field(default_factory=list)
    failures: dict[str, list[str]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.failures


def validate_record(path: Path, record: Any) -> list[str]:
    kind = record_kind(path, record)
    if kind == "result_summary":
        return validate_result_summary(record)
    errors = [f"{p}: null placeholder value" for p in find_null_paths(record)]
    errors.extend(placeholder_and_status_errors(record))
    errors.extend(calendar_timestamp_errors(record))
    if kind == "material":
        records = record if isinstance(record, list) else [record]
        for index, item in enumerate(records):
            prefix = f"[{index}] " if isinstance(record, list) else ""
            if not isinstance(item, dict):
                errors.append(f"{prefix}material record is not a JSON object")
                continue
            errors.extend(prefix + e for e in schema_errors("material.schema.json", item))
            errors.extend(prefix + e for e in material_semantic_errors(item))
            errors.extend(prefix + e for e in provenance_scan_errors(item))
    elif kind == "thermal_hydraulics":
        record_type = record.get("record_type") if isinstance(record, dict) else None
        schema_name = THERMAL_HYDRAULICS_SCHEMAS.get(record_type)
        if schema_name is None:
            errors.append(f"record_type: unknown thermal-hydraulics record_type {record_type!r}")
        else:
            errors.extend(schema_errors(schema_name, record))
        errors.extend(thermal_hydraulics_semantic_errors(record))
    elif kind == "run_provenance":
        errors.extend(schema_errors("provenance.schema.json", record))
    elif kind == "constant":
        # Shipped constants are property-level provenance records (material.schema.json covers materials only).
        items = record if isinstance(record, list) else [record]
        for index, item in enumerate(items):
            prefix = f"[{index}] " if isinstance(record, list) else ""
            if not (isinstance(item, dict) and is_property_provenance(item)):
                errors.append(
                    f"{prefix}constant record is not a property-level provenance record "
                    "(value, unit, verification_status, and source or computed_by are required)"
                )
                continue
            if not has_provenance_metadata(item):
                errors.append(f"{prefix}constant record lacks provenance metadata (source or computed_by)")
            errors.extend(prefix + e for e in schema_errors_for_property(item))
            errors.extend(prefix + e for e in provenance_scan_errors(item))
    else:
        errors.extend(provenance_scan_errors(record))
    return errors


THERMAL_HYDRAULICS_DIR = "thermal_hydraulics"
THERMAL_HYDRAULICS_SCHEMAS = {
    "th_correlation_records": "th_correlation_record.schema.json",
    "chf_lookup_table": "groeneveld_2006_chf_lut.schema.json",
    "ans_5_1_2005_decay_heat": "ans_5_1_2005_decay_heat.schema.json",
    "thermal_limits_3_tier": "thermal_limits.schema.json",
}
GROENEVELD_LUT_SHAPE = (24, 21, 23)


def thermal_hydraulics_semantic_errors(record: Any) -> list[str]:
    """Semantic checks for M4 thermal-hydraulics records under data/thermal_hydraulics/ (M4-T01)."""
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["thermal-hydraulics record is not a JSON object"]
    for key in ("source_citation", "source_page_or_table"):
        if not (isinstance(record.get(key), str) and record[key].strip()):
            errors.append(f"{key}: top-level {key} is required for every data/ file")
    record_type = record.get("record_type")
    if record_type == "th_correlation_records":
        ids: set[str] = set()
        items: set[int] = set()
        for index, item in enumerate(record.get("correlations", []) or []):
            if not isinstance(item, dict):
                continue
            cid = item.get("correlation_id")
            if cid in ids:
                errors.append(f"correlations/{index}: duplicate correlation_id {cid!r}")
            ids.add(cid)
            if isinstance(item.get("checklist_item"), int):
                items.add(item["checklist_item"])
            for r_index, rng in enumerate(item.get("validity_ranges", []) or []):
                if isinstance(rng, dict) and "min" in rng and "max" in rng and rng["min"] > rng["max"]:
                    errors.append(f"correlations/{index}/validity_ranges/{r_index}: min exceeds max")
        missing = sorted(set(range(1, 22)) - items)
        if missing:
            errors.append(f"correlations: no record for checklist items {missing}")
    elif record_type == "chf_lookup_table":
        n_p, n_g, n_x = GROENEVELD_LUT_SHAPE
        for key, expected in (("pressures_MPa", n_p), ("mass_fluxes_kg_m2_s", n_g), ("qualities", n_x)):
            axis = record.get(key)
            if isinstance(axis, list):
                if len(axis) != expected:
                    errors.append(f"{key}: expected {expected} nodes, found {len(axis)}")
                elif any(b <= a for a, b in itertools.pairwise(axis)):
                    errors.append(f"{key}: nodes must be strictly increasing")
        values = record.get("chf_kW_m2")
        if isinstance(values, list):
            shape_ok = len(values) == n_p and all(
                isinstance(block, list) and len(block) == n_g and all(
                    isinstance(row, list) and len(row) == n_x for row in block
                )
                for block in values
            )
            if not shape_ok:
                errors.append(f"chf_kW_m2: expected shape {list(GROENEVELD_LUT_SHAPE)}")
    elif record_type == "ans_5_1_2005_decay_heat":
        groups = record.get("groups")
        if isinstance(groups, dict):
            for nuclide, rows in groups.items():
                if isinstance(rows, list) and len(rows) != 23:
                    errors.append(f"groups/{nuclide}: expected 23 groups, found {len(rows)}")
    elif record_type == "thermal_limits_3_tier":
        errors.extend(thermal_limits_semantic_errors(record))
    return errors


def thermal_limits_semantic_errors(record: dict[str, Any]) -> list[str]:
    """Semantic checks for M4-T12 built-in cited 3-tier thermal limits."""
    errors: list[str] = []
    if record.get("default_active_tier") != "normal_operating":
        errors.append("default_active_tier: Normal Operating must be the default active tier")
    if record.get("read_only") is not True:
        errors.append("read_only: built-in thermal limits must be read-only")
    materials = record.get("materials")
    if not isinstance(materials, list):
        return errors + ["materials: expected a list"]
    seen: set[str] = set()
    expected_tiers = ("normal_operating", "design_basis_accident", "melting_boiling_freezing")
    for index, item in enumerate(materials):
        if not isinstance(item, dict):
            errors.append(f"materials/{index}: expected an object")
            continue
        mid = item.get("material_id")
        if mid in seen:
            errors.append(f"materials/{index}: duplicate material_id {mid!r}")
        if isinstance(mid, str):
            seen.add(mid)
        tiers = item.get("tiers")
        if not isinstance(tiers, dict):
            errors.append(f"materials/{index}: tiers object is required")
            continue
        for tier_name in expected_tiers:
            tier = tiers.get(tier_name)
            if not isinstance(tier, dict):
                errors.append(f"materials/{index}/tiers/{tier_name}: tier record is required")
                continue
            status = tier.get("status")
            limits = tier.get("limits")
            if status == "available" and (not isinstance(limits, list) or not limits):
                errors.append(
                    f"materials/{index}/tiers/{tier_name}: available tier must carry cited limits"
                )
            if status == "data_gap" and isinstance(limits, list) and limits:
                errors.append(
                    f"materials/{index}/tiers/{tier_name}: data_gap tier must not invent limit values"
                )
            if isinstance(limits, list):
                for l_index, limit in enumerate(limits):
                    if not isinstance(limit, dict):
                        continue
                    for key in ("source_citation", "source_page_or_table", "hover_note"):
                        if not (isinstance(limit.get(key), str) and limit[key].strip()):
                            errors.append(
                                f"materials/{index}/tiers/{tier_name}/limits/{l_index}: "
                                f"{key} is required for the hover note"
                            )
                    if limit.get("read_only") is not True:
                        errors.append(
                            f"materials/{index}/tiers/{tier_name}/limits/{l_index}: "
                            "built-in limits must be read-only"
                        )
                    if (
                        not limit.get("pressure_dependent")
                        and not isinstance(limit.get("value_K"), (int, float))
                    ):
                        errors.append(
                            f"materials/{index}/tiers/{tier_name}/limits/{l_index}: "
                            "cited numeric value_K is required unless the limit is pressure-dependent"
                        )
    return errors


def schema_errors_for_property(item: dict[str, Any]) -> list[str]:
    schema = load_schema("provenance.schema.json")
    sub = {
        "$schema": schema["$schema"],
        "$ref": "provenance.schema.json#/$defs/property_provenance",
    }
    validator = Draft202012Validator(
        sub, registry=schema_registry(), format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    return [
        f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}"
        for e in validator.iter_errors(item)
    ]


def scan_data_tree(root: Path = DATA_DIR) -> ScanReport:
    report = ScanReport()
    if not root.exists():
        return report
    paths = [root] if root.is_file() else sorted(root.rglob("*.json"))
    for path in paths:
        rel = str(path.relative_to(REPO_ROOT)) if path.is_relative_to(REPO_ROOT) else str(path)
        report.scanned_files.append(rel)
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            report.failures[rel] = [f"unreadable JSON: {exc}"]
            continue
        errors = validate_record(path, record)
        if errors:
            report.failures[rel] = errors
    return report


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else DATA_DIR
    report = scan_data_tree(root)
    print(f"Provenance scan root: {root}")
    print(f"JSON files scanned: {len(report.scanned_files)}")
    for rel in report.scanned_files:
        print(f"  {rel}")
    if report.ok:
        print("Provenance scan passed: every scanned record carries provenance metadata.")
        return 0
    print("Provenance scan FAILED:")
    for rel, errors in report.failures.items():
        for err in errors:
            print(f"  {rel}: {err}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
