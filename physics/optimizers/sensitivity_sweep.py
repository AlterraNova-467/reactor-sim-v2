"""General sensitivity sweeps over any numeric design parameter (M3-T18).

Accepts a structured dot-path or a named shortcut, explicit values or (min, max, n_points).
Default soft cap 25 points: above it a structured SWEEP_SOFT_CAP_EXCEEDED warning is emitted
and the sweep continues only when allow_above_soft_cap is True. Every point is a live OpenMC
run through SerialJobQueue; accuracy_tier and child_accuracy_tiers are rolled up per M3-T14.
Cancellation marks the pass failed and writes no sweep result.
"""

from __future__ import annotations

import itertools
import json
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from physics.materials.catalog import MATERIALS_DIR
from physics.neutronics.coefficients import ChildRunExecutor
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.runner import EigenvalueRunConfig
from physics.optimizers.evaluation import (
    SCHEMAS_DIR,
    EvaluationCanceled,
    LiveEvaluationEngine,
    canceled_payload,
    f64,
    rollup_fields,
    validate_payload_schema,
    write_canceled_record,
)
from physics.optimizers.moderation_optimizer import resolve_sweep_values
from physics.optimizers.parameters import (
    ParameterRef,
    apply_parameter,
    coerce_parameter_ref,
    read_parameter,
)
from physics.worker.events import utc_now_iso
from physics.worker.queue import SerialJobQueue

SENSITIVITY_SCHEMA_PATH = SCHEMAS_DIR / "sensitivity_sweep_result.schema.json"
SWEEP_SOFT_CAP = 25
SWEEP_SOFT_CAP_EXCEEDED = "SWEEP_SOFT_CAP_EXCEEDED"


@dataclass(frozen=True)
class SensitivitySweepConfig:
    parameter: ParameterRef | str | dict[str, Any]
    values: tuple[float, ...] | None = None
    min_value: float | None = None
    max_value: float | None = None
    n_points: int | None = None
    allow_above_soft_cap: bool = False
    soft_cap: int = SWEEP_SOFT_CAP


@dataclass
class SensitivitySweepResult:
    parent_job_id: str
    status: str
    payload: dict[str, Any]
    result_path: Path | None
    child_run_ids: tuple[str, ...]
    warnings: tuple[dict[str, Any], ...] = ()


def validate_sensitivity_sweep_result_schema(payload: dict[str, Any]) -> None:
    validate_payload_schema(payload, SENSITIVITY_SCHEMA_PATH, "sensitivity_sweep_result.json")


def soft_cap_warning(point_count: int, soft_cap: int = SWEEP_SOFT_CAP) -> dict[str, Any] | None:
    if point_count <= soft_cap:
        return None
    return {
        "code": SWEEP_SOFT_CAP_EXCEEDED,
        "message": (
            f"Sensitivity sweep requests {point_count} points, above the default soft cap of "
            f"{soft_cap} points."
        ),
        "point_count": int(point_count),
        "soft_cap": int(soft_cap),
    }


