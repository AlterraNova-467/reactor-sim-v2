"""Moderator-to-fuel ratio optimizer (M3-T18).

Varies the fuel pellet radius at fixed pitch (mode "vary_fuel_radius", default; gap and clad
thicknesses preserved) or the lattice pitch at fixed fuel radius (mode "vary_pitch"). Every
moderation point is a live OpenMC run on the actual core through SerialJobQueue. The
geometric V_mod / V_fuel ratio is computed at each point, and the moderation-effectiveness
ranges (under-moderated, peak / effective optimum range, over-moderated) are derived only
from the live k-effective curve. Cancellation marks the pass failed and writes no optimum.
"""

from __future__ import annotations

import copy
import json
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np

from physics.materials.catalog import MATERIALS_DIR
from physics.neutronics.coefficients import ChildRunExecutor
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.runner import EigenvalueRunConfig
from physics.optimizers.evaluation import (
    SCHEMAS_DIR,
    SIGMA_SIGNIFICANCE_MULTIPLIER,
    EvaluationCanceled,
    LiveEvaluationEngine,
    OptimizerInputError,
    RunOverrides,
    canceled_payload,
    combined_sigma,
    f64,
    linspace_points,
    rollup_fields,
    validate_payload_schema,
    write_canceled_record,
)
from physics.optimizers.parameters import (
    current_fuel_radius,
    max_pin_outer_radius_cm,
    moderator_to_fuel_ratio,
    pitch_key,
    set_fuel_radius,
    set_pitch,
)
from physics.worker.events import utc_now_iso
from physics.worker.queue import SerialJobQueue

MODERATION_SCHEMA_PATH = SCHEMAS_DIR / "moderation_optimizer_result.schema.json"
ModerationMode = Literal["vary_fuel_radius", "vary_pitch"]
MODERATION_MODES: tuple[str, ...] = ("vary_fuel_radius", "vary_pitch")

MODERATION_METHOD_TEXT = (
    "Each moderation point is a live OpenMC eigenvalue run of the actual core through the serial "
    "job queue. The peak is the evaluated point with the largest k-eff. The peak / effective "
    "optimum range contains every evaluated point whose k-eff is statistically indistinguishable "
    "from the peak, i.e. k_peak - k <= 2 * sqrt(sigma_peak^2 + sigma^2). Points with smaller "
    "V_mod/V_fuel than the optimum range are under-moderated; points with larger V_mod/V_fuel are "
    "over-moderated. Ranges are read only from the live curve."
)


@dataclass(frozen=True)
class ModerationOptimizerConfig:
    mode: ModerationMode = "vary_fuel_radius"
    values: tuple[float, ...] | None = None
    min_value: float | None = None
    max_value: float | None = None
    n_points: int | None = None
    fuel_component_ids: tuple[str, ...] = ()


@dataclass
class ModerationOptimizerResult:
    parent_job_id: str
    status: str
    payload: dict[str, Any]
    result_path: Path | None
    child_run_ids: tuple[str, ...]
    optimized_design: dict[str, Any] | None = None
    optimized_value: float | None = None


def validate_moderation_optimizer_result_schema(payload: dict[str, Any]) -> None:
    validate_payload_schema(payload, MODERATION_SCHEMA_PATH, "moderation_optimizer_result.json")


def resolve_sweep_values(
    values: Sequence[float] | None,
    min_value: float | None,
    max_value: float | None,
    n_points: int | None,
) -> list[float]:
    if values is not None:
        if min_value is not None or max_value is not None or n_points is not None:
            raise OptimizerInputError(
                "ambiguous_point_specification",
                "Provide either explicit values or (min_value, max_value, n_points), not both.",
                {},
            )
        vals = [f64(v) for v in values]
        if len(vals) < 2 or any(not np.isfinite(v) for v in vals):
            raise OptimizerInputError(
                "invalid_values", "At least two finite values are required.", {"count": len(vals)}
            )
        if len(set(vals)) != len(vals):
            raise OptimizerInputError("duplicate_values", "Sweep values must be unique.", {})
        return sorted(vals)
    if min_value is None or max_value is None or n_points is None:
        raise OptimizerInputError(
            "missing_point_specification",
            "Provide explicit values or all of min_value, max_value, n_points.",
            {},
        )
    return linspace_points(min_value, max_value, n_points)


