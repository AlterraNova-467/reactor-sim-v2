"""Exact non-dominated Pareto frontier for two or more objectives.

A valid point i is dominated when another valid point j is at least as good on
every objective and strictly better on at least one. Maximize objectives treat
larger values as better; minimize objectives treat smaller values as better.

Failed points, non-finite objective values, and points missing a required
objective are excluded from the frontier and flagged. They are never promoted
to Pareto-optimal. Ties (identical objective vectors) remain mutually
non-dominated. Frontier indices are reported in ascending original-point order.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from physics.trade_studies.errors import TradeStudyError

DIRECTIONS = ("maximize", "minimize")
FAILED_STATUSES = frozenset({"failed", "cancelled", "skipped", "invalid"})


def _finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _objective_value(point: Mapping[str, Any], metric: str) -> Any:
    metrics = point.get("metrics")
    if isinstance(metrics, Mapping) and metric in metrics:
        entry = metrics[metric]
        if isinstance(entry, Mapping) and "value" in entry:
            return entry["value"]
        return entry
    inputs = point.get("inputs")
    if isinstance(inputs, Mapping) and metric in inputs:
        return inputs[metric]
    if metric in point:
        return point[metric]
    return None


def _normalize_objectives(objectives: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    if not isinstance(objectives, Sequence) or isinstance(objectives, (str, bytes)):
        raise TradeStudyError("invalid_objectives", "objectives must be a list.", {})
    if len(objectives) < 2:
        raise TradeStudyError(
            "invalid_objectives",
            "Pareto computation requires at least two objectives.",
            {"objective_count": len(objectives)},
        )
    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    for i, raw in enumerate(objectives):
        if not isinstance(raw, Mapping):
            raise TradeStudyError(
                "invalid_objectives",
                f"Objective {i} must be an object with metric and direction.",
                {"index": i},
            )
        metric = raw.get("metric")
        direction = raw.get("direction")
        if not isinstance(metric, str) or not metric.strip():
            raise TradeStudyError(
                "invalid_objectives",
                f"Objective {i} requires a non-empty metric name.",
                {"index": i},
            )
        if direction not in DIRECTIONS:
            raise TradeStudyError(
                "invalid_objective_direction",
                f"Objective {metric!r} direction must be 'maximize' or 'minimize'.",
                {"metric": metric, "direction": direction},
            )
        if metric in seen:
            raise TradeStudyError(
                "duplicate_objective",
                f"Objective metric {metric!r} is repeated.",
                {"metric": metric},
            )
        seen.add(metric)
        normalized.append({"metric": metric, "direction": str(direction)})
    return normalized


def _exclusion_reason(point: Mapping[str, Any], objectives: Sequence[Mapping[str, str]]) -> str | None:
    status = str(point.get("status", "completed"))
    if status in FAILED_STATUSES:
        return f"status_{status}"
    if point.get("failed") is True:
        return "failed_point"
    for objective in objectives:
        value = _objective_value(point, objective["metric"])
        if value is None:
            return f"missing_objective:{objective['metric']}"
        if not _finite(value):
            return f"non_finite_objective:{objective['metric']}"
    return None


def _better(a: float, b: float, direction: str) -> bool:
    if direction == "maximize":
        return a > b
    return a < b


def _at_least_as_good(a: float, b: float, direction: str) -> bool:
    if direction == "maximize":
        return a >= b
    return a <= b


def _dominates(
    challenger: Sequence[float],
    incumbent: Sequence[float],
    objectives: Sequence[Mapping[str, str]],
) -> bool:
    strictly_better = False
    for i, objective in enumerate(objectives):
        if not _at_least_as_good(challenger[i], incumbent[i], objective["direction"]):
            return False
        if _better(challenger[i], incumbent[i], objective["direction"]):
            strictly_better = True
    return strictly_better


def compute_pareto_frontier(
    points: Sequence[Mapping[str, Any]],
    objectives: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Return exact non-dominated indices and per-point Pareto flags."""
    normalized = _normalize_objectives(objectives)
    if not isinstance(points, Sequence) or isinstance(points, (str, bytes)):
        raise TradeStudyError("invalid_points", "points must be a list.", {})

    annotated: list[dict[str, Any]] = []
    eligible: list[tuple[int, list[float]]] = []
    excluded: list[dict[str, Any]] = []

    for index, raw in enumerate(points):
        if not isinstance(raw, Mapping):
            raise TradeStudyError(
                "invalid_points",
                f"Point {index} must be an object.",
                {"index": index},
            )
        point_index = raw.get("point_index", index)
        if isinstance(point_index, bool) or not isinstance(point_index, int):
            point_index = index
        reason = _exclusion_reason(raw, normalized)
        record = {
            "point_index": point_index,
            "is_pareto_optimal": False,
            "pareto_excluded": reason is not None,
        }
        if reason is not None:
            record["pareto_exclusion_reason"] = reason
            excluded.append({"point_index": point_index, "reason": reason})
            annotated.append(record)
            continue
        vector = [float(_objective_value(raw, obj["metric"])) for obj in normalized]
        eligible.append((len(annotated), vector))
        annotated.append(record)

    frontier_local: list[int] = []
    for i, (local_i, vector_i) in enumerate(eligible):
        dominated = False
        for j, (_local_j, vector_j) in enumerate(eligible):
            if i == j:
                continue
            if _dominates(vector_j, vector_i, normalized):
                dominated = True
                break
        if not dominated:
            annotated[local_i]["is_pareto_optimal"] = True
            frontier_local.append(local_i)

    frontier_indices = [int(annotated[i]["point_index"]) for i in frontier_local]
    frontier_indices.sort()
    return {
        "objectives": normalized,
        "frontier_indices": frontier_indices,
        "frontier_count": len(frontier_indices),
        "eligible_count": len(eligible),
        "excluded_points": excluded,
        "points": annotated,
        "tie_breaking": "identical_objective_vectors_remain_mutually_non_dominated",
        "frontier_index_order": "ascending_original_point_index",
        "failed_point_policy": "exclude_and_flag_never_promote",
    }
