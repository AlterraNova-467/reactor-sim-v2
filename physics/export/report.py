"""Accuracy and provenance reports copied verbatim from job-folder artifacts."""

from __future__ import annotations

import json
from typing import Any

FLAG_KEYS = (
    "accuracy_tier",
    "verified",
    "verified_reason",
    "unvalidated_loop_solver",
    "not_usable_for_final_margins",
    "usable_for_final_margins",
    "usable_for_final_margins_reason",
    "margin_usability_reasons",
    "validity_flags",
    "flags",
    "warnings",
    "fences",
    "out_of_validity_range",
)


def _walk(value: Any, path: str, records: list[dict[str, Any]]) -> None:
    if isinstance(value, dict):
        extracted: dict[str, Any] = {}
        for key in FLAG_KEYS:
            if key in value:
                extracted[key] = value[key]
        if "verified" in value and isinstance(value["verified"], dict):
            reason = value["verified"].get("reason")
            if reason is not None and "verified_reason" not in extracted:
                extracted["verified_reason"] = reason
        if extracted:
            records.append({"source_path": path, "fields": extracted})
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            _walk(child, child_path, records)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _walk(child, f"{path}[{index}]", records)


def collect_flag_records(artifacts: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for name in sorted(artifacts):
        _walk(artifacts[name], name, records)
    return records


def build_report_json(
    *,
    run_id: str,
    artifacts: dict[str, Any],
    included_files: list[str],
    missing_optional: list[str],
) -> dict[str, Any]:
    records = collect_flag_records(artifacts)
    summary = artifacts.get("summary.json")
    accuracy_tier = None
    verified = None
    verified_reason = None
    if isinstance(summary, dict):
        accuracy_tier = summary.get("accuracy_tier")
        verified_obj = summary.get("verified")
        if isinstance(verified_obj, dict):
            verified = verified_obj.get("value")
            verified_reason = verified_obj.get("reason")
        elif isinstance(verified_obj, bool):
            verified = verified_obj
        if verified_reason is None:
            verified_reason = summary.get("verified_reason")
    return {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "report_kind": "accuracy_provenance_report",
        "pdf_export": "deferred_later",
        "accuracy_tier": accuracy_tier,
        "verified": verified,
        "verified_reason": verified_reason,
        "included_files": included_files,
        "missing_optional_artifacts": missing_optional,
        "flag_records": records,
        "preservation_rule": (
            "Validity flags, accuracy_tier, verified_reason, unvalidated_loop_solver, "
            "not_usable_for_final_margins, warnings, and fences are copied verbatim "
            "from the job-folder artifacts. Missing optional artifacts are omitted."
        ),
    }


def build_report_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Accuracy and provenance report",
        "",
        f"Run identifier: `{report['run_id']}`",
        f"Report schema version: `{report['schema_version']}`",
        "PDF export: deferred to Later (Rev 5 Sections 0.1 and 3.6).",
        "",
        "## Summary fields",
        "",
        f"- accuracy_tier: `{json.dumps(report.get('accuracy_tier'), ensure_ascii=True)}`",
        f"- verified: `{json.dumps(report.get('verified'), ensure_ascii=True)}`",
        f"- verified_reason: `{json.dumps(report.get('verified_reason'), ensure_ascii=True)}`",
        "",
        "## Included files",
        "",
    ]
    for name in report["included_files"]:
        lines.append(f"- `{name}`")
    lines.extend(["", "## Missing optional artifacts", ""])
    missing = report["missing_optional_artifacts"]
    if missing:
        for name in missing:
            lines.append(f"- `{name}` (absent; not invented)")
    else:
        lines.append("- none")
    lines.extend(["", "## Verbatim validity flags, warnings, and fences", ""])
    records = report["flag_records"]
    if not records:
        lines.append("No accuracy or validity fields were present in the exported artifacts.")
    for record in records:
        lines.append(f"### `{record['source_path']}`")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(record["fields"], indent=2, ensure_ascii=True, sort_keys=True))
        lines.append("```")
        lines.append("")
    lines.extend(
        [
            "## Preservation rule",
            "",
            report["preservation_rule"],
            "",
        ]
    )
    return "\n".join(lines)