def moderation_ranges(points: list[dict[str, Any]]) -> dict[str, Any]:
    """Derive under-moderated, peak, and over-moderated ranges from live points."""
    ordered = sorted(points, key=lambda p: p["v_mod_to_v_fuel"])
    peak = max(ordered, key=lambda p: p["k_eff"])
    in_peak = [
        p
        for p in ordered
        if (peak["k_eff"] - p["k_eff"])
        <= SIGMA_SIGNIFICANCE_MULTIPLIER * combined_sigma(peak["sigma_k"], p["sigma_k"])
    ]
    r_lo = min(p["v_mod_to_v_fuel"] for p in in_peak)
    r_hi = max(p["v_mod_to_v_fuel"] for p in in_peak)
    under = [p for p in ordered if p["v_mod_to_v_fuel"] < r_lo]
    over = [p for p in ordered if p["v_mod_to_v_fuel"] > r_hi]

    def span(group: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not group:
            return None
        return {
            "v_mod_to_v_fuel_min": f64(min(p["v_mod_to_v_fuel"] for p in group)),
            "v_mod_to_v_fuel_max": f64(max(p["v_mod_to_v_fuel"] for p in group)),
            "value_min": f64(min(p["value"] for p in group)),
            "value_max": f64(max(p["value"] for p in group)),
            "point_count": len(group),
            "evaluation_indices": [p["evaluation_index"] for p in group],
        }

    return {
        "peak": {
            "evaluation_index": peak["evaluation_index"],
            "value": peak["value"],
            "v_mod_to_v_fuel": peak["v_mod_to_v_fuel"],
            "k_eff": peak["k_eff"],
            "sigma_k": peak["sigma_k"],
        },
        "peak_optimum_range": span(in_peak),
        "under_moderated_range": span(under),
        "over_moderated_range": span(over),
        "peak_is_interior": bool(under and over),
        "significance_rule": "k_peak - k <= 2 * sqrt(sigma_peak^2 + sigma^2)",
    }


def run_moderator_to_fuel_optimizer(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    parent_job_id: str,
    base_run_config: EigenvalueRunConfig,
    config: ModerationOptimizerConfig,
    *,
    queue: SerialJobQueue | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    child_executor: ChildRunExecutor | None = None,
    skip_prerun_gate: bool = False,
    cancel_event: threading.Event | None = None,
    is_canceled: Callable[[], bool] | None = None,
) -> ModerationOptimizerResult:
    if config.mode not in MODERATION_MODES:
        raise OptimizerInputError(
            "unknown_moderation_mode",
            f"mode must be one of {list(MODERATION_MODES)}, got {config.mode!r}.",
            {"mode": config.mode},
        )
    values = resolve_sweep_values(config.values, config.min_value, config.max_value, config.n_points)
    moderator_to_fuel_ratio(design_snapshot)  # validates lattice support early

    engine = LiveEvaluationEngine(
        design_snapshot,
        jobs_root,
        parent_job_id,
        base_run_config,
        suite="moderator_to_fuel_optimizer",
        run_tag="moderation_point",
        queue=queue,
        manifest_path=manifest_path,
        materials_dir=materials_dir,
        child_executor=child_executor,
        skip_prerun_gate=skip_prerun_gate,
        cancel_event=cancel_event,
        is_canceled=is_canceled,
        group_metadata={"mode": config.mode},
    )
    points: list[dict[str, Any]] = []
    designs: dict[int, dict[str, Any]] = {}
    try:
        for v in values:
            design = copy.deepcopy(design_snapshot)
            if config.mode == "vary_fuel_radius":
                set_fuel_radius(design, v, tuple(config.fuel_component_ids))
            else:
                set_pitch(design, v)
            geo = moderator_to_fuel_ratio(design)
            ev = engine.evaluate(RunOverrides(design), f"{config.mode}={v:.8g}")
            pt = ev.base_dict()
            pt.update(
                {
                    "value": f64(v),
                    "v_mod_to_v_fuel": geo["v_mod_to_v_fuel"],
                    "fuel_area_cm2": geo["fuel_area_cm2"],
                    "moderator_area_cm2": geo["moderator_area_cm2"],
                    "pitch_cm": geo["pitch_cm"],
                    "fuel_radius_cm": f64(current_fuel_radius(design, tuple(config.fuel_component_ids))),
                    "pin_outer_radius_cm": f64(max_pin_outer_radius_cm(design)),
                }
            )
            points.append(pt)
            designs[ev.evaluation_index] = design
    except EvaluationCanceled:
        payload = canceled_payload(
            engine, suite="moderator_to_fuel_optimizer", extra={"mode": config.mode}
        )
        path = write_canceled_record(engine, payload, "moderation_optimizer_pass_record.json")
        return ModerationOptimizerResult(
            parent_job_id, "failed", payload, path, tuple(engine.child_run_ids)
        )

    roll = engine.rollup()
    assert roll is not None
    ranges = moderation_ranges(points)
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "parent_job_id": parent_job_id,
        "created_utc": utc_now_iso(),
        "suite": "moderator_to_fuel_optimizer",
        "preset": base_run_config.preset,
        "status": "completed",
        "canceled": False,
        "mode": config.mode,
        "varied_parameter": "fuel_radius_cm" if config.mode == "vary_fuel_radius" else "pitch_cm",
        "varied_parameter_unit": "cm",
        "baseline": {
            "pitch_cm": f64(design_snapshot["archetype_config"][pitch_key(design_snapshot)]),
            "fuel_radius_cm": f64(
                current_fuel_radius(design_snapshot, tuple(config.fuel_component_ids))
            ),
            "v_mod_to_v_fuel": moderator_to_fuel_ratio(design_snapshot)["v_mod_to_v_fuel"],
        },
        "ratio_definition": (
            "V_mod / V_fuel = (occupied lattice cell area - pin outer cross-section area) / fuel "
            "cross-section area, computed from the design geometry at each point"
        ),
        "method": MODERATION_METHOD_TEXT,
        "points": sorted(points, key=lambda p: p["value"]),
        "ranges": ranges,
        "optimized_value": ranges["peak"]["value"],
        "optimized_v_mod_to_v_fuel": ranges["peak"]["v_mod_to_v_fuel"],
        "optimized_k_eff": ranges["peak"]["k_eff"],
        "optimized_sigma_k": ranges["peak"]["sigma_k"],
        "targets_source": "live_openmc_runs_on_actual_core",
        "precomputed_tables_used": False,
        **rollup_fields(roll),
        "child_run_ids": list(engine.child_run_ids),
        "execution_order": engine.execution_order(),
        "design_mutated": not engine.caller_design_unchanged(),
    }
    validate_moderation_optimizer_result_schema(payload)
    parent = engine.parent_dir()
    parent.mkdir(parents=True, exist_ok=True)
    path = parent / "moderation_optimizer_result.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return ModerationOptimizerResult(
        parent_job_id,
        "completed",
        payload,
        path,
        tuple(engine.child_run_ids),
        optimized_design=copy.deepcopy(designs[ranges["peak"]["evaluation_index"]]),
        optimized_value=f64(ranges["peak"]["value"]),
    )
