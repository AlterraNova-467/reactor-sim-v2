"""M5-T01 exact non-dominated Pareto frontier tests."""

from __future__ import annotations

import math

import pytest

from physics.trade_studies.errors import TradeStudyError
from physics.trade_studies.pareto import compute_pareto_frontier


def _pt(index: int, **metrics: float) -> dict:
    return {
        "point_index": index,
        "status": "completed",
        "metrics": {name: {"value": value, "unit": "1"} for name, value in metrics.items()},
    }


def test_pareto_2d_maximize_both() -> None:
    points = [
        _pt(0, x=1.0, y=1.0),
        _pt(1, x=2.0, y=2.0),
        _pt(2, x=3.0, y=0.5),
        _pt(3, x=0.5, y=3.0),
    ]
    result = compute_pareto_frontier(
        points,
        [{"metric": "x", "direction": "maximize"}, {"metric": "y", "direction": "maximize"}],
    )
    assert result["frontier_indices"] == [1, 2, 3]
    flags = {item["point_index"]: item["is_pareto_optimal"] for item in result["points"]}
    assert flags[0] is False
    assert flags[1] is True


def test_pareto_2d_mixed_min_max() -> None:
    points = [
        _pt(0, cost=1.0, score=1.0),
        _pt(1, cost=2.0, score=3.0),
        _pt(2, cost=3.0, score=2.0),
        _pt(3, cost=1.5, score=2.5),
    ]
    result = compute_pareto_frontier(
        points,
        [{"metric": "cost", "direction": "minimize"}, {"metric": "score", "direction": "maximize"}],
    )
    assert 0 in result["frontier_indices"]
    assert 1 in result["frontier_indices"]
    assert 2 not in result["frontier_indices"]


def test_pareto_3d_frontier() -> None:
    points = [
        _pt(0, a=1.0, b=1.0, c=1.0),
        _pt(1, a=2.0, b=0.5, c=0.5),
        _pt(2, a=0.5, b=2.0, c=0.5),
        _pt(3, a=0.5, b=0.5, c=2.0),
        _pt(4, a=0.4, b=0.4, c=0.4),
    ]
    result = compute_pareto_frontier(
        points,
        [
            {"metric": "a", "direction": "maximize"},
            {"metric": "b", "direction": "maximize"},
            {"metric": "c", "direction": "maximize"},
        ],
    )
    assert result["frontier_indices"] == [0, 1, 2, 3]
    assert 4 not in result["frontier_indices"]


def test_pareto_ties_remain_mutually_non_dominated() -> None:
    points = [_pt(0, x=1.0, y=2.0), _pt(1, x=1.0, y=2.0), _pt(2, x=0.5, y=0.5)]
    result = compute_pareto_frontier(
        points,
        [{"metric": "x", "direction": "maximize"}, {"metric": "y", "direction": "maximize"}],
    )
    assert result["frontier_indices"] == [0, 1]
    assert result["tie_breaking"] == "identical_objective_vectors_remain_mutually_non_dominated"


def test_pareto_single_point() -> None:
    result = compute_pareto_frontier(
        [_pt(0, x=1.0, y=1.0)],
        [{"metric": "x", "direction": "maximize"}, {"metric": "y", "direction": "minimize"}],
    )
    assert result["frontier_indices"] == [0]
    assert result["points"][0]["is_pareto_optimal"] is True


def test_pareto_all_but_one_dominated() -> None:
    points = [_pt(0, x=1.0, y=1.0), _pt(1, x=2.0, y=2.0), _pt(2, x=0.0, y=0.0)]
    result = compute_pareto_frontier(
        points,
        [{"metric": "x", "direction": "maximize"}, {"metric": "y", "direction": "maximize"}],
    )
    assert result["frontier_indices"] == [1]


def test_pareto_failed_and_nan_points_excluded_never_promoted() -> None:
    points = [
        _pt(0, x=1.0, y=1.0),
        {"point_index": 1, "status": "failed", "metrics": {"x": {"value": 9.0, "unit": "1"}, "y": {"value": 9.0, "unit": "1"}}},
        {"point_index": 2, "status": "completed", "metrics": {"x": {"value": math.nan, "unit": "1"}, "y": {"value": 4.0, "unit": "1"}}},
        _pt(3, x=0.2, y=0.2),
    ]
    result = compute_pareto_frontier(
        points,
        [{"metric": "x", "direction": "maximize"}, {"metric": "y", "direction": "maximize"}],
    )
    assert result["frontier_indices"] == [0]
    excluded = {item["point_index"]: item["reason"] for item in result["excluded_points"]}
    assert excluded[1].startswith("status_failed")
    assert "non_finite_objective" in excluded[2]
    flags = {item["point_index"]: item for item in result["points"]}
    assert flags[1]["is_pareto_optimal"] is False
    assert flags[2]["is_pareto_optimal"] is False
    assert flags[1]["pareto_excluded"] is True


def test_pareto_all_failed_yields_empty_frontier() -> None:
    points = [
        {"point_index": 0, "status": "failed", "metrics": {}},
        {"point_index": 1, "status": "cancelled", "metrics": {}},
    ]
    result = compute_pareto_frontier(
        points,
        [{"metric": "x", "direction": "maximize"}, {"metric": "y", "direction": "minimize"}],
    )
    assert result["frontier_indices"] == []
    assert result["eligible_count"] == 0


def test_pareto_requires_two_objectives() -> None:
    with pytest.raises(TradeStudyError) as exc:
        compute_pareto_frontier([_pt(0, x=1.0, y=1.0)], [{"metric": "x", "direction": "maximize"}])
    assert exc.value.code == "invalid_objectives"
