"""Serial job queue and multi-run job orchestration (M3-T06).

Runs execute strictly one at a time (runs are not parallel in v2.0; Sections 1.2, 1.5, 2.8).
Every queued run passes the M3-T05 pre-run gate before its immutable job folder is created.
Parent multi-run jobs (paired runs, sweeps, searches) group child run IDs in deterministic
order and record child provenance links without a message-queue daemon or raw-log scraping.
"""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from physics.prerun import PreRunGateRegistry
from physics.worker.checkpoint import discard_partial_outputs, write_checkpoint
from physics.worker.events import EventWriter, utc_now_iso
from physics.worker.job_folder import JobFolder, sha256_file

JobState = Literal["queued", "running", "paused", "completed", "cancelled", "failed"]
MultiRunKind = Literal["single", "paired_run", "sweep", "search"]

MAX_WORKER_RESTARTS = 2
_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class QueueTransitionError(ValueError):
    """Raised when a job queue lifecycle transition violates the three-state rules."""


class WorkerPauseSignal(Exception):
    """Raised by a worker executor when it cooperatively pauses at a checkpoint."""

    def __init__(self, stage: str, completed_steps: int, total_steps: int, state: dict[str, Any] | None = None):
        super().__init__(f"Paused at stage={stage} ({completed_steps}/{total_steps})")
        self.stage = stage
        self.completed_steps = completed_steps
        self.total_steps = total_steps
        self.state = dict(state or {})


class WorkerCancelSignal(Exception):
    """Raised by a worker executor when cancellation is acknowledged."""


@dataclass(frozen=True)
class QueuedRunSpec:
    """Immutable specification for one queued simulation run."""

    run_id: str
    design_snapshot: dict[str, Any]
    settings: dict[str, Any] = field(default_factory=dict)
    parent_job_id: str | None = None
    label: str = ""
    library_name: str | None = None


@dataclass
class QueuedJobRecord:
    """Mutable runtime state for one queued job."""

    spec: QueuedRunSpec
    state: JobState = "queued"
    enqueued_utc: str = field(default_factory=utc_now_iso)
    started_utc: str | None = None
    finished_utc: str | None = None
    job_dir: Path | None = None
    attempts: int = 0
    restarts_used: int = 0
    failure_reason: str | None = None
    crash_history: list[dict[str, Any]] = field(default_factory=list)
    result_payload: dict[str, Any] | None = None


@dataclass
class MultiRunGroup:
    """Parent multi-run job grouping child run IDs and recording child provenance."""

    parent_job_id: str
    job_kind: MultiRunKind
    child_run_ids: list[str]
    created_utc: str = field(default_factory=utc_now_iso)
    child_provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0.0",
            "parent_job_id": self.parent_job_id,
            "job_kind": self.job_kind,
            "created_utc": self.created_utc,
            "child_run_ids": list(self.child_run_ids),
            "child_provenance": dict(self.child_provenance),
            "metadata": dict(self.metadata),
        }


JobExecutor = Callable[[JobFolder, QueuedRunSpec, int], dict[str, Any] | None]


