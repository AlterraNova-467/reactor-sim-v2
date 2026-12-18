"""Schema validation and automated provenance scan for Reactor Sim v2 data files.

This module contains schema and validation logic only. It ships no material
values; the material catalog arrives in Milestone M2 after Nuclear engineer
sign-off (Sections 0.2 and 2.4).

Command line (from the repository root):
    python data/schema_validator.py            scan data/ and exit non-zero on failure
    python data/schema_validator.py <path>     scan a specific file or directory
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = REPO_ROOT / "docs" / "schemas"
DATA_DIR = REPO_ROOT / "data"

SUM_TOLERANCE_PERCENT = 1e-6
PROVENANCE_KEYS = ("source", "source_citation", "computed_by")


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

    if record.get("category") != "constant":
        for key in ("source_citation", "source_page_or_table"):
            value = record.get(key)
            if not (isinstance(value, str) and value.strip()):
                errors.append(f"{key}: material record lacks citation metadata")
    return errors


def record_kind(path: Path, record: Any) -> str:
    parts = {p.lower() for p in path.parts}
    if isinstance(record, dict):
        if "material_id" in record or "materials" in parts:
            return "material"
        if path.name == "provenance.json":
            return "run_provenance"
    if "constants" in parts or (isinstance(record, dict) and "constant_id" in record):
        return "constant"
    return "generic"


@dataclass
class ScanReport:
    scanned_files: list[str] = field(default_factory=list)
    failures: dict[str, list[str]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.failures


def validate_record(path: Path, record: Any) -> list[str]:
    errors = [f"{p}: null placeholder value" for p in find_null_paths(record)]
    kind = record_kind(path, record)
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
    elif kind == "run_provenance":
        errors.extend(schema_errors("provenance.schema.json", record))
    else:
        errors.extend(provenance_scan_errors(record))
        if kind == "constant":
            items = record if isinstance(record, list) else [record]
            for item in items:
                if not (isinstance(item, dict) and (is_property_provenance(item) or has_provenance_metadata(item))):
                    errors.append("constant record lacks provenance metadata (source or computed_by)")
                elif is_property_provenance(item):
                    errors.extend(schema_errors_for_property(item))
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
