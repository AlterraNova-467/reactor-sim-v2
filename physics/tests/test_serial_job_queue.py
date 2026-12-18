"""Tests for M3-T06 serial job queue and multi-run orchestration."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from physics.prerun import PreRunBlockedError
from physics.worker import (
    MAX_WORKER_RESTARTS,
    QueuedRunSpec,
    QueueTransitionError,
    SerialJobQueue,
    WorkerCancelSignal,
    WorkerPauseSignal,
)
from physics.worker.checkpoint import read_checkpoint
from physics.worker.events import read_events_jsonl
from physics.worker.job_folder import JobFolder

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "feasibility"


def _load_ap1000_fixture() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))


def test_serial_queue_executes_strictly_one_at_a_time(tmp_path: Path) -> None:
    design = _load_ap1000_fixture()
    queue = SerialJobQueue(tmp_path / "jobs")
    queue.enqueue(QueuedRunSpec(run_id="run_01", design_snapshot=design, label="first"))
    queue.enqueue(QueuedRunSpec(run_id="run_02", design_snapshot=design, label="second"))

    active_snapshots: list[str | None] = []

    def executor(folder: JobFolder, spec: QueuedRunSpec, attempt: int) -> dict[str, Any]:
        active_snapshots.append(queue.active_run_id)
        # Attempting to start another run while one is active must be rejected.
        with pytest.raises(QueueTransitionError):
            queue.run_next(executor)
        assert folder.input_design_path.exists()
        assert folder.provenance_path.exists()
        return {"run_id": spec.run_id, "attempt": attempt}

    results = queue.run_all(executor)
    assert [r.spec.run_id for r in results] == ["run_01", "run_02"]
    assert all(r.state == "completed" for r in results)
    assert active_snapshots == ["run_01", "run_02"]
    assert queue.execution_order == ["run_01", "run_02"]


def test_prerun_gate_blocks_before_job_folder_creation(tmp_path: Path) -> None:
    design = _load_ap1000_fixture()
    # Introduce a missing material reference on a fuel subpart so M3-T05 pre-run gate blocks
    sub_parts = design["hierarchy"]["sub_parts"] if "hierarchy" in design else design["sub_parts"]
    if "layers" in sub_parts[0] and sub_parts[0]["layers"]:
        sub_parts[0]["layers"][0]["material_id"] = "nonexistent_material_m3_t06"
    else:
        sub_parts[0]["material_id"] = "nonexistent_material_m3_t06"

    jobs_root = tmp_path / "jobs"
    queue = SerialJobQueue(jobs_root)
    with pytest.raises(PreRunBlockedError):
        queue.enqueue(QueuedRunSpec(run_id="blocked_run", design_snapshot=design))

    assert not (jobs_root / "blocked_run").exists()
    assert queue.pending_run_ids() == []


def test_multi_run_groups_children_and_records_provenance(tmp_path: Path) -> None:
    design = _load_ap1000_fixture()
    jobs_root = tmp_path / "jobs"
    queue = SerialJobQueue(jobs_root)

    group = queue.enqueue_multi_run(
        "doppler_pair_01",
        "paired_run",
        [
            QueuedRunSpec(run_id="doppler_base", design_snapshot=design, label="T_fuel_nominal"),
            QueuedRunSpec(run_id="doppler_hot", design_snapshot=design, label="T_fuel_plus_100K"),
        ],
        metadata={"coefficient": "doppler"},
    )
    assert group.child_run_ids == ["doppler_base", "doppler_hot"]

    queue.run_all(lambda folder, spec, attempt: {"ok": True})

    manifest_path = jobs_root / "doppler_pair_01" / "multi_run_manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["parent_job_id"] == "doppler_pair_01"
    assert manifest["job_kind"] == "paired_run"
    assert manifest["child_run_ids"] == ["doppler_base", "doppler_hot"]
    for cid in ("doppler_base", "doppler_hot"):
        prov = manifest["child_provenance"][cid]
        assert prov["state"] == "completed"
        assert len(prov["provenance_sha256"]) == 64
        child_prov = json.loads((jobs_root / cid / "provenance.json").read_text(encoding="utf-8"))
        assert child_prov["parent_job_id"] == "doppler_pair_01"


def test_pause_resume_lifecycle_preserves_checkpoint(tmp_path: Path) -> None:
    design = _load_ap1000_fixture()
    jobs_root = tmp_path / "jobs"
    queue = SerialJobQueue(jobs_root)
    queue.enqueue(QueuedRunSpec(run_id="pause_run_01", design_snapshot=design))

    def pausing_executor(folder: JobFolder, spec: QueuedRunSpec, attempt: int) -> dict[str, Any]:
        if attempt == 1:
            raise WorkerPauseSignal(stage="eigenvalue", completed_steps=10, total_steps=20, state={"batch": 10})
        ckpt = read_checkpoint(folder.root)
        assert ckpt.completed_steps == 10
        assert ckpt.state["batch"] == 10
        return {"resumed_from": ckpt.completed_steps}

    paused = queue.run_next(pausing_executor)
    assert paused is not None
    assert paused.state == "paused"
    assert paused.failure_reason is None

    queue.resume("pause_run_01")
    completed = queue.run_next(pausing_executor)
    assert completed is not None
    assert completed.state == "completed"
    assert completed.result_payload == {"resumed_from": 10}


def test_cancel_discards_partial_outputs(tmp_path: Path) -> None:
    design = _load_ap1000_fixture()
    jobs_root = tmp_path / "jobs"
    queue = SerialJobQueue(jobs_root)
    queue.enqueue(QueuedRunSpec(run_id="cancel_run_01", design_snapshot=design))

    def partial_then_pause(folder: JobFolder, spec: QueuedRunSpec, attempt: int) -> dict[str, Any]:
        (folder.root / "result_summary.json").write_text('{"partial": true}', encoding="utf-8")
        raise WorkerPauseSignal(stage="eigenvalue", completed_steps=4, total_steps=20)

    rec = queue.run_next(partial_then_pause)
    assert rec is not None and rec.state == "paused"
    assert (rec.job_dir / "checkpoints" / "checkpoint.json").exists()

    cancelled = queue.cancel("cancel_run_01")
    assert cancelled.state == "cancelled"
    assert not (rec.job_dir / "result_summary.json").exists()
    assert not (rec.job_dir / "checkpoints").exists()
    # Immutable provenance and events remain intact
    assert (rec.job_dir / "provenance.json").exists()
    assert (rec.job_dir / "events.jsonl").exists()


def test_cancel_during_execution_via_signal(tmp_path: Path) -> None:
    design = _load_ap1000_fixture()
    jobs_root = tmp_path / "jobs"
    queue = SerialJobQueue(jobs_root)
    queue.enqueue(QueuedRunSpec(run_id="cancel_active_01", design_snapshot=design))

    def cancelling_executor(folder: JobFolder, spec: QueuedRunSpec, attempt: int) -> dict[str, Any]:
        (folder.root / "result_summary.json").write_text('{"partial": true}', encoding="utf-8")
        raise WorkerCancelSignal()

    rec = queue.run_next(cancelling_executor)
    assert rec is not None and rec.state == "cancelled"
    assert not (rec.job_dir / "result_summary.json").exists()


def test_worker_crash_restarts_at_most_two_times_and_records_failure(tmp_path: Path) -> None:
    design = _load_ap1000_fixture()
    jobs_root = tmp_path / "jobs"
    queue = SerialJobQueue(jobs_root)
    queue.enqueue(QueuedRunSpec(run_id="crash_recover", design_snapshot=design))
    queue.enqueue(QueuedRunSpec(run_id="crash_fail", design_snapshot=design))

    def flaky_executor(folder: JobFolder, spec: QueuedRunSpec, attempt: int) -> dict[str, Any]:
        if spec.run_id == "crash_recover" and attempt <= 2:
            raise RuntimeError(f"transient crash {attempt}")
        if spec.run_id == "crash_fail":
            raise RuntimeError(f"fatal crash {attempt}")
        return {"recovered_on_attempt": attempt}

    res_ok = queue.run_next(flaky_executor)
    assert res_ok is not None
    assert res_ok.state == "completed"
    assert res_ok.restarts_used == 2
    assert res_ok.attempts == 3

    res_fail = queue.run_next(flaky_executor)
    assert res_fail is not None
    assert res_fail.state == "failed"
    assert res_fail.restarts_used == MAX_WORKER_RESTARTS
    assert res_fail.attempts == MAX_WORKER_RESTARTS + 1
    assert res_fail.failure_reason is not None and "fatal crash 3" in res_fail.failure_reason

    events = read_events_jsonl(res_fail.job_dir / "events.jsonl")
    assert any(e["event_type"] == "error" for e in events)
    prov = json.loads((res_fail.job_dir / "provenance.json").read_text(encoding="utf-8"))
    assert prov["execution_state"] == "failed"
    assert prov["restarts_used"] == 2
