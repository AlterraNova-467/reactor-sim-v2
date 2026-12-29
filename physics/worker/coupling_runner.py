"""Coupled OpenMC-TH Picard run lifecycle (M4-T14).

Follows the neutronics and TH runners: events.jsonl, Pause/Resume, Cancel and
Interrupted handling. Paused runs are never marked failed. Hitting the approved
iteration cap marks the result Unverified with the reason.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from physics.coupling.picard import (
    PicardCancelled,
    PicardConfig,
    PicardPaused,
    run_picard_coupling,
)
from physics.worker.checkpoint import discard_partial_outputs, read_checkpoint, write_checkpoint
from physics.worker.events import EventWriter, utc_now_iso
from physics.worker.job_folder import JobFolder

RunStatus = Literal["completed", "paused", "cancelled", "failed"]


@dataclass
class CouplingRunResult:
    run_id: str
    status: RunStatus
    job_dir: Path
    accuracy_tier: str
    verified: bool
    verified_reason: str
    coupling_summary: dict[str, Any] | None = None
    failure_reason: str | None = None


def _cancel_requested(job_dir: Path, cancel_event: threading.Event | None) -> bool:
    return (cancel_event is not None and cancel_event.is_set()) or (
        job_dir / ".cancel_request"
    ).exists()


def _pause_requested(job_dir: Path, pause_event: threading.Event | None) -> bool:
    return (pause_event is not None and pause_event.is_set()) or (job_dir / ".pause_request").exists()


def _write_summary(folder: JobFolder, payload: dict[str, Any]) -> None:
    folder.result_summary_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _omit_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _omit_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_omit_none(v) for v in value]
    return value


def run_coupled_picard(
    config: PicardConfig,
    *,
    resume_from_checkpoint: bool = False,
    cancel_event: threading.Event | None = None,
    pause_event: threading.Event | None = None,
    existing_job_folder: JobFolder | None = None,
) -> CouplingRunResult:
    jobs_root = Path(config.jobs_root)
    if existing_job_folder is not None:
        folder = existing_job_folder
    elif resume_from_checkpoint:
        folder = JobFolder(run_id=config.run_id, root=jobs_root / config.run_id)
    else:
        folder = JobFolder.initialize(jobs_root, config.run_id, config.design_snapshot)
    writer = EventWriter(folder.events_path, config.run_id, echo_stdout=False)
    resume_state = None
    if resume_from_checkpoint:
        ckpt = read_checkpoint(folder.root)
        resume_state = ckpt.state
        pause_flag = folder.root / ".pause_request"
        if pause_flag.exists():
            pause_flag.unlink()

    writer.emit(
        "stage_start",
        stage="picard_resume" if resume_from_checkpoint else "picard_coupling",
        progress_pct=0.0,
        payload={"resumed": resume_from_checkpoint, "accuracy_tier": config.eigenvalue.accuracy_tier},
    )

    if _cancel_requested(folder.root, cancel_event):
        discard_partial_outputs(folder.root)
        writer.emit(
            "warning",
            stage="cancelled",
            progress_pct=0.0,
            payload={"reason": "cancelled_before_launch", "partial_outputs_discarded": True},
        )
        return CouplingRunResult(
            run_id=config.run_id,
            status="cancelled",
            job_dir=folder.root,
            accuracy_tier=config.eigenvalue.accuracy_tier,
            verified=False,
            verified_reason="Run cancelled by user",
        )

    def _progress(done: int, total: int, payload: Any) -> None:
        pct = 0.0 if total <= 0 else round((done / total) * 100.0, 2)
        writer.emit(
            "heartbeat",
            stage="picard_coupling",
            progress_pct=min(pct, 99.0),
            payload={"iteration": done, "iteration_cap": total, **dict(payload)},
        )

    try:
        result = run_picard_coupling(
            config,
            resume_state=resume_state,
            cancel_check=lambda: _cancel_requested(folder.root, cancel_event),
            pause_check=lambda: _pause_requested(folder.root, pause_event),
            progress=_progress,
        )
    except PicardPaused as paused:
        write_checkpoint(
            folder.root,
            run_id=config.run_id,
            stage="picard_coupling",
            completed_steps=paused.completed_iterations,
            total_steps=max(paused.total_iterations, 1),
            state=paused.state,
        )
        pct = round((paused.completed_iterations / max(paused.total_iterations, 1)) * 100.0, 2)
        writer.emit(
            "checkpoint",
            stage="picard_coupling",
            progress_pct=pct,
            payload={
                "checkpoint_file": "checkpoints/checkpoint.json",
                "completed_iterations": paused.completed_iterations,
                "paused": True,
            },
        )
        reason = (
            f"Paused after {paused.completed_iterations} of {paused.total_iterations} "
            "Picard iterations; resume to complete"
        )
        _write_summary(
            folder,
            {
                "schema_version": "1.0.0",
                "run_id": config.run_id,
                "status": "paused",
                "verified": {"value": False, "reason": reason},
                "accuracy_tier": config.eigenvalue.accuracy_tier,
            },
        )
        return CouplingRunResult(
            run_id=config.run_id,
            status="paused",
            job_dir=folder.root,
            accuracy_tier=config.eigenvalue.accuracy_tier,
            verified=False,
            verified_reason=reason,
        )
    except PicardCancelled:
        discard_partial_outputs(folder.root)
        writer.emit(
            "warning",
            stage="cancelled",
            progress_pct=0.0,
            payload={"reason": "cancelled_by_user", "partial_outputs_discarded": True},
        )
        return CouplingRunResult(
            run_id=config.run_id,
            status="cancelled",
            job_dir=folder.root,
            accuracy_tier=config.eigenvalue.accuracy_tier,
            verified=False,
            verified_reason="Run cancelled by user",
        )
    except Exception as exc:  # noqa: BLE001 - Interrupted / solver failure boundary
        reason = f"interrupted: {type(exc).__name__}: {exc}"
        writer.emit(
            "error",
            stage="picard_failed",
            progress_pct=0.0,
            payload={"primary_failure_reason": reason, "interrupted": True},
        )
        _write_summary(
            folder,
            {
                "schema_version": "1.0.0",
                "run_id": config.run_id,
                "status": "failed",
                "failure_reason": reason,
                "verified": {"value": False, "reason": reason},
                "accuracy_tier": config.eigenvalue.accuracy_tier,
            },
        )
        return CouplingRunResult(
            run_id=config.run_id,
            status="failed",
            job_dir=folder.root,
            accuracy_tier=config.eigenvalue.accuracy_tier,
            verified=False,
            verified_reason=reason,
            failure_reason=reason,
        )

    history_path = folder.root / "coupling_iteration_history.json"
    history_payload = {
        "run_id": config.run_id,
        "series": {
            "keff": [row["keff"] for row in result.history],
            "max_fuel_temperature_K": [row["max_fuel_temperature_K"] for row in result.history],
            "max_relative_pin_zone_power_change": [
                row["max_relative_pin_zone_power_change"] for row in result.history
            ],
        },
        "history": result.history,
        "export_formats": ["png", "svg"],
    }
    history_path.write_text(json.dumps(_omit_none(history_payload), indent=2) + "\n", encoding="utf-8")

    summary = {
        "schema_version": "1.0.0",
        "run_id": config.run_id,
        "status": "completed",
        "verified": {"value": result.verified, "reason": result.verified_reason},
        "accuracy_tier": config.eigenvalue.accuracy_tier,
        "keff": result.keff,
        "th_summary": result.th_summary,
        "coupling_summary": result.coupling_summary,
        "provenance": {
            "solver": "openmc_th_picard",
            "version": "M4-T14",
            "module_or_script": "physics.worker.coupling_runner",
            "library": result.coupling_summary["temperature_treatment"]["nuclear_data_library"],
            "seed": config.eigenvalue.seed,
            "batches": config.eigenvalue.batches,
            "particles": config.eigenvalue.particles,
            "hardware": {"source": "coupled_parent_run"},
            "wmp_active": result.coupling_summary["temperature_treatment"]["wmp_active"],
            "temperature_method": result.coupling_summary["temperature_treatment"][
                "temperature_method"
            ],
        },
    }
    if result.coupling_summary.get("feedback_spatial_resolution"):
        summary["provenance"]["feedback_spatial_resolution"] = result.coupling_summary[
            "feedback_spatial_resolution"
        ]
    # Shannon entropy for the parent is taken from the last child OpenMC run when present.
    last_child = result.history[-1]["child_run_id"]
    child_summary_path = Path(config.jobs_root) / last_child / "result_summary.json"
    if child_summary_path.is_file():
        child_summary = json.loads(child_summary_path.read_text(encoding="utf-8"))
        if "shannon_entropy" not in child_summary:
            raise RuntimeError(
                "last Picard OpenMC child result_summary.json is missing shannon_entropy"
            )
        summary["shannon_entropy"] = child_summary["shannon_entropy"]
        if child_summary.get("accuracy_tier"):
            summary["accuracy_tier"] = child_summary["accuracy_tier"]
    if not result.converged:
        summary["verified"] = {"value": False, "reason": result.verified_reason}
    summary = _omit_none(summary)
    _write_summary(folder, summary)
    writer.emit(
        "complete",
        stage="picard_coupling",
        progress_pct=100.0,
        payload={
            "converged": result.converged,
            "iterations": result.iterations,
            "verified": summary["verified"]["value"],
        },
    )
    with folder.worker_log_path.open("a", encoding="utf-8") as logf:
        logf.write(
            f"[{utc_now_iso()}] Picard coupling completed converged={result.converged} "
            f"iterations={result.iterations}\n"
        )
    return CouplingRunResult(
        run_id=config.run_id,
        status="completed",
        job_dir=folder.root,
        accuracy_tier=str(summary["accuracy_tier"]),
        verified=bool(summary["verified"]["value"]),
        verified_reason=str(summary["verified"]["reason"]),
        coupling_summary=result.coupling_summary,
    )
