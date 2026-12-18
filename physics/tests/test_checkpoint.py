"""Tests for worker checkpoint write, restore, and partial-output discard."""

from __future__ import annotations

from pathlib import Path

from physics.worker.checkpoint import (
    checkpoint_path,
    discard_partial_outputs,
    read_checkpoint,
    write_checkpoint,
)


def test_checkpoint_write_restore_and_discard(tmp_path: Path) -> None:
    job_dir = tmp_path / "run-ckpt-1"
    job_dir.mkdir(parents=True)
    (job_dir / "input_design.json").write_text('{"id": "d1"}\n', encoding="utf-8")
    (job_dir / "result_summary.json").write_text('{"status": "partial"}\n', encoding="utf-8")

    path = write_checkpoint(
        job_dir=job_dir,
        run_id="run-ckpt-1",
        stage="transport",
        completed_steps=4,
        total_steps=10,
        state={"batch": 4},
    )
    assert path == checkpoint_path(job_dir)
    assert path.exists()

    loaded = read_checkpoint(job_dir)
    assert loaded.run_id == "run-ckpt-1"
    assert loaded.completed_steps == 4
    assert loaded.total_steps == 10
    assert loaded.progress_pct == 40.0
    assert loaded.state == {"batch": 4}

    discard_partial_outputs(job_dir)
    assert not (job_dir / "checkpoints").exists()
    assert not (job_dir / "result_summary.json").exists()
    assert (job_dir / "input_design.json").exists()
