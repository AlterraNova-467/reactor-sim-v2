"""Explicit power-conversion inputs. Missing values block; nothing is defaulted."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any

from physics.power_conversion.errors import (
    EfficiencySourceUnavailableError,
    MissingPowerConversionInputError,
    PowerConversionError,
)

_ROOT = Path(__file__).resolve().parents[2]
_SOURCE_PATH = _ROOT / "data" / "power_conversion" / "efficiency_sources.json"

UNVERIFIED_TAG = "Unverified/Extrapolated"


@cache
def efficiency_source_record() -> dict[str, Any]:
    return json.loads(_SOURCE_PATH.read_text(encoding="utf-8"))


def unavailable_efficiency_sources() -> list[dict[str, Any]]:
    return [
        dict(item)
        for item in efficiency_source_record()["sources"]
        if item["status"] == "source_coefficients_unavailable"
    ]


def evaluate_cited_efficiency_source(source_id: str, **_kwargs: Any) -> dict[str, Any]:
    """Refuse Balje, ASME PTC 6 and Dostal scaling until tables are verified."""
    sources = {item["source_id"]: item for item in efficiency_source_record()["sources"]}
    if source_id not in sources:
        raise PowerConversionError(f"unknown efficiency source {source_id!r}")
    record = sources[source_id]
    if record["status"] == "source_coefficients_unavailable":
        raise EfficiencySourceUnavailableError(
            f"{source_id} is source_coefficients_unavailable: {record['reason']}"
        )
    raise PowerConversionError(
        f"{source_id} does not compute a numeric efficiency; supply an explicit cited input"
    )


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def require_mapping(payload: Any, calculation: str, field: str) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping):
        raise MissingPowerConversionInputError(calculation, [field])
    return payload


def collect_missing(payload: Mapping[str, Any] | None, fields: Sequence[str]) -> list[str]:
    missing: list[str] = []
    if payload is None:
        return list(fields)
    for field in fields:
        if field not in payload or payload[field] is None:
            missing.append(field)
    return missing


def require_fields(payload: Mapping[str, Any] | None, fields: Sequence[str], calculation: str) -> None:
    missing = collect_missing(payload, fields)
    if missing:
        raise MissingPowerConversionInputError(calculation, missing)


def require_cited_efficiency(
    payload: Mapping[str, Any] | None,
    field: str,
    calculation: str,
    *,
    minimum: float = 0.0,
    maximum: float = 1.0,
    exclusive_minimum: bool = True,
) -> dict[str, Any]:
    """Require an explicit efficiency or effectiveness with citation or Unverified tag."""
    if payload is None or field not in payload or payload[field] is None:
        raise MissingPowerConversionInputError(calculation, [field])
    raw = payload[field]
    citation = None
    provenance_tag = None
    source_id = "explicit_cited_design_input"
    if isinstance(raw, Mapping):
        if "value" not in raw or raw["value"] is None:
            raise MissingPowerConversionInputError(calculation, [f"{field}.value"])
        value = raw["value"]
        citation = raw.get("citation") or raw.get("source_citation")
        provenance_tag = raw.get("provenance_tag")
        if raw.get("source_id"):
            source_id = str(raw["source_id"])
            if source_id != "explicit_cited_design_input":
                evaluate_cited_efficiency_source(source_id)
    else:
        value = raw
        citation = payload.get(f"{field}_citation") or payload.get("citation")
        provenance_tag = payload.get(f"{field}_provenance_tag") or payload.get("provenance_tag")
        if payload.get(f"{field}_source_id"):
            source_id = str(payload[f"{field}_source_id"])
            if source_id != "explicit_cited_design_input":
                evaluate_cited_efficiency_source(source_id)
    if not _is_number(value):
        raise PowerConversionError(f"{calculation}: {field} must be a finite number, got {value!r}")
    number = float(value)
    if exclusive_minimum:
        if not (minimum < number <= maximum):
            raise PowerConversionError(
                f"{calculation}: {field} must satisfy {minimum} < value <= {maximum}, got {number}"
            )
    elif not (minimum <= number <= maximum):
        raise PowerConversionError(
            f"{calculation}: {field} must satisfy {minimum} <= value <= {maximum}, got {number}"
        )
    if not citation and provenance_tag != UNVERIFIED_TAG:
        raise MissingPowerConversionInputError(
            calculation,
            [f"{field}.citation (or provenance_tag={UNVERIFIED_TAG})"],
        )
    unverified = not citation
    return {
        "value": number,
        "citation": citation,
        "provenance_tag": UNVERIFIED_TAG if unverified else provenance_tag,
        "unverified": unverified,
        "source_id": source_id,
        "computed_by": "explicit_cited_design_input",
    }


def require_cited_number(
    payload: Mapping[str, Any] | None,
    field: str,
    calculation: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    allow_zero: bool = True,
) -> dict[str, Any]:
    """Require an explicit numeric input with citation or Unverified tag."""
    if payload is None or field not in payload or payload[field] is None:
        raise MissingPowerConversionInputError(calculation, [field])
    raw = payload[field]
    citation = None
    provenance_tag = None
    if isinstance(raw, Mapping):
        if "value" not in raw or raw["value"] is None:
            raise MissingPowerConversionInputError(calculation, [f"{field}.value"])
        value = raw["value"]
        citation = raw.get("citation") or raw.get("source_citation")
        provenance_tag = raw.get("provenance_tag")
    else:
        value = raw
        citation = payload.get(f"{field}_citation") or payload.get("citation")
        provenance_tag = payload.get(f"{field}_provenance_tag") or payload.get("provenance_tag")
    if not _is_number(value):
        raise PowerConversionError(f"{calculation}: {field} must be a finite number, got {value!r}")
    number = float(value)
    if not allow_zero and number == 0.0:
        raise PowerConversionError(f"{calculation}: {field} must be non-zero")
    if minimum is not None and number < minimum:
        raise PowerConversionError(f"{calculation}: {field} must be >= {minimum}, got {number}")
    if maximum is not None and number > maximum:
        raise PowerConversionError(f"{calculation}: {field} must be <= {maximum}, got {number}")
    if not citation and provenance_tag != UNVERIFIED_TAG:
        raise MissingPowerConversionInputError(
            calculation,
            [f"{field}.citation (or provenance_tag={UNVERIFIED_TAG})"],
        )
    unverified = not citation
    return {
        "value": number,
        "citation": citation,
        "provenance_tag": UNVERIFIED_TAG if unverified else provenance_tag,
        "unverified": unverified,
        "computed_by": "explicit_cited_design_input",
    }


def require_positive(payload: Mapping[str, Any] | None, field: str, calculation: str) -> float:
    if payload is None or field not in payload or payload[field] is None:
        raise MissingPowerConversionInputError(calculation, [field])
    value = payload[field]
    if isinstance(value, Mapping):
        value = value.get("value")
    if not _is_number(value) or float(value) <= 0.0:
        raise PowerConversionError(f"{calculation}: {field} must be a positive finite number")
    return float(value)
