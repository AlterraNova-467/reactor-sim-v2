"""M5-T44 worker eigenvalue mode: arg parsing, quality mapping, pre-run block, events."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from physics.worker.eigenvalue import (
    EigenvalueWorkerError,
    resolve_quality_config,
    run_eigenvalue_mode,
)
from physics.worker.events import read_events_jsonl
from physics.worker.job_folder import JobFolder
from physics.worker.main import parse_args
from physics.worker.openmc_batch_line import (
    COMBINED_KEFF_ESTIMATOR,
    GENERATION_KEFF_ESTIMATOR,
    RUNNING_MEAN_GENERATION_K_ESTIMATOR,
    parse_openmc_eigenvalue_batch_line,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "feasibility" / "ap1000_feasibility.json"


def _openmc_importable() -> bool:
    try:
        import openmc  # noqa: F401
    except ImportError:
        return False
    return True


def _openmc_runtime_available() -> bool:
    try:
        import openmc  # noqa: F401
    except ImportError:
        return False
    xs = os.environ.get("OPENMC_CROSS_SECTIONS", "").strip()
    if xs and Path(xs).is_file():
        return True
    manifest = REPO_ROOT / "data" / "nuclear_data" / "nuclear_data_manifest.json"
    if not manifest.is_file():
        return False
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    libraries = payload.get("libraries") or payload.get("installed_libraries") or []
    if isinstance(libraries, dict):
        libraries = list(libraries.values())
    for entry in libraries:
        if not isinstance(entry, dict):
            continue
        for key in ("cross_sections_xml", "cross_sections", "path"):
            candidate = entry.get(key)
            if candidate and Path(str(candidate)).is_file():
                return True
    return False


def test_parse_args_accepts_eigenvalue_quality_and_custom_counts() -> None:
    args = parse_args(
        [
            "--mode",
            "eigenvalue",
            "--run-id",
            "eig-parse-01",
            "--job-dir",
            "/tmp/eig-parse-01",
            "--quality",
            "custom",
            "--particles",
            "50",
            "--inactive",
            "2",
            "--batches",
            "6",
            "--seed",
            "42",
        ]
    )
    assert args.mode == "eigenvalue"
    assert args.quality == "custom"
    assert args.particles == 50
    assert args.inactive == 2
    assert args.batches == 6
    assert args.seed == 42


@pytest.mark.skipif(not _openmc_importable(), reason="OpenMC is absent on this machine")
def test_quality_maps_to_calibrated_preset_budgets() -> None:
    from physics.neutronics.presets import resolve_preset, resolve_run_config

    for quality in ("quick", "standard", "high"):
        preset, cfg = resolve_quality_config(quality)
        resolution = resolve_preset(quality)  # type: ignore[arg-type]
        expected = resolve_run_config(quality)  # type: ignore[arg-type]
        assert preset == quality
        assert resolution.budget is not None
        assert cfg.particles == resolution.budget.particles
        assert cfg.inactive == resolution.budget.inactive_batches
        assert cfg.batches == expected.batches
        assert cfg.preset == quality
        assert cfg.accuracy_tier == expected.accuracy_tier


def test_custom_quality_requires_and_validates_user_counts() -> None:
    with pytest.raises(EigenvalueWorkerError, match="custom quality requires"):
        resolve_quality_config("custom")
    with pytest.raises(EigenvalueWorkerError, match="batches"):
        resolve_quality_config("custom", particles=50, inactive=6, batches=6)
    _, cfg = resolve_quality_config(
        "custom", particles=50, inactive=2, batches=6, seed=42
    )
    assert cfg.particles == 50
    assert cfg.inactive == 2
    assert cfg.batches == 6
    assert cfg.seed == 42
    assert cfg.preset == "custom"


def test_prerun_block_writes_failed_result_with_findings(tmp_path: Path) -> None:
    run_id = "eig-block-01"
    design = json.loads(FIXTURE.read_text(encoding="utf-8"))
    folder = JobFolder.initialize(tmp_path, run_id, design)

    class _Finding:
        rule_id = "blank_cells"
        code = "UNDEFINED_BLANK_CELLS"
        severity = "error"
        message = "blank cells remain void"
        location = "map[0][0]"
        suggested_fix = None
        source_basis = None

    class _Report:
        findings = (_Finding(),)
        error_count = 1
        warning_count = 0

    class PreRunBlockedError(RuntimeError):
        def __init__(self) -> None:
            self.report = _Report()
            super().__init__("Pre-run gate blocked run (1 error(s): UNDEFINED_BLANK_CELLS)")

    def blocked_runner(*_args: Any, **_kwargs: Any) -> Any:
        raise PreRunBlockedError()

    code = run_eigenvalue_mode(
        run_id,
        folder.root,
        quality="custom",
        particles=50,
        inactive=2,
        batches=6,
        seed=7,
        runner=blocked_runner,
    )
    assert code == 1
    summary = json.loads(folder.result_summary_path.read_text(encoding="utf-8"))
    assert summary["status"] == "failed"
    assert summary["verified"]["value"] is False
    assert "UNDEFINED_BLANK_CELLS" in summary["failure_reason"]
    assert "prerun_findings" not in summary
    findings = json.loads((folder.root / "prerun_findings.json").read_text(encoding="utf-8"))
    assert findings[0]["code"] == "UNDEFINED_BLANK_CELLS"
    events = read_events_jsonl(folder.events_path)
    assert events[-1]["event_type"] == "error"
    assert events[-1]["payload"]["error_code"] == "prerun_blocked"
    assert events[-1]["payload"]["findings"][0]["location"] == "map[0][0]"
    from data.schema_validator import validate_result_summary

    assert validate_result_summary(summary) == []


def test_fake_openmc_output_names_live_keff_estimator() -> None:
    parsed = parse_openmc_eigenvalue_batch_line(
        "      6/1    1.10237   4.20000   1.19207 +/- 0.08252\n"
    )
    assert parsed is not None
    assert parsed["batch"] == 6
    assert parsed["k_generation"] == 1.10237
    assert parsed["k_generation_estimator"] == GENERATION_KEFF_ESTIMATOR
    assert parsed["keff_mean"] == 1.19207
    assert parsed["keff_std_dev"] == 0.08252
    assert parsed["keff_estimator"] == RUNNING_MEAN_GENERATION_K_ESTIMATOR
    inactive = parse_openmc_eigenvalue_batch_line("      1/1    1.05000   3.10000\n")
    assert inactive is not None
    assert "keff_mean" not in inactive
    assert inactive["keff_estimator"] == GENERATION_KEFF_ESTIMATOR


def test_fake_runner_event_emission_and_result_passthrough(tmp_path: Path) -> None:
    run_id = "eig-fake-01"
    design = json.loads(FIXTURE.read_text(encoding="utf-8"))
    folder = JobFolder.initialize(tmp_path, run_id, design)

    def fake_runner(
        design_snapshot: dict[str, Any],
        jobs_root: Path,
        run_id_arg: str,
        config: Any,
        **kwargs: Any,
    ) -> Any:
        assert design_snapshot["fixture_id"] == "ap1000_feasibility"
        assert jobs_root == tmp_path
        assert run_id_arg == run_id
        assert kwargs["existing_job_folder"].root == folder.root
        writer_path = folder.events_path
        from physics.worker.events import EventWriter

        writer = EventWriter(writer_path, run_id_arg, echo_stdout=False)
        writer.emit("stage_start", "eigenvalue", 0.0, {"target_batches": config.batches})
        parsed = parse_openmc_eigenvalue_batch_line(
            "      6/1    1.10237   4.20000   1.19207 +/- 0.08252\n"
        )
        assert parsed is not None
        writer.emit(
            "batch_update",
            "eigenvalue",
            50.0,
            {
                "batch": parsed["batch"],
                "total_batches": config.batches,
                "k_generation": parsed["k_generation"],
                "k_generation_estimator": parsed["k_generation_estimator"],
                "keff_mean": parsed["keff_mean"],
                "keff_std_dev": parsed["keff_std_dev"],
                "keff_estimator": parsed["keff_estimator"],
            },
        )
        writer.emit(
            "entropy_update",
            "eigenvalue",
            50.0,
            {"batch": 3, "shannon_entropy": 4.2},
        )
        writer.emit(
            "heartbeat",
            "eigenvalue",
            50.0,
            {"elapsed_s": 1.5, "last_batch": 3},
        )
        summary = {
            "schema_version": "1.0.0",
            "run_id": run_id_arg,
            "status": "completed",
            "verified": {"value": False, "reason": "fake runner unit path"},
            "accuracy_tier": config.accuracy_tier,
            "keff": {"mean": 1.012, "std_dev": 0.01, "six_sigma": 0.06},
            "shannon_entropy": {"per_batch": [4.2], "source_converged": False},
            "provenance": {
                "solver": "openmc",
                "version": "fake",
                "module_or_script": "physics.neutronics.runner",
                "library": "ENDF/B-VIII.0",
                "seed": config.seed,
                "batches": config.batches,
                "inactive_batches": config.inactive,
                "particles": config.particles,
                "hardware": {"os": "test"},
            },
        }
        folder.result_summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        writer.emit(
            "complete",
            "eigenvalue",
            100.0,
            {
                "keff_mean": 1.012,
                "completed_batches": 6,
                "keff_estimator": COMBINED_KEFF_ESTIMATOR,
            },
        )
        return SimpleNamespace(status="completed")

    code = run_eigenvalue_mode(
        run_id,
        folder.root,
        quality="custom",
        particles=50,
        inactive=2,
        batches=6,
        seed=11,
        runner=fake_runner,
    )
    assert code == 0
    events = read_events_jsonl(folder.events_path)
    types = [ev["event_type"] for ev in events]
    assert "batch_update" in types
    assert "entropy_update" in types
    batch = next(ev for ev in events if ev["event_type"] == "batch_update")
    assert batch["payload"]["batch"] == 6
    assert batch["payload"]["keff_mean"] == 1.19207
    assert batch["payload"]["keff_estimator"] == RUNNING_MEAN_GENERATION_K_ESTIMATOR
    complete = next(ev for ev in events if ev["event_type"] == "complete")
    assert complete["payload"]["keff_estimator"] == COMBINED_KEFF_ESTIMATOR
    summary = json.loads(folder.result_summary_path.read_text(encoding="utf-8"))
    assert summary["keff"]["mean"] == 1.012
    assert "th_summary" not in summary
    stored = json.loads((folder.root / "run_config.json").read_text(encoding="utf-8"))
    assert stored["quality"] == "custom"
    assert stored["particles"] == 50


def test_paused_fake_runner_is_not_failed(tmp_path: Path) -> None:
    run_id = "eig-pause-01"
    design = json.loads(FIXTURE.read_text(encoding="utf-8"))
    folder = JobFolder.initialize(tmp_path, run_id, design)

    def paused_runner(*_args: Any, **kwargs: Any) -> Any:
        folder.result_summary_path.write_text(
            json.dumps(
                {
                    "schema_version": "1.0.0",
                    "run_id": run_id,
                    "status": "paused",
                    "verified": {"value": False, "reason": "Paused at batch 3 of 6; resume to complete"},
                    "accuracy_tier": "screening",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        return SimpleNamespace(status="paused")

    code = run_eigenvalue_mode(
        run_id,
        folder.root,
        quality="custom",
        particles=50,
        inactive=2,
        batches=6,
        seed=3,
        runner=paused_runner,
    )
    assert code == 0
    summary = json.loads(folder.result_summary_path.read_text(encoding="utf-8"))
    assert summary["status"] == "paused"


@pytest.mark.skipif(
    not _openmc_runtime_available(),
    reason="OpenMC or cross sections are absent on this machine",
)
def test_live_worker_cli_small_eigenvalue_run(tmp_path: Path) -> None:
    from physics.worker.main import main

    run_id = "eig-live-01"
    design = json.loads(FIXTURE.read_text(encoding="utf-8"))
    folder = JobFolder.initialize(tmp_path, run_id, design)
    code = main(
        [
            "--mode",
            "eigenvalue",
            "--run-id",
            run_id,
            "--job-dir",
            str(folder.root),
            "--quality",
            "custom",
            "--particles",
            "50",
            "--inactive",
            "2",
            "--batches",
            "6",
            "--seed",
            "42",
        ]
    )
    assert code == 0
    summary = json.loads(folder.result_summary_path.read_text(encoding="utf-8"))
    assert summary["status"] == "completed"
    assert "keff" in summary
    assert "shannon_entropy" in summary
    events = read_events_jsonl(folder.events_path)
    batch_events = [ev for ev in events if ev["event_type"] == "batch_update"]
    assert batch_events
    assert batch_events[-1]["payload"]["keff_estimator"] in {
        GENERATION_KEFF_ESTIMATOR,
        RUNNING_MEAN_GENERATION_K_ESTIMATOR,
    }
    complete = next(ev for ev in events if ev["event_type"] == "complete")
    assert complete["payload"]["keff_estimator"] == COMBINED_KEFF_ESTIMATOR
