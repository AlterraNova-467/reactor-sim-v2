"""Load approved M4 coupling records. Values are never invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
APPROVED_CORRELATIONS_PATH = REPO_ROOT / "data" / "thermal_hydraulics" / "approved_correlations.json"

PICARD_RECORD_ID = "PICARD-CONVERGENCE-CRITERIA"
WMP_RECORD_ID = "WMP-TEMPERATURE-TREATMENT"


class ApprovedRecordError(ValueError):
    """Raised when an approved coupling record is missing required fields."""


def load_approved_record(correlation_id: str, path: Path = APPROVED_CORRELATIONS_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = payload.get("correlations") if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise ApprovedRecordError(f"Approved correlations file {path} has no correlations list")
    for record in records:
        if isinstance(record, dict) and record.get("correlation_id") == correlation_id:
            return record
    raise ApprovedRecordError(f"Approved record {correlation_id!r} is missing from {path}")
