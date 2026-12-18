"""Live OpenMC 0.16.0 eigenvalue runner tests (M3-T07)."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import jsonschema

from physics.neutronics.runner import (
    EigenvalueRunConfig,
    classify_openmc_failure,
    run_openmc_eigenvalue,
)
from physics.worker.checkpoint import read_checkpoint
from physics.worker.events import read_events_jsonl

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
SCHEMAS_DIR = REPO_ROOT / "docs" / "schemas"


def _load_ap1000() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))


def _validate_against_schema(instance: dict[str, Any], schema_filename: str) -> None:
    schema = json.loads((SCHEMAS_DIR / schema_filename).read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = list(validator.iter_errors(instance))
    assert not errors, f"Schema validation errors for {schema_filename}: {[e.message for e in errors]}"


def test_live_openmc_eigenvalue_run_events_and_schemas(tmp_path: Path) -> None:
    design = _load_ap1000()
    cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=50,
        seed=42,
        accuracy_tier="screening",
        threads=2,
    )
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", "omc_live_01", cfg)

    assert res.status == "completed"
    assert res.wake_lock_released is True
    assert res.keff_mean is not None and 0.2 < res.keff_mean < 2.0
    assert res.keff_std_dev is not None and res.keff_std_dev >= 0.0
    assert res.completed_batches == 6
    assert len(res.shannon_entropy) == 6
    assert res.statepoint_path is not None and res.statepoint_path.exists()

    events = read_events_jsonl(res.job_dir / "events.jsonl")
    event_types = {e["event_type"] for e in events}
    assert {"stage_start", "batch_update", "entropy_update", "complete"}.issubset(event_types)
    for ev in events:
        _validate_against_schema(ev, "events.schema.json")

    result_summary = json.loads((res.job_dir / "result_summary.json").read_text(encoding="utf-8"))
    _validate_against_schema(result_summary, "result_summary.schema.json")

    provenance = json.loads((res.job_dir / "provenance.json").read_text(encoding="utf-8"))
    _validate_against_schema(provenance, "provenance.schema.json")
    assert provenance["execution_state"] == "executed"
    assert provenance["solver"] == "openmc"
    assert provenance["version"] == "0.16.0"
    assert provenance["seed"] == 42
    assert provenance["batches"] == 6
    assert provenance["particles"] == 50

    assert (res.job_dir / "tally_summary.json").exists()
    assert (res.job_dir / "worker.log").exists()


def test_live_openmc_pause_checkpoint_and_resume(tmp_path: Path) -> None:
    design = _load_ap1000()
    jobs_root = tmp_path / "jobs"
    cfg = EigenvalueRunConfig(
        batches=8,
        inactive=2,
        particles=50,
        seed=101,
        accuracy_tier="screening",
        threads=2,
    )

    paused = run_openmc_eigenvalue(
        design,
        jobs_root,
        "omc_pause_resume_01",
        cfg,
        pause_after_batch=4,
    )
    assert paused.status == "paused"
    assert paused.wake_lock_released is True
    assert paused.completed_batches == 4

    ckpt = read_checkpoint(paused.job_dir)
    assert ckpt.completed_steps == 4
    assert ckpt.total_steps == 8
    assert (paused.job_dir / ckpt.state["statepoint_file"]).exists()

    paused_summary = json.loads((paused.job_dir / "result_summary.json").read_text(encoding="utf-8"))
    assert paused_summary["status"] == "paused"
    _validate_against_schema(paused_summary, "result_summary.schema.json")

    resumed = run_openmc_eigenvalue(
        design,
        jobs_root,
        "omc_pause_resume_01",
        cfg,
        resume_from_checkpoint=True,
    )
    assert resumed.status == "completed"
    assert resumed.wake_lock_released is True
    assert resumed.completed_batches == 8
    assert len(resumed.shannon_entropy) == 8
    assert resumed.keff_mean is not None and 0.2 < resumed.keff_mean < 2.0

    events = read_events_jsonl(resumed.job_dir / "events.jsonl")
    assert any(e["event_type"] == "checkpoint" for e in events)
    assert any(e["event_type"] == "complete" for e in events)


def test_cancel_discards_partial_outputs_and_preserves_provenance(tmp_path: Path) -> None:
    design = _load_ap1000()
    cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=50,
        seed=7,
        threads=2,
    )
    cancel_ev = threading.Event()
    cancel_ev.set()

    res = run_openmc_eigenvalue(
        design,
        tmp_path / "jobs",
        "omc_cancel_01",
        cfg,
        cancel_event=cancel_ev,
    )
    assert res.status == "cancelled"
    assert res.wake_lock_released is True
    assert not (res.job_dir / "result_summary.json").exists()
    assert not (res.job_dir / "tally_summary.json").exists()
    assert not (res.job_dir / "checkpoints").exists()
    assert (res.job_dir / "provenance.json").exists()
    assert (res.job_dir / "events.jsonl").exists()


def test_structured_error_reporting_on_nuclear_data_failure(tmp_path: Path) -> None:
    code1, msg1 = classify_openmc_failure(1, "ERROR: Too many particles have been lost")
    assert code1 == "lost_particles" and "lost particles" in msg1.lower()
    code2, msg2 = classify_openmc_failure(1, "ERROR: Could not find nuclide U235 in cross_sections.xml")
    assert code2 == "nuclear_data_error" and "nuclear data" in msg2.lower()

    design = _load_ap1000()
    cfg = EigenvalueRunConfig(batches=4, inactive=1, particles=20, seed=3, threads=2)
    res = run_openmc_eigenvalue(
        design,
        tmp_path / "jobs",
        "omc_err_01",
        cfg,
        cross_sections_override=tmp_path / "missing_cross_sections.xml",
    )
    assert res.status == "failed"
    assert res.wake_lock_released is True
    assert res.failure_reason is not None and len(res.failure_reason) > 0

    summary = json.loads((res.job_dir / "result_summary.json").read_text(encoding="utf-8"))
    assert summary["status"] == "failed"
    assert summary["failure_reason"] == res.failure_reason
    _validate_against_schema(summary, "result_summary.schema.json")

    events = read_events_jsonl(res.job_dir / "events.jsonl")
    assert any(e["event_type"] == "error" for e in events)
    assert (res.job_dir / "worker.log").stat().st_size > 0
