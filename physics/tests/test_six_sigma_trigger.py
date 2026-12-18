"""Tests for M3-T09 6-sigma std-dev trigger, max batch cap, float64 storage, and k-eff display."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.neutronics.verification import (
    ONE_SIGMA_KEFF_THRESHOLD,
    SIX_SIGMA_KEFF_LIMIT,
    build_keff_trigger_settings,
    evaluate_verification,
    format_keff_display,
    supported_keff_decimal_places,
)
from physics.worker.events import read_events_jsonl

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"


def _load_ap1000() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))


def test_six_sigma_constants_and_trigger_builder() -> None:
    assert pytest.approx(0.0005, rel=0, abs=1e-12) == SIX_SIGMA_KEFF_LIMIT
    assert pytest.approx(8.333333333333333e-5, rel=1e-12) == ONE_SIGMA_KEFF_THRESHOLD

    std_trig = build_keff_trigger_settings(preset="standard", batches=20, max_batches=200)
    assert std_trig is not None
    assert std_trig.active is True
    assert std_trig.trigger_type == "std_dev"
    assert std_trig.threshold == ONE_SIGMA_KEFF_THRESHOLD
    assert std_trig.max_batches == 200

    with pytest.raises(ValueError):
        build_keff_trigger_settings(preset="high", batches=20, max_batches=None)


def test_keff_display_formatting_never_exceeds_supported_digits() -> None:
    assert supported_keff_decimal_places(0.00008) == 3
    assert format_keff_display(1.00241, 0.00008) == "1.002 (1 sigma = 8.0 pcm, 6 sigma = 48.0 pcm)"

    assert supported_keff_decimal_places(0.008) == 2
    assert format_keff_display(1.0149, 0.008) == "1.01 (1 sigma = 800.0 pcm, 6 sigma = 4800.0 pcm)"

    assert supported_keff_decimal_places(0.06) == 1
    assert format_keff_display(1.14, 0.06) == "1.1 (1 sigma = 6000.0 pcm, 6 sigma = 36000.0 pcm)"


def test_verification_gate_requires_both_convergence_and_six_sigma() -> None:
    ok = evaluate_verification(
        keff_mean=1.00123456789,
        keff_std_dev=7.5e-5,
        source_converged=True,
        source_reason="converged",
        completed_batches=80,
        preset="quick",
    )
    assert ok.verified is True
    assert ok.accuracy_tier == "verification"

    quick_unmet = evaluate_verification(
        keff_mean=1.00123456789,
        keff_std_dev=5.0e-4,
        source_converged=True,
        source_reason="converged",
        completed_batches=30,
        preset="quick",
    )
    assert quick_unmet.verified is False
    assert quick_unmet.accuracy_tier == "screening"

    unconv = evaluate_verification(
        keff_mean=1.00123456789,
        keff_std_dev=5.0e-5,
        source_converged=False,
        source_reason="Unconverged source: drifting",
        completed_batches=80,
        preset="standard",
    )
    assert unconv.verified is False
    assert "Unconverged source" in unconv.reason


def test_live_openmc_trigger_reached_stops_before_max_batch_cap(tmp_path: Path) -> None:
    design = _load_ap1000()
    # Loose test threshold (0.08) so OpenMC 0.16.0 std_dev trigger fires early before cap=20
    cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=50,
        seed=23,
        accuracy_tier="screening",
        preset="custom",
        keff_trigger_std_dev=0.08,
        trigger_max_batches=20,
        trigger_batch_interval=2,
        threads=2,
    )
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", "omc_trig_reached_01", cfg)
    assert res.status == "completed"
    assert res.trigger_satisfied is True
    assert res.max_batch_cap_reached is False
    assert res.completed_batches < 20
    # Full float64 stored in result_summary.json
    summary = json.loads((res.job_dir / "result_summary.json").read_text(encoding="utf-8"))
    assert isinstance(summary["keff"]["mean"], float)
    assert isinstance(summary["keff"]["std_dev"], float)
    assert summary["keff"]["six_sigma"] == pytest.approx(6.0 * summary["keff"]["std_dev"], rel=1e-12)


def test_live_openmc_max_batch_cap_reached_marks_unverified(tmp_path: Path) -> None:
    design = _load_ap1000()
    # Production 6-sigma threshold (8.33e-5) with tight cap=10 so cap is reached cleanly
    cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=50,
        seed=29,
        accuracy_tier="verification",
        preset="standard",
        keff_trigger_std_dev=ONE_SIGMA_KEFF_THRESHOLD,
        trigger_max_batches=10,
        trigger_batch_interval=2,
        threads=2,
    )
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", "omc_trig_cap_01", cfg)
    assert res.status == "completed"
    assert res.completed_batches == 10
    assert res.max_batch_cap_reached is True
    assert res.verified is False
    events = read_events_jsonl(res.job_dir / "events.jsonl")
    assert any(
        e["event_type"] == "warning" and e["payload"].get("warning_code") == "max_batch_cap_reached"
        for e in events
    )
