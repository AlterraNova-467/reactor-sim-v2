"""Tests for M1-T13 depletion-ready data model and reserved SolverAdapter slot."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from physics.models.depletion_ready import (
    BurnupStep,
    DepletionConfig,
    parse_depletion_config,
    parse_solver_adapter_slot,
)

DESIGN_SCHEMA_PATH = REPO_ROOT / "docs" / "schemas" / "design.schema.json"


def test_depletion_ready_optional_and_valid_schedule() -> None:
    assert parse_depletion_config(None) is None

    disabled = parse_depletion_config({"enabled": False})
    assert disabled == DepletionConfig(enabled=False)

    full = parse_depletion_config(
        {
            "enabled": True,
            "chain": "pwr",
            "burnup_steps": [
                {"duration_days": 30.0, "power_w": 1.0e8},
                {"duration_days": 60.0, "power_w": 0.0},
            ],
            "track_nuclide_inventory": True,
        }
    )
    assert full is not None
    assert full.enabled is True
    assert full.chain == "pwr"
    assert full.track_nuclide_inventory is True
    assert full.burnup_steps == (
        BurnupStep(duration_days=30.0, power_w=1.0e8),
        BurnupStep(duration_days=60.0, power_w=0.0),
    )


def test_depletion_ready_rejects_placeholders_and_invalid_values() -> None:
    with pytest.raises(ValueError, match="null placeholder"):
        parse_depletion_config({"enabled": False, "chain": None})

    with pytest.raises(ValueError, match="chain is required"):
        parse_depletion_config({"enabled": True})

    with pytest.raises(ValueError, match="unsupported depletion chain"):
        parse_depletion_config({"enabled": True, "chain": "invalid_chain"})

    with pytest.raises(ValueError, match="positive"):
        parse_depletion_config(
            {
                "enabled": True,
                "chain": "sfr",
                "burnup_steps": [{"duration_days": 0.0, "power_w": 1.0e6}],
            }
        )

    with pytest.raises(ValueError, match="non-negative"):
        parse_depletion_config(
            {
                "enabled": True,
                "chain": "sfr",
                "burnup_steps": [{"duration_days": 10.0, "power_w": -5.0}],
            }
        )


def test_depletion_ready_solver_adapter_slot_ignore_toggle() -> None:
    assert parse_solver_adapter_slot(None) is None

    slot = parse_solver_adapter_slot({"adapter_id": "external-th-v1", "ignore": True})
    assert slot is not None
    assert slot.adapter_id == "external-th-v1"
    assert slot.ignore_for_run is True
    assert slot.to_dict() == {"adapter_id": "external-th-v1", "ignore": True}

    with pytest.raises(ValueError, match="non-empty"):
        parse_solver_adapter_slot({"adapter_id": "   ", "ignore": False})


def test_depletion_ready_design_schema_accepts_schedule_and_adapter_slot() -> None:
    schema = json.loads(DESIGN_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    depletion_subschema = schema["properties"]["depletion"]
    adapter_subschema = schema["properties"]["solver_adapter"]

    jsonschema.Draft202012Validator(depletion_subschema).validate(
        {
            "enabled": True,
            "chain": "pwr",
            "burnup_steps": [{"duration_days": 15.0, "power_w": 5.0e7}],
            "track_nuclide_inventory": True,
        }
    )
    jsonschema.Draft202012Validator(adapter_subschema).validate(
        {"adapter_id": "external-cfd-v1", "ignore": True}
    )
    assert validator.schema["properties"]["depletion"]["additionalProperties"] is False
