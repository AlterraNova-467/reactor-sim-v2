"""Tests for M3-T08 Shannon entropy tracking and source convergence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema

from physics.neutronics.entropy import (
    PROPOSED_SHANNON_ENTROPY_CRITERION,
    evaluate_shannon_entropy_convergence,
)
from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.worker.events import read_events_jsonl

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
SCHEMAS_DIR = REPO_ROOT / "docs" / "schemas"


def _load_ap1000() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))


def test_converged_stationary_entropy_series() -> None:
    # Transient in early inactive batches, then stationary around 6.50 bits
    series = [
        4.80, 5.40, 5.95, 6.30, 6.46, 6.49, 6.51, 6.50, 6.49, 6.51,
        6.50, 6.49, 6.51, 6.50, 6.48, 6.52, 6.50, 6.49, 6.51, 6.50,
    ]
    res = evaluate_shannon_entropy_convergence(series, inactive_batches=10)
    assert res.source_converged is True
    assert res.unconverged_source is False
    assert res.blocked_from_final_margins is False
    assert res.criterion_id == PROPOSED_SHANNON_ENTROPY_CRITERION.criterion_id
    plot = res.to_plot_data()
    assert len(plot["entropy_float64"]) == 20
    assert plot["inactive_end_batch"] == 10


def test_drifting_entropy_flags_unconverged_and_blocks_margins() -> None:
    # Still rising strongly at end of inactive batches
    series = [
        3.0, 3.3, 3.6, 3.9, 4.2, 4.5, 4.8, 5.1, 5.4, 5.7,
        6.0, 6.2, 6.35, 6.45, 6.50, 6.51, 6.50, 6.52, 6.49, 6.51,
    ]
    res = evaluate_shannon_entropy_convergence(series, inactive_batches=10)
    assert res.source_converged is False
    assert res.unconverged_source is True
    assert res.blocked_from_final_margins is True
    assert "Unconverged source" in res.reason
    # Plot data is still exposed even when unconverged
    plot = res.to_plot_data()
    assert plot["unconverged_source"] is True
    assert len(plot["entropy_float64"]) == 20


def test_insufficient_inactive_batches_flags_unconverged() -> None:
    series = [5.1, 5.2, 5.3, 5.4, 5.5, 5.6]
    res = evaluate_shannon_entropy_convergence(series, inactive_batches=2)
    assert res.source_converged is False
    assert res.unconverged_source is True
    assert res.blocked_from_final_margins is True


def test_live_openmc_unconverged_warning_and_float64_plot_data(tmp_path: Path) -> None:
    design = _load_ap1000()
    # With only 2 inactive batches, the proposed criterion must flag unconverged_source
    cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=50,
        seed=17,
        accuracy_tier="screening",
        threads=2,
    )
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", "omc_entropy_unconv_01", cfg)
    assert res.status == "completed"
    assert res.source_converged is False
    assert res.unconverged_source is True
    assert res.blocked_from_final_margins is True
    assert res.verified is False
    assert len(res.shannon_entropy) == 6

    events = read_events_jsonl(res.job_dir / "events.jsonl")
    unconv_warnings = [
        e for e in events
        if e["event_type"] == "warning" and e["payload"].get("warning_code") == "unconverged_source"
    ]
    assert len(unconv_warnings) == 1
    assert unconv_warnings[0]["payload"]["blocked_from_final_margins"] is True

    plot_path = res.job_dir / "entropy_plot_data.json"
    assert plot_path.exists()
    plot_data = json.loads(plot_path.read_text(encoding="utf-8"))
    assert len(plot_data["entropy_float64"]) == 6
    assert plot_data["unconverged_source"] is True

    summary = json.loads((res.job_dir / "result_summary.json").read_text(encoding="utf-8"))
    schema = json.loads((SCHEMAS_DIR / "result_summary.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker()).validate(summary)
    assert summary["shannon_entropy"]["source_converged"] is False
    assert summary["verified"]["value"] is False
