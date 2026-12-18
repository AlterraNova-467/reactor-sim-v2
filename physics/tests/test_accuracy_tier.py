"""Tests for M3-T14 explicit accuracy_tier rules, schema invariants, and multi-run rollups."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from physics.neutronics.accuracy_tier import (
    aggregate_multi_run_accuracy_tier,
    assert_result_has_accuracy_tier,
    resolve_accuracy_tier,
)
from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.neutronics.tallies import TallyConfig
from physics.worker.events import read_events_jsonl

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
SCHEMAS_DIR = REPO_ROOT / "docs" / "schemas"


def _load_ap1000() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))


def _validate_result_schema(instance: dict[str, Any]) -> list[str]:
    schema = json.loads((SCHEMAS_DIR / "result_summary.schema.json").read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    return [e.message for e in validator.iter_errors(instance)]


def test_accuracy_tier_single_run_rules_no_silent_upgrade() -> None:
    # Quick screening default when 6-sigma is not met
    r_quick_screen = resolve_accuracy_tier(
        preset="quick", verified=False, source_converged=True, keff_six_sigma=0.002
    )
    assert r_quick_screen.accuracy_tier == "screening"
    assert r_quick_screen.verified is False

    # Quick qualifies for verification ONLY when both converged AND 6*sigma <= 0.0005
    r_quick_ver = resolve_accuracy_tier(
        preset="quick", verified=True, source_converged=True, keff_six_sigma=0.0004
    )
    assert r_quick_ver.accuracy_tier == "verification"
    assert r_quick_ver.verified is True

    # Standard/High with unconverged source MUST stay screening even if 6*sigma <= 0.0005
    r_std_unconv = resolve_accuracy_tier(
        preset="standard", verified=True, source_converged=False, keff_six_sigma=0.0003
    )
    assert r_std_unconv.accuracy_tier == "screening"
    assert r_std_unconv.verified is False

    # High with 6*sigma > 0.0005 MUST stay screening (never silently upgraded)
    r_high_unver = resolve_accuracy_tier(
        preset="high", verified=True, source_converged=True, keff_six_sigma=0.0006
    )
    assert r_high_unver.accuracy_tier == "screening"
    assert r_high_unver.verified is False

    # High with both converged AND 6*sigma <= 0.0005 -> verification
    r_high_ver = resolve_accuracy_tier(
        preset="high", verified=True, source_converged=True, keff_six_sigma=0.00049
    )
    assert r_high_ver.accuracy_tier == "verification"
    assert r_high_ver.verified is True


def test_accuracy_tier_runtime_guard_and_schema_invariant() -> None:
    with pytest.raises(ValueError, match="missing required 'accuracy_tier'"):
        assert_result_has_accuracy_tier({"run_id": "r1"})

    with pytest.raises(ValueError, match="Invalid accuracy_tier"):
        assert_result_has_accuracy_tier({"run_id": "r1", "accuracy_tier": "gold"})

    with pytest.raises(ValueError, match="silent upgrade forbidden"):
        assert_result_has_accuracy_tier(
            {"run_id": "r1", "accuracy_tier": "verification", "verified": {"value": False, "reason": "cap"}}
        )

    # Schema must reject missing accuracy_tier and reject verified=True when 6*sigma > 0.0005
    no_tier_payload = {
        "schema_version": "1.0.0",
        "run_id": "r_no_tier",
        "status": "completed",
        "verified": {"value": False, "reason": "max_batch_cap_reached"},
        "keff": {"mean": 1.0, "std_dev": 0.001, "six_sigma": 0.006},
        "shannon_entropy": {"per_batch": [1.0, 1.0], "source_converged": True},
        "provenance": {
            "solver": "openmc",
            "version": "0.16.0",
            "library": "ENDF/B-VIII.0",
            "seed": 1,
            "batches": 10,
            "particles": 100,
            "hardware": {"cpu": "test"},
        },
    }
    assert _validate_result_schema(no_tier_payload), "result_summary.schema.json must require accuracy_tier"

    bad_verified_payload = {
        **no_tier_payload,
        "accuracy_tier": "verification",
        "verified": {"value": True, "reason": "illegal"},
    }
    assert _validate_result_schema(bad_verified_payload), "result_summary.schema.json must reject verified=True when 6*sigma > 0.0005"


def test_accuracy_tier_multi_run_child_rollup() -> None:
    ver_child = {"run_id": "child_a", "accuracy_tier": "verification", "verified": {"value": True, "reason": "ok"}}
    ver_child_2 = {"run_id": "child_b", "accuracy_tier": "verification", "verified": {"value": True, "reason": "ok"}}
    scr_child = {"run_id": "child_c", "accuracy_tier": "screening", "verified": {"value": False, "reason": "quick"}}

    all_ver = aggregate_multi_run_accuracy_tier([ver_child, ver_child_2])
    assert all_ver.accuracy_tier == "verification"
    assert all_ver.all_verified is True
    assert len(all_ver.child_accuracy_tiers) == 2

    mixed = aggregate_multi_run_accuracy_tier([ver_child, scr_child])
    assert mixed.accuracy_tier == "screening"
    assert mixed.all_verified is False
    assert [c.accuracy_tier for c in mixed.child_accuracy_tiers] == ["verification", "screening"]

    with pytest.raises(ValueError, match="at least one child"):
        aggregate_multi_run_accuracy_tier([])


def test_live_openmc_accuracy_tier_propagated_across_all_artifacts(tmp_path: Path) -> None:
    design = _load_ap1000()
    cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=50,
        seed=14,
        accuracy_tier="verification",  # requested verification, but small budget cannot meet 6-sigma -> must stay screening
        preset="standard",
        threads=2,
        tally_config=TallyConfig(enable_tallies=True, axial_zones=10, mesh_xy_dimension=(4, 4), thermal_power_W=3.4e9),
        thermal_power_W=3.4e9,
    )
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", "omc_t14_01", cfg)
    assert res.status == "completed"
    # Must NOT be silently upgraded to verification
    assert res.verified is False
    assert res.accuracy_tier == "screening"

    rs = json.loads((res.job_dir / "result_summary.json").read_text(encoding="utf-8"))
    ts = json.loads((res.job_dir / "tally_summary.json").read_text(encoding="utf-8"))
    assert _validate_result_schema(rs) == []
    assert rs["accuracy_tier"] == "screening"
    assert ts["accuracy_tier"] == "screening"
    assert ts["verified"] is False

    events = read_events_jsonl(res.job_dir / "events.jsonl")
    complete_ev = [e for e in events if e["event_type"] == "complete"]
    assert len(complete_ev) == 1
    assert complete_ev[0]["payload"]["accuracy_tier"] == "screening"