def run_sensitivity_sweep(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    parent_job_id: str,
    base_run_config: EigenvalueRunConfig,
    config: SensitivitySweepConfig,
    *,
    queue: SerialJobQueue | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    child_executor: ChildRunExecutor | None = None,
    skip_prerun_gate: bool = False,
    cancel_event: threading.Event | None = None,
    is_canceled: Callable[[], bool] | None = None,
) -> SensitivitySweepResult:
    ref = coerce_parameter_ref(config.parameter)
    values: Sequence[float] = resolve_sweep_values(
        config.values, config.min_value, config.max_value, config.n_points
    )
    soft_cap = int(config.soft_cap)
    warning = soft_cap_warning(len(values), soft_cap)
    warnings = [warning] if warning is not None else []
    baseline = read_parameter(design_snapshot, ref)

    if warning is not None and not config.allow_above_soft_cap:
        payload = {
            "schema_version": "1.0.0",
            "parent_job_id": parent_job_id,
            "created_utc": utc_now_iso(),
            "suite": "sensitivity_sweep",
            "status": "rejected",
            "canceled": False,
            "reason": SWEEP_SOFT_CAP_EXCEEDED,
            "parameter": ref.to_dict(),
            "point_count": len(values),
            "soft_cap": soft_cap,
            "allow_above_soft_cap": False,
            "warnings": warnings,
            "points": [],
        }
        return SensitivitySweepResult(
            parent_job_id, "rejected", payload, None, (), tuple(warnings)
        )

    engine = LiveEvaluationEngine(
        design_snapshot,
        jobs_root,
        parent_job_id,
        base_run_config,
        suite="sensitivity_sweep",
        run_tag="sweep_point",
        queue=queue,
        manifest_path=manifest_path,
        materials_dir=materials_dir,
        child_executor=child_executor,
        skip_prerun_gate=skip_prerun_gate,
        cancel_event=cancel_event,
        is_canceled=is_canceled,
        group_metadata={"parameter": ref.key},
    )
    points: list[dict[str, Any]] = []
    try:
        for v in values:
            applied = apply_parameter(design_snapshot, ref, v)
            ev = engine.evaluate(applied, f"{ref.key}={v:.8g}")
            pt = ev.base_dict()
            pt["value"] = f64(v)
            points.append(pt)
    except EvaluationCanceled:
        payload = canceled_payload(
            engine,
            suite="sensitivity_sweep",
            extra={"parameter": ref.to_dict(), "warnings": warnings},
        )
        path = write_canceled_record(engine, payload, "sensitivity_sweep_pass_record.json")
        return SensitivitySweepResult(
            parent_job_id, "failed", payload, path, tuple(engine.child_run_ids), tuple(warnings)
        )

    roll = engine.rollup()
    assert roll is not None
    ks = np.array([p["k_eff"] for p in points], dtype=np.float64)
    xs = np.array([p["value"] for p in points], dtype=np.float64)
    imax = int(np.argmax(ks))
    imin = int(np.argmin(ks))
    derivatives = []
    for a, b in itertools.pairwise(points):
        dx = b["value"] - a["value"]
        derivatives.append(
            {
                "from_value": a["value"],
                "to_value": b["value"],
                "dk_dx": f64((b["k_eff"] - a["k_eff"]) / dx),
            }
        )
    payload = {
        "schema_version": "1.0.0",
        "parent_job_id": parent_job_id,
        "created_utc": utc_now_iso(),
        "suite": "sensitivity_sweep",
        "preset": base_run_config.preset,
        "status": "completed",
        "canceled": False,
        "parameter": ref.to_dict(),
        "baseline_value": baseline,
        "point_count": len(points),
        "soft_cap": soft_cap,
        "allow_above_soft_cap": bool(config.allow_above_soft_cap),
        "warnings": warnings,
        "points": points,
        "interval_derivatives": derivatives,
        "max_k_eff_point": {"value": f64(xs[imax]), "k_eff": f64(ks[imax])},
        "min_k_eff_point": {"value": f64(xs[imin]), "k_eff": f64(ks[imin])},
        "k_eff_range": f64(ks[imax] - ks[imin]),
        "targets_source": "live_openmc_runs_on_actual_core",
        "precomputed_tables_used": False,
        **rollup_fields(roll),
        "child_run_ids": list(engine.child_run_ids),
        "execution_order": engine.execution_order(),
        "design_mutated": not engine.caller_design_unchanged(),
    }
    validate_sensitivity_sweep_result_schema(payload)
    parent = engine.parent_dir()
    parent.mkdir(parents=True, exist_ok=True)
    path = parent / "sensitivity_sweep_result.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return SensitivitySweepResult(
        parent_job_id, "completed", payload, path, tuple(engine.child_run_ids), tuple(warnings)
    )