class SerialJobQueue:
    """Deterministic FIFO serial job queue with M3-T05 pre-run gating and crash supervision."""

    def __init__(
        self,
        jobs_root: Path,
        *,
        prerun_registry: PreRunGateRegistry | None = None,
        max_restarts: int = MAX_WORKER_RESTARTS,
    ) -> None:
        if max_restarts < 0 or max_restarts > MAX_WORKER_RESTARTS:
            raise ValueError(f"max_restarts must be in [0, {MAX_WORKER_RESTARTS}], got {max_restarts}")
        self.jobs_root = Path(jobs_root)
        if prerun_registry is None:
            from physics.prerun import build_default_prerun_registry
            prerun_registry = build_default_prerun_registry()
        self.prerun_registry = prerun_registry
        self.max_restarts = max_restarts
        self._queue: deque[str] = deque()
        self._jobs: dict[str, QueuedJobRecord] = {}
        self._groups: dict[str, MultiRunGroup] = {}
        self._active_run_id: str | None = None
        self._execution_order: list[str] = []

    @property
    def active_run_id(self) -> str | None:
        return self._active_run_id

    @property
    def execution_order(self) -> list[str]:
        return list(self._execution_order)

    def get_job(self, run_id: str) -> QueuedJobRecord:
        if run_id not in self._jobs:
            raise KeyError(f"Unknown run_id: {run_id!r}")
        return self._jobs[run_id]

    def get_group(self, parent_job_id: str) -> MultiRunGroup:
        if parent_job_id not in self._groups:
            raise KeyError(f"Unknown parent_job_id: {parent_job_id!r}")
        return self._groups[parent_job_id]

    def pending_run_ids(self) -> list[str]:
        return list(self._queue)

    def _validate_run_id(self, run_id: str) -> None:
        if not run_id or not _RUN_ID_PATTERN.match(run_id):
            raise ValueError(f"Invalid run_id {run_id!r}: must match ^[A-Za-z0-9_-]+$")
        if run_id in self._jobs or run_id in self._groups:
            raise ValueError(f"Duplicate job identifier: {run_id!r}")

    def enqueue(
        self,
        spec: QueuedRunSpec,
        *,
        skip_prerun_gate: bool = False,
    ) -> QueuedJobRecord:
        """Validate via M3-T05 pre-run gate and enqueue a single run without creating its folder yet."""
        self._validate_run_id(spec.run_id)
        if not skip_prerun_gate:
            from physics.prerun import PreRunBlockedError, run_prerun_gate
            report = run_prerun_gate(
                spec.design_snapshot,
                library_name=spec.library_name,
                registry=self.prerun_registry,
            )
            if report.run_blocked:
                raise PreRunBlockedError(report)
        record = QueuedJobRecord(spec=spec, state="queued")
        self._jobs[spec.run_id] = record
        self._queue.append(spec.run_id)
        return record

    def enqueue_multi_run(
        self,
        parent_job_id: str,
        job_kind: MultiRunKind,
        child_specs: list[QueuedRunSpec],
        *,
        metadata: dict[str, Any] | None = None,
        skip_prerun_gate: bool = False,
    ) -> MultiRunGroup:
        """Validate all child specs via M3-T05, then enqueue them atomically in deterministic order."""
        if job_kind not in ("single", "paired_run", "sweep", "search"):
            raise ValueError(f"Unsupported multi-run job_kind: {job_kind!r}")
        if not child_specs:
            raise ValueError("Multi-run job must include at least one child spec")
        self._validate_run_id(parent_job_id)

        seen_child_ids: set[str] = set()
        for spec in child_specs:
            self._validate_run_id(spec.run_id)
            if spec.run_id in seen_child_ids or spec.run_id == parent_job_id:
                raise ValueError(f"Duplicate child run_id in multi-run job: {spec.run_id!r}")
            seen_child_ids.add(spec.run_id)

        # Gate all children before admitting any or creating any folders.
        if not skip_prerun_gate:
            from physics.prerun import PreRunBlockedError, run_prerun_gate
            for spec in child_specs:
                report = run_prerun_gate(
                    spec.design_snapshot,
                    library_name=spec.library_name,
                    registry=self.prerun_registry,
                )
                if report.run_blocked:
                    raise PreRunBlockedError(report)

        normalized_specs: list[QueuedRunSpec] = []
        for spec in child_specs:
            linked = QueuedRunSpec(
                run_id=spec.run_id,
                design_snapshot=spec.design_snapshot,
                settings=dict(spec.settings),
                parent_job_id=parent_job_id,
                label=spec.label,
                library_name=spec.library_name,
            )
            normalized_specs.append(linked)

        group = MultiRunGroup(
            parent_job_id=parent_job_id,
            job_kind=job_kind,
            child_run_ids=[s.run_id for s in normalized_specs],
            metadata=dict(metadata or {}),
        )
        self._groups[parent_job_id] = group
        for linked in normalized_specs:
            self.enqueue(linked, skip_prerun_gate=True)

        self._write_group_manifest(group)
        return group

    def _write_group_manifest(self, group: MultiRunGroup) -> Path:
        parent_dir = self.jobs_root / group.parent_job_id
        parent_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = parent_dir / "multi_run_manifest.json"
        manifest_path.write_text(
            json.dumps(group.to_dict(), indent=2) + "\n",
            encoding="utf-8",
        )
        return manifest_path

    def _record_child_provenance(self, record: QueuedJobRecord) -> None:
        parent_id = record.spec.parent_job_id
        if parent_id is None or parent_id not in self._groups:
            return
        group = self._groups[parent_id]
        entry: dict[str, Any] = {
            "run_id": record.spec.run_id,
            "label": record.spec.label,
            "state": record.state,
            "attempts": record.attempts,
            "restarts_used": record.restarts_used,
            "updated_utc": utc_now_iso(),
        }
        if record.job_dir is not None:
            prov_path = record.job_dir / "provenance.json"
            if prov_path.exists():
                entry["provenance_path"] = str(prov_path)
                entry["provenance_sha256"] = sha256_file(prov_path)
                prov_data = json.loads(prov_path.read_text(encoding="utf-8"))
                if "input_design_sha256" in prov_data:
                    entry["input_design_sha256"] = prov_data["input_design_sha256"]
        if record.failure_reason is not None:
            entry["failure_reason"] = record.failure_reason
        group.child_provenance[record.spec.run_id] = entry
        self._write_group_manifest(group)

    def pause(self, run_id: str) -> QueuedJobRecord:
        """Request pause for a running job (three-state lifecycle: paused is never failed)."""
        record = self.get_job(run_id)
        if record.state != "running":
            raise QueueTransitionError(f"Cannot pause job {run_id!r} in state {record.state!r}")
        if record.job_dir is not None:
            (record.job_dir / ".pause_request").write_text(utc_now_iso() + "\n", encoding="utf-8")
        record.state = "paused"
        if self._active_run_id == run_id:
            self._active_run_id = None
        self._record_child_provenance(record)
        return record

    def resume(self, run_id: str) -> QueuedJobRecord:
        """Resume a paused job by placing it at the front of the serial queue."""
        record = self.get_job(run_id)
        if record.state != "paused":
            raise QueueTransitionError(f"Cannot resume job {run_id!r} in state {record.state!r}")
        if record.job_dir is not None:
            pause_flag = record.job_dir / ".pause_request"
            if pause_flag.exists():
                pause_flag.unlink()
        record.state = "queued"
        if run_id not in self._queue:
            self._queue.appendleft(run_id)
        self._record_child_provenance(record)
        return record

    def cancel(self, run_id: str) -> QueuedJobRecord:
        """Cancel a queued, running, or paused job and discard partial outputs."""
        record = self.get_job(run_id)
        if record.state in ("completed", "cancelled", "failed"):
            raise QueueTransitionError(f"Cannot cancel job {run_id!r} in terminal state {record.state!r}")

        if run_id in self._queue:
            self._queue.remove(run_id)
        if self._active_run_id == run_id:
            self._active_run_id = None

        if record.job_dir is not None and record.job_dir.exists():
            discard_partial_outputs(record.job_dir)
            writer = EventWriter(record.job_dir / "events.jsonl", run_id, echo_stdout=False)
            writer.emit(
                "warning",
                stage="cancelled",
                progress_pct=0.0,
                payload={"reason": "cancelled_by_user", "partial_outputs_discarded": True},
            )
            self._update_provenance_state(record.job_dir, "cancelled")

        record.state = "cancelled"
        record.finished_utc = utc_now_iso()
        record.result_payload = None
        self._record_child_provenance(record)
        return record

    def _update_provenance_state(
        self,
        job_dir: Path,
        execution_state: str,
        *,
        parent_job_id: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        prov_path = job_dir / "provenance.json"
        if not prov_path.exists():
            return
        prov = json.loads(prov_path.read_text(encoding="utf-8"))
        prov["execution_state"] = execution_state
        prov["updated_utc"] = utc_now_iso()
        if parent_job_id is not None:
            prov["parent_job_id"] = parent_job_id
        if extra:
            prov.update(extra)
        prov_path.write_text(json.dumps(prov, indent=2) + "\n", encoding="utf-8")

    def run_next(self, executor: JobExecutor) -> QueuedJobRecord | None:
        """Execute strictly the next queued job to completion, pause, cancel, or failure."""
        if self._active_run_id is not None:
            raise QueueTransitionError(
                f"Serial queue already has active run {self._active_run_id!r}; parallel execution is forbidden"
            )
        if not self._queue:
            return None

        run_id = self._queue.popleft()
        record = self._jobs[run_id]
        if record.state == "cancelled":
            return record

        self._active_run_id = run_id
        record.state = "running"
        if record.started_utc is None:
            record.started_utc = utc_now_iso()

        if record.job_dir is None:
            folder = JobFolder.initialize(self.jobs_root, run_id, record.spec.design_snapshot)
            record.job_dir = folder.root
            self._update_provenance_state(
                folder.root,
                "running",
                parent_job_id=record.spec.parent_job_id,
            )
        else:
            folder = JobFolder(run_id=run_id, root=record.job_dir)
            self._update_provenance_state(
                folder.root,
                "running",
                parent_job_id=record.spec.parent_job_id,
            )

        writer = EventWriter(folder.events_path, run_id, echo_stdout=False)
        self._execution_order.append(run_id)

        try:
            while True:
                record.attempts += 1
                try:
                    payload = executor(folder, record.spec, record.attempts)
                except WorkerPauseSignal as pause_sig:
                    write_checkpoint(
                        folder.root,
                        run_id=run_id,
                        stage=pause_sig.stage,
                        completed_steps=pause_sig.completed_steps,
                        total_steps=pause_sig.total_steps,
                        state=pause_sig.state,
                    )
                    writer.emit(
                        "checkpoint",
                        stage=pause_sig.stage,
                        progress_pct=round((pause_sig.completed_steps / pause_sig.total_steps) * 100.0, 2),
                        payload={
                            "completed_steps": pause_sig.completed_steps,
                            "total_steps": pause_sig.total_steps,
                            "paused": True,
                        },
                    )
                    record.state = "paused"
                    self._update_provenance_state(folder.root, "paused")
                    self._record_child_provenance(record)
                    return record
                except WorkerCancelSignal:
                    discard_partial_outputs(folder.root)
                    record.state = "cancelled"
                    record.finished_utc = utc_now_iso()
                    self._update_provenance_state(folder.root, "cancelled")
                    self._record_child_provenance(record)
                    return record
                except Exception as exc:  # noqa: BLE001 - worker crash supervision boundary
                    reason = f"{type(exc).__name__}: {exc}"
                    record.crash_history.append(
                        {
                            "attempt": record.attempts,
                            "ts_utc": utc_now_iso(),
                            "reason": reason,
                        }
                    )
                    with folder.worker_log_path.open("a", encoding="utf-8") as logf:
                        logf.write(f"[{utc_now_iso()}] attempt={record.attempts} crash: {reason}\n")

                    if record.restarts_used < self.max_restarts:
                        record.restarts_used += 1
                        writer.emit(
                            "warning",
                            stage="worker_restart",
                            progress_pct=0.0,
                            payload={
                                "attempt": record.attempts,
                                "restart_number": record.restarts_used,
                                "max_restarts": self.max_restarts,
                                "reason": reason,
                            },
                        )
                        continue

                    record.state = "failed"
                    record.failure_reason = reason
                    record.finished_utc = utc_now_iso()
                    writer.emit(
                        "error",
                        stage="worker_failed",
                        progress_pct=0.0,
                        payload={
                            "primary_failure_reason": reason,
                            "restarts_used": record.restarts_used,
                            "max_restarts": self.max_restarts,
                            "attempts": record.attempts,
                        },
                    )
                    self._update_provenance_state(
                        folder.root,
                        "failed",
                        extra={
                            "failure_reason": reason,
                            "restarts_used": record.restarts_used,
                        },
                    )
                    self._record_child_provenance(record)
                    return record

                # Executor returned normally
                record.state = "completed"
                record.finished_utc = utc_now_iso()
                record.result_payload = payload
                self._update_provenance_state(
                    folder.root,
                    "completed",
                    extra={"restarts_used": record.restarts_used},
                )
                self._record_child_provenance(record)
                return record
        finally:
            if self._active_run_id == run_id:
                self._active_run_id = None

    def run_all(self, executor: JobExecutor) -> list[QueuedJobRecord]:
        """Drain the serial queue one run at a time until empty."""
        finished: list[QueuedJobRecord] = []
        while self._queue:
            rec = self.run_next(executor)
            if rec is not None:
                finished.append(rec)
        return finished
