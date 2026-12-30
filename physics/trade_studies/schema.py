"""JSON Schema validation for trade-study results."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema

SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "docs" / "schemas"
TRADE_STUDY_SCHEMA_PATH = SCHEMAS_DIR / "trade_study_result.schema.json"


def validate_payload_schema(payload: dict[str, Any], schema_path: Path, label: str) -> None:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        msgs = "; ".join(f"{'/'.join(str(p) for p in e.path)}: {e.message}" for e in errors[:8])
        raise ValueError(f"{label} failed schema validation: {msgs}")


def validate_trade_study_result_schema(payload: dict[str, Any]) -> None:
    validate_payload_schema(payload, TRADE_STUDY_SCHEMA_PATH, "trade_study_result.json")
