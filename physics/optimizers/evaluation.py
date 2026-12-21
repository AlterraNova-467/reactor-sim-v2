"""Shared live-evaluation engine for M3-T18 optimizers and sensitivity sweeps.

Every evaluation is a live OpenMC eigenvalue run executed through SerialJobQueue (M3-T06)
as a child of one parent multi-run job (job_kind "sweep"). No precomputed tables, no
surrogate models, no lookup optima. Derived designs are deep copies; the caller's design
snapshot is never mutated. Cancellation is checked before every evaluation and forwarded
to the runner; a canceled pass reports status "failed", canceled True, and never writes
optimized values.
"""

from __future__ import annotations

import copy
import json
import math
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np

from physics.geometry.control import ControlSystem
from physics.materials.catalog import MATERIALS_DIR
from physics.neutronics.accuracy_tier import MultiRunAccuracyTier, aggregate_multi_run_accuracy_tier
from physics.neutronics.coefficients import (
    ChildRunExecutor,
    _default_child_run_executor,
    _extract_k_and_sigma,
)
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.runner import EigenvalueRunConfig
from physics.worker.events import utc_now_iso
from physics.worker.job_folder import JobFolder
from physics.worker.queue import QueuedRunSpec, SerialJobQueue, WorkerCancelSignal

SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "docs" / "schemas"

# Monte Carlo significance multiplier shared with the M3-T17 criticality tolerance (2 * sigma).
SIGMA_SIGNIFICANCE_MULTIPLIER = 2.0

RUN_OVERRIDE_FIELDS: tuple[str, ...] = (
    "soluble_boron_ppm",
    "soluble_boron_material_ids",
    "control_systems",
    "temperature_overrides_K",
    "void_radial_layer_ids",
)


