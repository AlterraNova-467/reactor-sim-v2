"""Deterministic 1D and 2D parameter grid generation with explicit bound checks."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from physics.trade_studies.errors import TradeStudyError

AXIS_KINDS_1D = ("x_vs_y",)
AXIS_KINDS_2D = ("x_y_z",)


def require_finite(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TradeStudyError(
            "invalid_numeric_value",
            f"{name} must be a finite number, got {value!r}.",
            {name: value},
        )
    number = float(value)
    if not math.isfinite(number):
        raise TradeStudyError(
            "invalid_numeric_value",
            f"{name} must be a finite number, got {value!r}.",
            {name: value},
        )
    return number


def linspace_points(min_value: float, max_value: float, n_points: int) -> list[float]:
    lo = require_finite("min_value", min_value)
    hi = require_finite("max_value", max_value)
    if isinstance(n_points, bool) or not isinstance(n_points, int) or n_points < 2:
        raise TradeStudyError(
            "invalid_point_count",
            f"n_points must be an integer >= 2, got {n_points!r}.",
            {"n_points": n_points},
        )
    if not hi > lo:
        raise TradeStudyError(
            "invalid_range",
            f"max_value ({hi}) must be greater than min_value ({lo}).",
            {"min_value": lo, "max_value": hi},
        )
    span = hi - lo
    last = n_points - 1
    points = [lo + (span * i) / last for i in range(n_points)]
    points[0] = lo
    points[-1] = hi
    return points


def _axis_values(axis: Mapping[str, Any], axis_name: str) -> list[float]:
    values = axis.get("values")
    min_value = axis.get("min_value")
    max_value = axis.get("max_value")
    n_points = axis.get("n_points")
    lower_bound = axis.get("lower_bound")
    upper_bound = axis.get("upper_bound")

    if values is not None:
        if min_value is not None or max_value is not None or n_points is not None:
            raise TradeStudyError(
                "ambiguous_point_specification",
                f"Axis {axis_name!r} must provide either explicit values or "
                "(min_value, max_value, n_points), not both.",
                {"axis": axis_name},
            )
        if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
            raise TradeStudyError(
                "invalid_values",
                f"Axis {axis_name!r} values must be a list of finite numbers.",
                {"axis": axis_name},
            )
        parsed = [require_finite(f"{axis_name}.values[{i}]", v) for i, v in enumerate(values)]
        if len(parsed) < 1:
            raise TradeStudyError(
                "invalid_values",
                f"Axis {axis_name!r} requires at least one explicit value.",
                {"axis": axis_name, "count": 0},
            )
        if len(set(parsed)) != len(parsed):
            raise TradeStudyError(
                "duplicate_values",
                f"Axis {axis_name!r} values must be unique.",
                {"axis": axis_name},
            )
        ordered = sorted(parsed)
    else:
        if min_value is None or max_value is None or n_points is None:
            raise TradeStudyError(
                "missing_point_specification",
                f"Axis {axis_name!r} requires explicit values or all of "
                "min_value, max_value, n_points.",
                {"axis": axis_name},
            )
        ordered = linspace_points(min_value, max_value, n_points)

    if lower_bound is not None:
        lo = require_finite(f"{axis_name}.lower_bound", lower_bound)
        for value in ordered:
            if value < lo:
                raise TradeStudyError(
                    "parameter_out_of_bounds",
                    f"Axis {axis_name!r} value {value} is below lower_bound {lo}.",
                    {"axis": axis_name, "value": value, "lower_bound": lo},
                )
    if upper_bound is not None:
        hi = require_finite(f"{axis_name}.upper_bound", upper_bound)
        for value in ordered:
            if value > hi:
                raise TradeStudyError(
                    "parameter_out_of_bounds",
                    f"Axis {axis_name!r} value {value} is above upper_bound {hi}.",
                    {"axis": axis_name, "value": value, "upper_bound": hi},
                )
    if lower_bound is not None and upper_bound is not None:
        lo = require_finite(f"{axis_name}.lower_bound", lower_bound)
        hi = require_finite(f"{axis_name}.upper_bound", upper_bound)
        if not hi > lo:
            raise TradeStudyError(
                "invalid_bounds",
                f"Axis {axis_name!r} upper_bound ({hi}) must be greater than lower_bound ({lo}).",
                {"axis": axis_name, "lower_bound": lo, "upper_bound": hi},
            )
    return ordered


def validate_axis(axis: Mapping[str, Any], expected_name: str | None = None) -> dict[str, Any]:
    if not isinstance(axis, Mapping):
        raise TradeStudyError("invalid_axis", "Each sweep axis must be an object.", {})
    name = axis.get("name")
    if not isinstance(name, str) or not name.strip():
        raise TradeStudyError("invalid_axis", "Each sweep axis requires a non-empty name.", {})
    if expected_name is not None and name != expected_name:
        raise TradeStudyError(
            "invalid_axis",
            f"Expected axis name {expected_name!r}, got {name!r}.",
            {"expected": expected_name, "name": name},
        )
    parameter = axis.get("parameter")
    if not isinstance(parameter, (str, Mapping)):
        raise TradeStudyError(
            "invalid_parameter",
            f"Axis {name!r} requires a parameter shortcut or structured parameter object.",
            {"axis": name},
        )
    unit = axis.get("unit")
    if not isinstance(unit, str) or not unit.strip():
        raise TradeStudyError(
            "missing_unit",
            f"Axis {name!r} requires an explicit unit. Units are never defaulted.",
            {"axis": name},
        )
    values = _axis_values(axis, name)
    record = {
        "name": name,
        "parameter": parameter,
        "unit": unit,
        "values": values,
        "point_count": len(values),
    }
    if axis.get("lower_bound") is not None:
        record["lower_bound"] = require_finite(f"{name}.lower_bound", axis.get("lower_bound"))
    if axis.get("upper_bound") is not None:
        record["upper_bound"] = require_finite(f"{name}.upper_bound", axis.get("upper_bound"))
    return record


def build_grid(axes: Sequence[Mapping[str, Any]], dimensionality: str) -> dict[str, Any]:
    if dimensionality not in {"x_vs_y", "x_y_z"}:
        raise TradeStudyError(
            "invalid_dimensionality",
            "dimensionality must be 'x_vs_y' (1D) or 'x_y_z' (2D).",
            {"dimensionality": dimensionality},
        )
    expected = 1 if dimensionality == "x_vs_y" else 2
    if len(axes) != expected:
        raise TradeStudyError(
            "invalid_axis_count",
            f"{dimensionality} requires {expected} axis/axes, got {len(axes)}.",
            {"dimensionality": dimensionality, "axis_count": len(axes)},
        )
    validated = [validate_axis(axis) for axis in axes]
    names = [axis["name"] for axis in validated]
    if len(set(names)) != len(names):
        raise TradeStudyError("duplicate_axis_name", "Sweep axis names must be unique.", {"names": names})

    points: list[dict[str, Any]] = []
    if dimensionality == "x_vs_y":
        x_axis = validated[0]
        for i, x_value in enumerate(x_axis["values"]):
            points.append(
                {
                    "point_index": i,
                    "inputs": {x_axis["name"]: x_value},
                    "axis_indices": {x_axis["name"]: i},
                }
            )
    else:
        x_axis, y_axis = validated
        index = 0
        for i, x_value in enumerate(x_axis["values"]):
            for j, y_value in enumerate(y_axis["values"]):
                points.append(
                    {
                        "point_index": index,
                        "inputs": {x_axis["name"]: x_value, y_axis["name"]: y_value},
                        "axis_indices": {x_axis["name"]: i, y_axis["name"]: j},
                    }
                )
                index += 1
    return {
        "dimensionality": dimensionality,
        "axes": validated,
        "points": points,
        "point_count": len(points),
        "grid_order": "x_slowest_then_y" if dimensionality == "x_y_z" else "x_ascending",
    }
