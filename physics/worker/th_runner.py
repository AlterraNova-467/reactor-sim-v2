"""Full-core 3D TH run lifecycle (M4-T13).

Follows the neutronics runner patterns: events.jsonl stage_start / heartbeat /
checkpoint / warning / complete / error, cooperative Pause via .pause_request
and checkpoints/checkpoint.json, Cancel via .cancel_request with partial-output
discard, and Interrupted crashes recorded as status failed with failure_reason.
Paused runs are never marked failed.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField
from physics.thermal_hydraulics.solver import (
    THSolveInputs,
    THSolverCancelled,
    THSolverPaused,
    solve_full_core_th,
)
from physics.worker.checkpoint import discard_partial_outputs, read_checkpoint, write_checkpoint
from physics.worker.events import EventWriter, utc_now_iso
from physics.worker.job_folder import JobFolder

RunStatus = Literal["completed", "paused", "cancelled", "failed"]


@dataclass
class THRunResult:
    run_id: str
    status: RunStatus
    job_dir: Path
    accuracy_tier: str
    verified: bool
    verified_reason: str
    th_summary: dict[str, Any] | None = None
    failure_reason: str | None = None


def _cancel_requested(job_dir: Path, cancel_event: threading.Event | None) -> bool:
    return (cancel_event is not None and cancel_event.is_set()) or (
        job_dir / ".cancel_request"
    ).exists()


def _pause_requested(job_dir: Path, pause_event: threading.Event | None) -> bool:
    return (pause_event is not None and pause_event.is_set()) or (job_dir / ".pause_request").exists()


def _write_summary(folder: JobFolder, payload: dict[str, Any]) -> None:
    folder.result_summary_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def run_th_solve(
    *,
    run_id: str,
    job_dir: Path,
    mesh: THMesh,
    power: MappedPowerField,
    inputs: THSolveInputs,
    resume_from_checkpoint: bool = False,
    cancel_event: threading.Event | None = None,
    pause_event: threading.Event | None = None,
    existing_job_folder: JobFolder | None = None,
) -> THRunResult:
    """Run one full-core TH solve with events, Pause/Resume, Cancel and Interrupted handling."""
    job_dir = Path(job_dir)
    folder = existing_job_folder or JobFolder(run_id=run_id, root=job_dir)
    folder.root.mkdir(parents=True, exist_ok=True)
    writer = EventWriter(folder.events_path, run_id, echo_stdout=False)
    resume_state: Mapping[str, Any] | None = None
    if resume_from_checkpoint:
        ckpt = read_checkpoint(folder.root)
        resume_state = ckpt.state
        pause_flag = folder.root / ".pause_request"
        if pause_flag.exists():
            pause_flag.unlink()

    writer.emit(
        "stage_start",
        stage="th_solve_resume" if resume_from_checkpoint else "th_solve",
        progress_pct=0.0,
        payload={
            "resumed": resume_from_checkpoint,
            "accuracy_tier": inputs.accuracy_tier,
            "flow_mode": inputs.flow_mode,
        },
    )

    if _cancel_requested(folder.root, cancel_event):
        discard_partial_outputs(folder.root)
        writer.emit(
            "warning",
            stage="cancelled",
            progress_pct=0.0,
            payload={"reason": "cancelled_before_launch", "partial_outputs_discarded": True},
        )
        return THRunResult(
            run_id=run_id,
            status="cancelled",
            job_dir=folder.root,
            accuracy_tier=inputs.accuracy_tier,
            verified=False,
            verified_reason="Run cancelled by user",
        )

    def _progress(stage: str, done: int, total: int, payload: Mapping[str, Any]) -> None:
        pct = 0.0 if total <= 0 else round((done / total) * 100.0, 2)
        writer.emit(
            "heartbeat",
            stage=stage,
            progress_pct=min(pct, 99.0),
            payload={"completed_channels": done, "total_channels": total, **dict(payload)},
        )

    try:
        result = solve_full_core_th(
            mesh,
            power,
            inputs,
            progress=_progress,
            resume_state=resume_state,
            cancel_check=lambda: _cancel_requested(folder.root, cancel_event),
            pause_check=lambda: _pause_requested(folder.root, pause_event),
        )
    except THSolverPaused as paused:
        write_checkpoint(
            folder.root,
            run_id=run_id,
            stage="th_solve",
            completed_steps=paused.completed_channels,
            total_steps=max(paused.total_channels, 1),
            state=paused.state,
        )
        pct = round((paused.completed_channels / max(paused.total_channels, 1)) * 100.0, 2)
        writer.emit(
            "checkpoint",
            stage="th_solve",
            progress_pct=pct,
            payload={
                "checkpoint_file": "checkpoints/checkpoint.json",
                "completed_channels": paused.completed_channels,
                "total_channels": paused.total_channels,
                "paused": True,
            },
        )
        reason = (
            f"Paused after {paused.completed_channels} of {paused.total_channels} channels; "
            "resume to complete"
        )
        _write_summary(
            folder,
            {
                "schema_version": "1.0.0",
                "run_id": run_id,
                "status": "paused",
                "verified": {"value": False, "reason": reason},
                "accuracy_tier": inputs.accuracy_tier,
            },
        )
        return THRunResult(
            run_id=run_id,
            status="paused",
            job_dir=folder.root,
            accuracy_tier=inputs.accuracy_tier,
            verified=False,
            verified_reason=reason,
        )
    except THSolverCancelled:
        discard_partial_outputs(folder.root)
        writer.emit(
            "warning",
            stage="cancelled",
            progress_pct=0.0,
            payload={"reason": "cancelled_by_user", "partial_outputs_discarded": True},
        )
        return THRunResult(
            run_id=run_id,
            status="cancelled",
            job_dir=folder.root,
            accuracy_tier=inputs.accuracy_tier,
            verified=False,
            verified_reason="Run cancelled by user",
        )
    except Exception as exc:  # noqa: BLE001 - Interrupted / solver failure boundary
        reason = f"interrupted: {type(exc).__name__}: {exc}"
        writer.emit(
            "error",
            stage="th_solve_failed",
            progress_pct=0.0,
            payload={"primary_failure_reason": reason, "interrupted": True},
        )
        _write_summary(
            folder,
            {
                "schema_version": "1.0.0",
                "run_id": run_id,
                "status": "failed",
                "failure_reason": reason,
                "verified": {"value": False, "reason": reason},
                "accuracy_tier": inputs.accuracy_tier,
            },
        )
        return THRunResult(
            run_id=run_id,
            status="failed",
            job_dir=folder.root,
            accuracy_tier=inputs.accuracy_tier,
            verified=False,
            verified_reason=reason,
            failure_reason=reason,
        )

    plot_path = folder.root / "th_plot_data.json"
    plot_path.write_text(json.dumps(result.plot_data, indent=2) + "\n", encoding="utf-8")
    summary = {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "status": "completed",
        "verified": {
            "value": False,
            "reason": "TH solve records accuracy tier; verification remains a neutronics criterion",
        },
        "accuracy_tier": inputs.accuracy_tier,
        "th_summary": result.th_summary,
    }
    _write_summary(folder, summary)
    writer.emit(
        "complete",
        stage="th_solve",
        progress_pct=100.0,
        payload={
            "usable_for_final_margins": result.usable_for_final_margins,
            "accuracy_tier": result.accuracy_tier,
            "regimes_present": result.th_summary.get("regimes_present"),
        },
    )
    with folder.worker_log_path.open("a", encoding="utf-8") as logf:
        logf.write(f"[{utc_now_iso()}] TH solve completed usable={result.usable_for_final_margins}\n")
    return THRunResult(
        run_id=run_id,
        status="completed",
        job_dir=folder.root,
        accuracy_tier=inputs.accuracy_tier,
        verified=False,
        verified_reason=summary["verified"]["reason"],
        th_summary=result.th_summary,
    )
