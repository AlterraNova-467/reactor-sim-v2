"""Unit tests for Playbook P.7 job folders and events.jsonl streaming."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from physics.worker.events import (
    VALID_EVENT_TYPES,
    EventWriter,
    read_events_jsonl,
)
from physics.worker.job_folder import JobFolder


def test_events_jsonl_all_valid_event_types_roundtrip(tmp_path: Path) -> None:
    events_path = tmp_path / "events.jsonl"
    writer = EventWriter(events_path, run_id="py-events-01")

    ordered_types = [
        "stage_start",
        "batch_update",
        "entropy_update",
        "heartbeat",
        "warning",
        "checkpoint",
        "complete",
        "error",
    ]
    assert set(ordered_types) == VALID_EVENT_TYPES

    for idx, ev_type in enumerate(ordered_types):
        writer.emit(
            event_type=ev_type,
            stage="transport",
            progress_pct=idx * 12.5,
            payload={"step": idx},
        )

    parsed = read_events_jsonl(events_path)
    assert len(parsed) == 8
    assert [e["event_type"] for e in parsed] == ordered_types
    assert all(e["run_id"] == "py-events-01" for e in parsed)


def test_events_jsonl_rejects_unknown_event_type_and_bad_progress(tmp_path: Path) -> None:
    events_path = tmp_path / "events.jsonl"
    writer = EventWriter(events_path, run_id="py-events-02")

    with pytest.raises(ValueError, match="Unsupported event_type"):
        writer.emit("not_a_real_event", stage="init", progress_pct=10.0)

    with pytest.raises(ValueError, match="progress_pct out of range"):
        writer.emit("heartbeat", stage="init", progress_pct=101.0)


def test_events_jsonl_job_folder_immutability_and_lazy_checkpoints(tmp_path: Path) -> None:
    folder = JobFolder.initialize(
        tmp_path,
        run_id="py-job-01",
        input_design={"schema_version": "0.1.0", "mode": "probe"},
    )

    assert folder.openmc_xml_dir.is_dir()
    assert folder.input_design_path.is_file()
    assert folder.provenance_path.is_file()
    assert folder.events_path.is_file()
    assert folder.worker_log_path.is_file()
    assert not folder.checkpoints_dir.exists()

    ok, expected, actual = folder.verify_input_design_hash()
    assert ok is True
    assert expected == actual
    assert len(expected) == 64

    mode = stat.S_IMODE(os.stat(folder.input_design_path).st_mode)
    assert (mode & stat.S_IWUSR) == 0

    cp = folder.ensure_checkpoints_dir()
    assert cp.is_dir()

    # Restore write bit before pytest tmp_path cleanup
    os.chmod(folder.input_design_path, stat.S_IRUSR | stat.S_IWUSR)
