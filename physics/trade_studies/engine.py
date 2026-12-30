"""Trade-study sweep execution from live solver evaluations (M5-T01)."""

from __future__ import annotations

import copy
import json
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from physics.trade_studies.errors import TradeStudyError
from physics.trade_studies.evaluators import (
    Evaluator,
    apply_point_parameters,
    live_evaluator_for_preset,
)
from physics.trade_studies.grid import build_grid
from physics.trade_studies.pareto import compute_pareto_frontier
from physics.trade_studies.presets import get_preset, refuse_if_disabled
from physics.trade_studies.schema import validate_trade_study_result_schema
from physics.worker.events import utc_now_iso

CancelCheck = Callable[[], bool]


class SweepCanceled(Exception):
    """Raised when a trade-study sweep is cancelled between points."""


def _study_dir(jobs_root: Path, study_id: str) -> Path:
    return Path(jobs_root) / "trade_studies" / study_id


def cancel_requested(jobs_root: Path, study_id: str, cancel_event: threading.Event | None) -> bool:
    if cancel_event is not None and cancel_event.is_set():
        return True
    return (_study_dir(jobs_root, study_id) / ".cancel_request").exists()


def _metric_names(metrics: list[Any]) -> list[str]:
    names: list[str] = []
    for item in metrics:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, Mapping) and isinstance(item.get("name"), str):
            names.append(str(item["name"]))
        else:
            raise TradeStudyError("invalid_metrics", "Each metric must be a name or an object with name.", {})
    if not names:
        raise TradeStudyError("missing_metrics", "A sweep requires at least one metric.", {})
    return names