class OptimizerInputError(ValueError):
    """Structured rejection of invalid optimizer or sweep inputs."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


class EvaluationCanceled(Exception):
    """Raised inside the engine when cancellation is requested."""


def f64(value: Any) -> float:
    return float(np.float64(value))


def is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float, np.floating, np.integer)):
        return False
    return math.isfinite(float(value))


def require_finite(name: str, value: Any) -> float:
    if not is_finite_number(value):
        raise OptimizerInputError(
            "invalid_numeric_value", f"{name} must be a finite number, got {value!r}.", {name: value}
        )
    return f64(value)


def validate_payload_schema(payload: dict[str, Any], schema_path: Path, label: str) -> None:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        msgs = "; ".join(f"{'/'.join(str(p) for p in e.path)}: {e.message}" for e in errors[:5])
        raise ValueError(f"{label} failed schema validation: {msgs}")


def linspace_points(min_value: float, max_value: float, n_points: int) -> list[float]:
    lo = require_finite("min_value", min_value)
    hi = require_finite("max_value", max_value)
    if isinstance(n_points, bool) or not isinstance(n_points, (int, np.integer)) or n_points < 2:
        raise OptimizerInputError(
            "invalid_point_count", f"n_points must be an integer >= 2, got {n_points!r}.",
            {"n_points": n_points},
        )
    if not hi > lo:
        raise OptimizerInputError(
            "invalid_range", f"max_value ({hi}) must be greater than min_value ({lo}).",
            {"min_value": lo, "max_value": hi},
        )
    pts = np.linspace(np.float64(lo), np.float64(hi), int(n_points), dtype=np.float64)
    return [float(p) for p in pts]


def subparts_list(design: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(design.get("hierarchy"), dict):
        return list(design["hierarchy"].get("sub_parts", []))
    return list(design.get("sub_parts", []))


@dataclass
class RunOverrides:
    """Per-evaluation run-configuration overrides and design edits."""

    design: dict[str, Any]
    config_overrides: dict[str, Any] = field(default_factory=dict)


@dataclass
class PointEvaluation:
    evaluation_index: int
    run_id: str
    label: str
    k_eff: float
    sigma_k: float
    accuracy_tier: str
    verified: bool
    design: dict[str, Any]
    config: EigenvalueRunConfig

    def base_dict(self) -> dict[str, Any]:
        return {
            "evaluation_index": self.evaluation_index,
            "run_id": self.run_id,
            "label": self.label,
            "k_eff": self.k_eff,
            "sigma_k": self.sigma_k,
            "accuracy_tier": self.accuracy_tier,
            "verified": self.verified,
        }


class LiveEvaluationEngine:
    """Serial, cancel-safe driver of live OpenMC child runs through SerialJobQueue."""

    def __init__(
        self,
        design_snapshot: dict[str, Any],
        jobs_root: Path,
        parent_job_id: str,
        base_run_config: EigenvalueRunConfig,
        *,
        suite: str,
        run_tag: str,
        queue: SerialJobQueue | None = None,
        manifest_path: Path = DEFAULT_MANIFEST_PATH,
        materials_dir: Path = MATERIALS_DIR,
        child_executor: ChildRunExecutor | None = None,
        skip_prerun_gate: bool = False,
        cancel_event: threading.Event | None = None,
        is_canceled: Callable[[], bool] | None = None,
        group_metadata: dict[str, Any] | None = None,
    ) -> None:
        self.design_snapshot = design_snapshot
        self.design_before = copy.deepcopy(design_snapshot)
        self.jobs_root = Path(jobs_root)
        self.parent_job_id = parent_job_id
        self.base_run_config = base_run_config
        self.suite = suite
        self.run_tag = run_tag
        self.queue = queue if queue is not None else SerialJobQueue(self.jobs_root)
        self.manifest_path = manifest_path
        self.materials_dir = materials_dir
        self.child_executor = child_executor
        self.skip_prerun_gate = skip_prerun_gate
        self.cancel_event = cancel_event
        self.is_canceled = is_canceled
        self.group_metadata = dict(group_metadata or {})
        self.evaluations: list[PointEvaluation] = []
        self.summaries: list[dict[str, Any]] = []
        self.child_run_ids: list[str] = []
        self.group_created = False
        self.executed_run_ids: list[str] = []

    def canceled(self) -> bool:
        if self.cancel_event is not None and self.cancel_event.is_set():
            return True
        return bool(self.is_canceled is not None and self.is_canceled())

    def caller_design_unchanged(self) -> bool:
        return self.design_snapshot == self.design_before

    def evaluate(self, applied: RunOverrides, label: str) -> PointEvaluation:
        if self.canceled():
            raise EvaluationCanceled()
        idx = len(self.child_run_ids) + 1
        run_id = f"{self.parent_job_id}__{self.run_tag}_{idx:03d}"
        overrides = {
            k: v for k, v in applied.config_overrides.items() if k in RUN_OVERRIDE_FIELDS
        }
        unknown = set(applied.config_overrides) - set(RUN_OVERRIDE_FIELDS)
        if unknown:
            raise OptimizerInputError(
                "unknown_run_override", f"Unsupported run overrides: {sorted(unknown)}.", {}
            )
        cfg = replace(self.base_run_config, **overrides)
        full_label = f"{self.suite} eval {idx}: {label}"
        spec = QueuedRunSpec(
            run_id=run_id,
            design_snapshot=applied.design,
            settings={"label": full_label, "preset": cfg.preset, "suite": self.suite},
            parent_job_id=self.parent_job_id,
            label=full_label,
            library_name=cfg.library_name,
        )
        if not self.group_created:
            self.queue.enqueue_multi_run(
                self.parent_job_id,
                "sweep",
                [spec],
                metadata={"suite": self.suite, "preset": cfg.preset, **self.group_metadata},
                skip_prerun_gate=self.skip_prerun_gate,
            )
            self.group_created = True
        else:
            self.queue.enqueue(spec, skip_prerun_gate=self.skip_prerun_gate)
            group = self.queue.get_group(self.parent_job_id)
            group.child_run_ids.append(run_id)
            self.queue._write_group_manifest(group)
        self.child_run_ids.append(run_id)

        holder: dict[str, Any] = {}

        def _exec(folder: JobFolder, qspec: QueuedRunSpec, _attempt: int) -> dict[str, Any]:
            if self.canceled():
                raise WorkerCancelSignal()
            if self.child_executor is not None:
                res, summary = self.child_executor(
                    qspec.design_snapshot, self.jobs_root, qspec.run_id, cfg, folder
                )
            else:
                res, summary = _default_child_run_executor(
                    qspec.design_snapshot,
                    self.jobs_root,
                    qspec.run_id,
                    cfg,
                    folder,
                    manifest_path=self.manifest_path,
                    materials_dir=self.materials_dir,
                )
            holder["summary"] = summary
            holder["status"] = res.status
            holder["job_dir"] = str(res.job_dir)
            return summary

        record = self.queue.run_next(_exec)
        if record is None or record.state == "cancelled" or self.canceled():
            raise EvaluationCanceled()
        if record.state != "completed":
            raise RuntimeError(
                f"{self.suite} child run {run_id!r} failed: {record.failure_reason}"
            )
        summary = holder["summary"]
        k, s = _extract_k_and_sigma(summary)
        verified_raw = summary.get("verified")
        verified = (
            bool(verified_raw["value"]) if isinstance(verified_raw, dict) else bool(verified_raw)
        )
        ev = PointEvaluation(
            evaluation_index=idx,
            run_id=run_id,
            label=label,
            k_eff=f64(k),
            sigma_k=f64(s),
            accuracy_tier=str(summary["accuracy_tier"]),
            verified=verified,
            design=applied.design,
            config=cfg,
        )
        self.evaluations.append(ev)
        self.summaries.append(summary)
        self.executed_run_ids.append(run_id)
        if self.canceled():
            raise EvaluationCanceled()
        return ev

    def rollup(self) -> MultiRunAccuracyTier | None:
        if not self.summaries:
            return None
        return aggregate_multi_run_accuracy_tier(self.summaries)

    def cancel_pending(self) -> None:
        for rid in self.queue.pending_run_ids():
            self.queue.cancel(rid)

    def execution_order(self) -> list[str]:
        ids = set(self.child_run_ids)
        return [r for r in self.queue.execution_order if r in ids]

    def parent_dir(self) -> Path:
        return self.jobs_root / self.parent_job_id


def canceled_payload(
    engine: LiveEvaluationEngine,
    *,
    suite: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    engine.cancel_pending()
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "parent_job_id": engine.parent_job_id,
        "created_utc": utc_now_iso(),
        "suite": suite,
        "status": "failed",
        "canceled": True,
        "reason": "canceled_by_user",
        "completed_evaluations": len(engine.evaluations),
        "completed_points": [e.base_dict() for e in engine.evaluations],
        "stale_value_written": False,
        "design_mutated": not engine.caller_design_unchanged(),
    }
    roll = engine.rollup()
    if roll is not None:
        payload["accuracy_tier"] = roll.accuracy_tier
        payload["child_accuracy_tiers"] = [c.to_dict() for c in roll.child_accuracy_tiers]
    if extra:
        payload.update(extra)
    return payload


def write_canceled_record(
    engine: LiveEvaluationEngine, payload: dict[str, Any], filename: str
) -> Path | None:
    if not engine.group_created:
        return None
    parent = engine.parent_dir()
    parent.mkdir(parents=True, exist_ok=True)
    path = parent / filename
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def rollup_fields(roll: MultiRunAccuracyTier) -> dict[str, Any]:
    return {
        "accuracy_tier": roll.accuracy_tier,
        "all_verified": roll.all_verified,
        "accuracy_tier_reason": roll.reason,
        "child_accuracy_tiers": [c.to_dict() for c in roll.child_accuracy_tiers],
    }


def combined_sigma(a: float, b: float) -> float:
    return float(np.sqrt(np.float64(a) ** 2 + np.float64(b) ** 2))


def control_systems_tuple(systems: Sequence[ControlSystem] | None) -> tuple[ControlSystem, ...]:
    return tuple(systems or ())
