"""Checkpoint write, restore, and partial-output cleanup helpers for the physics worker."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from physics.worker.events import utc_now_iso

CHECKPOINT_FILENAME = "checkpoint.json"


@dataclass(frozen=True)
class CheckpointRecord:
    schema_version: str
    run_id: str
    created_utc: str
    stage: str
    completed_steps: int
    total_steps: int
    progress_pct: float
    state: dict[str, Any]


def checkpoint_path(job_dir: Path) -> Path:
    return job_dir / "checkpoints" / CHECKPOINT_FILENAME


def write_checkpoint(
    job_dir: Path,
    run_id: str,
    stage: str,
    completed_steps: int,
    total_steps: int,
    state: dict[str, Any] | None = None,
) -> Path:
    """Atomically write checkpoints/checkpoint.json inside the run job folder."""
    if total_steps <= 0:
        raise ValueError("total_steps must be positive")
    if completed_steps < 0 or completed_steps > total_steps:
        raise ValueError("completed_steps must be within [0, total_steps]")

    progress_pct = round((completed_steps / total_steps) * 100.0, 2)
    record = CheckpointRecord(
        schema_version="1.0.0",
        run_id=run_id,
        created_utc=utc_now_iso(),
        stage=stage,
        completed_steps=completed_steps,
        total_steps=total_steps,
        progress_pct=progress_pct,
        state=dict(state or {}),
    )
    target = checkpoint_path(job_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(record), indent=2) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target


def read_checkpoint(job_dir: Path) -> CheckpointRecord:
    """Load and validate checkpoints/checkpoint.json from the run job folder."""
    target = checkpoint_path(job_dir)
    raw = json.loads(target.read_text(encoding="utf-8"))
    return CheckpointRecord(
        schema_version=str(raw["schema_version"]),
        run_id=str(raw["run_id"]),
        created_utc=str(raw["created_utc"]),
        stage=str(raw["stage"]),
        completed_steps=int(raw["completed_steps"]),
        total_steps=int(raw["total_steps"]),
        progress_pct=float(raw["progress_pct"]),
        state=dict(raw.get("state") or {}),
    )


def discard_partial_outputs(job_dir: Path) -> None:
    """Discard partial outputs on cancellation while keeping immutable provenance and events."""
    checkpoints_dir = job_dir / "checkpoints"
    if checkpoints_dir.exists():
        shutil.rmtree(checkpoints_dir)
    for name in (
        "result_summary.json",
        "tally_summary.json",
        "coupling_iteration_history.json",
        ".pause_request",
    ):
        p = job_dir / name
        if p.exists():
            p.unlink()