def _axes_from_request(request: Mapping[str, Any], preset: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    raw_axes = request.get("axes")
    if raw_axes is None and preset is not None:
        raw_axes = copy.deepcopy(preset.get("axes"))
    if not isinstance(raw_axes, list) or not raw_axes:
        raise TradeStudyError("missing_axes", "A sweep requires explicit axes.", {})
    axes: list[dict[str, Any]] = []
    control_banks = request.get("control_banks")
    for axis in raw_axes:
        if not isinstance(axis, Mapping):
            raise TradeStudyError("invalid_axis", "Each sweep axis must be an object.", {})
        item = dict(axis)
        parameter = item.get("parameter")
        if parameter == "rod_position" or (
            isinstance(parameter, Mapping) and parameter.get("shortcut") == "rod_position"
        ):
            if not control_banks:
                raise TradeStudyError(
                    "missing_required_input",
                    "control_elements_vs_keff requires explicit control_banks.",
                    {"missing": ["control_banks"]},
                )
            if isinstance(parameter, str):
                item["parameter"] = {"shortcut": "rod_position", "control_banks": list(control_banks)}
            else:
                merged = dict(parameter)
                merged["control_banks"] = list(control_banks)
                item["parameter"] = merged
        axes.append(item)
    return axes


def validate_trade_study_request(request: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(request, Mapping):
        raise TradeStudyError("invalid_request", "Trade-study request must be an object.", {})
    preset_id = request.get("preset_id")
    preset = None
    if preset_id is not None:
        if not isinstance(preset_id, str):
            raise TradeStudyError("invalid_preset", "preset_id must be a string.", {})
        preset = refuse_if_disabled(preset_id)
    dimensionality = request.get("dimensionality")
    if dimensionality is None and preset is not None:
        dimensionality = preset["dimensionality"]
    if dimensionality not in {"x_vs_y", "x_y_z"}:
        raise TradeStudyError(
            "invalid_dimensionality",
            "dimensionality must be 'x_vs_y' (1D) or 'x_y_z' (2D).",
            {"dimensionality": dimensionality},
        )
    axes = _axes_from_request(request, preset)
    grid = build_grid(axes, str(dimensionality))
    metrics = request.get("metrics")
    if metrics is None and preset is not None:
        metrics = preset.get("metrics")
    if not isinstance(metrics, list):
        raise TradeStudyError("missing_metrics", "A sweep requires an explicit metrics list.", {})
    metric_names = _metric_names(metrics)
    objectives = request.get("objectives")
    if objectives is None and preset is not None:
        objectives = preset.get("default_objectives")
    design = request.get("design")
    if design is not None and not isinstance(design, Mapping):
        raise TradeStudyError("invalid_design", "design must be an object when provided.", {})
    return {
        "preset_id": preset_id,
        "preset": preset,
        "dimensionality": dimensionality,
        "axes": grid["axes"],
        "grid": grid,
        "metrics": metrics,
        "metric_names": metric_names,
        "objectives": objectives,
        "design_present": design is not None,
    }


def _failed_point(
    grid_point: Mapping[str, Any],
    *,
    status: str,
    error: str,
    error_code: str,
) -> dict[str, Any]:
    return {
        "point_index": grid_point["point_index"],
        "inputs": dict(grid_point["inputs"]),
        "axis_indices": dict(grid_point["axis_indices"]),
        "status": status,
        "error": error,
        "error_code": error_code,
        "is_pareto_optimal": False,
        "pareto_excluded": True,
        "metrics": {},
        "provenance": {
            "computed_by": "physics.trade_studies.engine.run_trade_study",
            "live_evaluation": True,
            "surrogate_used": False,
            "interpolation_used": False,
        },
        "accuracy_tier": "screening",
        "verified_reason": error,
        "not_usable_for_final_margins": True,
        "usable_for_final_margins": False,
    }


def _normalize_success_point(
    grid_point: Mapping[str, Any],
    evaluation: Mapping[str, Any],
) -> dict[str, Any]:
    metrics = evaluation.get("metrics")
    if not isinstance(metrics, Mapping):
        raise TradeStudyError(
            "invalid_evaluation",
            "Evaluator result must include a metrics object.",
            {"point_index": grid_point["point_index"]},
        )
    usable = evaluation.get("usable_for_final_margins")
    not_usable = evaluation.get("not_usable_for_final_margins")
    if not_usable is None and usable is not None:
        not_usable = not bool(usable)
    if usable is None and not_usable is not None:
        usable = not bool(not_usable)
    point = {
        "point_index": grid_point["point_index"],
        "inputs": dict(grid_point["inputs"]),
        "axis_indices": dict(grid_point["axis_indices"]),
        "status": str(evaluation.get("status") or "completed"),
        "metrics": dict(metrics),
        "accuracy_tier": str(evaluation.get("accuracy_tier") or "screening"),
        "verified_reason": str(evaluation.get("verified_reason") or "live solver evaluation"),
        "provenance": dict(evaluation.get("provenance") or {}),
        "is_pareto_optimal": False,
    }
    if "verified" in evaluation:
        point["verified"] = bool(evaluation["verified"])
    if "run_id" in evaluation:
        point["run_id"] = evaluation["run_id"]
    if usable is not None:
        point["usable_for_final_margins"] = bool(usable)
    if not_usable is not None:
        point["not_usable_for_final_margins"] = not_usable
    if "validity_flags" in evaluation:
        point["validity_flags"] = list(evaluation["validity_flags"])
    if "margin_usability_reasons" in evaluation:
        point["margin_usability_reasons"] = list(evaluation["margin_usability_reasons"])
    if evaluation.get("sigma") is not None:
        point["sigma"] = evaluation["sigma"]
    if point["status"] != "completed":
        point["error"] = str(evaluation.get("error") or point["status"])
        point["error_code"] = str(evaluation.get("error_code") or point["status"])
        point["pareto_excluded"] = True
    provenance = point["provenance"]
    provenance.setdefault("live_evaluation", True)
    provenance.setdefault("surrogate_used", False)
    provenance.setdefault("interpolation_used", False)
    provenance.setdefault("computed_by", "physics.trade_studies.engine.run_trade_study")
    return point


def run_trade_study(
    request: Mapping[str, Any],
    jobs_root: Path,
    study_id: str,
    *,
    evaluator: Evaluator | None = None,
    cancel_event: threading.Event | None = None,
    is_canceled: CancelCheck | None = None,
    child_executor: Any = None,
) -> dict[str, Any]:
    validated = validate_trade_study_request(request)
    jobs_root = Path(jobs_root)
    study_dir = _study_dir(jobs_root, study_id)
    study_dir.mkdir(parents=True, exist_ok=True)
    (study_dir / "request.json").write_text(json.dumps(dict(request), indent=2) + "\n", encoding="utf-8")

    design = request.get("design")
    if not isinstance(design, Mapping):
        raise TradeStudyError(
            "missing_required_input",
            "A trade-study sweep requires an explicit design snapshot.",
            {"missing": ["design"]},
        )

    metric_names = list(validated["metric_names"])
    preset_id = validated["preset_id"]
    live_eval = evaluator or live_evaluator_for_preset(preset_id if isinstance(preset_id, str) else None, metric_names)

    engine = None
    if evaluator is None:
        try:
            from physics.optimizers.evaluation import LiveEvaluationEngine
            from physics.trade_studies.evaluators import _eigenvalue_config, _require_run_config

            run_config = _eigenvalue_config(_require_run_config(request))
            engine = LiveEvaluationEngine(
                dict(design),
                jobs_root,
                study_id,
                run_config,
                suite="trade_study",
                run_tag="trade_point",
                child_executor=child_executor,
                skip_prerun_gate=bool(request.get("skip_prerun_gate", False)),
                cancel_event=cancel_event,
                is_canceled=is_canceled,
                group_metadata={"preset_id": preset_id} if preset_id else None,
            )
        except TradeStudyError as exc:
            setup_error = str(exc)
            engine = None
        except Exception as exc:  # noqa: BLE001 - live solver import/setup failure is recorded, not hidden
            setup_error = str(exc)
            engine = None
        else:
            setup_error = None
    else:
        setup_error = None

    points: list[dict[str, Any]] = []
    canceled = False
    for grid_point in validated["grid"]["points"]:
        if cancel_requested(jobs_root, study_id, cancel_event) or (is_canceled is not None and is_canceled()):
            canceled = True
            points.append(
                _failed_point(
                    grid_point,
                    status="cancelled",
                    error="Trade-study sweep cancelled before this point was evaluated.",
                    error_code="cancelled",
                )
            )
            continue
        if setup_error is not None and evaluator is None:
            points.append(
                _failed_point(
                    grid_point,
                    status="failed",
                    error=setup_error,
                    error_code="live_solver_unavailable",
                )
            )
            continue
        try:
            applied = apply_point_parameters(design, grid_point, validated["axes"])
            context = {
                "request": dict(request),
                "design": applied["design"],
                "overrides": applied["overrides"],
                "point": grid_point,
                "point_index": grid_point["point_index"],
                "label": ",".join(f"{k}={v:.8g}" for k, v in grid_point["inputs"].items()),
                "engine": engine,
                "jobs_root": jobs_root,
                "study_id": study_id,
                "child_executor": child_executor,
            }
            evaluation = live_eval(context)
            if not isinstance(evaluation, Mapping):
                raise TradeStudyError("invalid_evaluation", "Evaluator must return an object.", {})
            points.append(_normalize_success_point(grid_point, evaluation))
        except SweepCanceled:
            canceled = True
            points.append(
                _failed_point(
                    grid_point,
                    status="cancelled",
                    error="Trade-study sweep cancelled during this point.",
                    error_code="cancelled",
                )
            )
        except Exception as exc:  # noqa: BLE001 - per-point failure is recorded and the sweep continues
            code = getattr(exc, "code", "point_evaluation_failed")
            points.append(
                _failed_point(
                    grid_point,
                    status="failed",
                    error=str(exc),
                    error_code=str(code),
                )
            )

    objectives = validated.get("objectives")
    pareto = None
    if isinstance(objectives, list) and len(objectives) >= 2:
        pareto = compute_pareto_frontier(points, objectives)
        flags = {item["point_index"]: item for item in pareto["points"]}
        for point in points:
            flag = flags.get(point["point_index"])
            if flag is None:
                continue
            point["is_pareto_optimal"] = bool(flag["is_pareto_optimal"])
            if flag.get("pareto_excluded"):
                point["pareto_excluded"] = True
                point["pareto_exclusion_reason"] = flag.get("pareto_exclusion_reason")

    completed = sum(1 for p in points if p["status"] == "completed")
    failed = sum(1 for p in points if p["status"] == "failed")
    cancelled_points = sum(1 for p in points if p["status"] == "cancelled")
    if canceled:
        status = "cancelled"
    elif failed and completed:
        status = "completed_with_failures"
    elif failed and not completed:
        status = "failed"
    else:
        status = "completed"

    result = {
        "schema_version": "1.0.0",
        "study_id": study_id,
        "created_utc": utc_now_iso(),
        "status": status,
        "canceled": canceled,
        "dimensionality": validated["dimensionality"],
        "axes": validated["axes"],
        "metrics": validated["metrics"],
        "point_count": len(points),
        "completed_count": completed,
        "failed_count": failed,
        "cancelled_count": cancelled_points,
        "points": points,
        "live_evaluation": True,
        "surrogate_used": False,
        "interpolation_used": False,
        "precomputed_tables_used": False,
        "provenance": {
            "computed_by": "physics.trade_studies.engine.run_trade_study",
            "live_evaluation": True,
            "surrogate_used": False,
            "interpolation_used": False,
        },
    }
    if preset_id is not None:
        result["preset_id"] = preset_id
        result["preset"] = get_preset(str(preset_id))
    if pareto is not None:
        result["objectives"] = pareto["objectives"]
        result["pareto"] = {
            "frontier_indices": pareto["frontier_indices"],
            "frontier_count": pareto["frontier_count"],
            "eligible_count": pareto["eligible_count"],
            "excluded_points": pareto["excluded_points"],
            "tie_breaking": pareto["tie_breaking"],
            "frontier_index_order": pareto["frontier_index_order"],
            "failed_point_policy": pareto["failed_point_policy"],
        }
    validate_trade_study_result_schema(result)
    result_path = study_dir / "trade_study_result.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    result["result_path"] = str(result_path)
    return result
