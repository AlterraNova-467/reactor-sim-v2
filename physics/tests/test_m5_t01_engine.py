"""M5-T01 sweep engine, grid, presets, schema, and CLI tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from physics.trade_studies.cli import dispatch, main
from physics.trade_studies.engine import run_trade_study, validate_trade_study_request
from physics.trade_studies.errors import TradeStudyError
from physics.trade_studies.grid import build_grid, linspace_points
from physics.trade_studies.presets import DISABLED_LIFETIME_REASON, get_preset, list_presets
from physics.trade_studies.schema import validate_trade_study_result_schema


def _design() -> dict:
    return {"core": {"x": 1.0, "y": 2.0}, "hierarchy": {"sub_parts": [{"material_id": "fuel.uo2", "enrichment_wt_pct": 3.0}]}}


def _hook(context: dict) -> dict:
    x = float(context["point"]["inputs"].get("x", context["point"]["inputs"].get("enrichment_wt_pct", 0.0)))
    y = float(context["point"]["inputs"].get("y", 1.0))
    failed = context["request"].get("fail_at")
    if failed is not None and context["point_index"] == int(failed):
        raise RuntimeError("injected point failure")
    usable = context["point_index"] != 1
    return {
        "status": "completed",
        "metrics": {
            "k_eff": {"value": 0.9 + 0.01 * x, "unit": "1", "sigma": 0.0002},
            "score": {"value": y, "unit": "1"},
        },
        "accuracy_tier": "screening",
        "verified": False,
        "verified_reason": "injected live-hook evaluation for engine orchestration tests",
        "usable_for_final_margins": usable,
        "not_usable_for_final_margins": False if usable else "loop_solver_unvalidated",
        "provenance": {
            "computed_by": "physics.tests.test_m5_t01_engine._hook",
            "live_evaluation": True,
            "surrogate_used": False,
            "interpolation_used": False,
        },
    }


def test_linspace_is_deterministic_and_hits_endpoints() -> None:
    first = linspace_points(1.0, 2.0, 5)
    second = linspace_points(1.0, 2.0, 5)
    assert first == second
    assert first[0] == 1.0
    assert first[-1] == 2.0
    assert first == [1.0, 1.25, 1.5, 1.75, 2.0]


def test_grid_1d_and_2d_order() -> None:
    one = build_grid(
        [{"name": "x", "parameter": "core.x", "unit": "1", "values": [3.0, 1.0, 2.0]}],
        "x_vs_y",
    )
    assert [p["inputs"]["x"] for p in one["points"]] == [1.0, 2.0, 3.0]
    two = build_grid(
        [
            {"name": "x", "parameter": "core.x", "unit": "1", "values": [1.0, 2.0]},
            {"name": "y", "parameter": "core.y", "unit": "1", "values": [10.0, 20.0]},
        ],
        "x_y_z",
    )
    assert [p["inputs"] for p in two["points"]] == [
        {"x": 1.0, "y": 10.0},
        {"x": 1.0, "y": 20.0},
        {"x": 2.0, "y": 10.0},
        {"x": 2.0, "y": 20.0},
    ]


def test_bounds_reject_out_of_range_without_clamping() -> None:
    with pytest.raises(TradeStudyError) as exc:
        build_grid(
            [{"name": "x", "parameter": "core.x", "unit": "1", "values": [0.5], "lower_bound": 1.0, "upper_bound": 2.0}],
            "x_vs_y",
        )
    assert exc.value.code == "parameter_out_of_bounds"


def test_preset_registry_includes_disabled_lifetime() -> None:
    listed = list_presets()
    ids = [item["preset_id"] for item in listed["presets"]]
    assert ids == [
        "keff_vs_enrichment",
        "control_elements_vs_keff",
        "mwt_vs_enrichment",
        "max_power_vs_core_size",
        "dnbr_peak_temp_vs_power",
        "void_worth_vs_moderator_ratio",
        "lifetime_vs_enrichment",
    ]
    lifetime = get_preset("lifetime_vs_enrichment")
    assert lifetime["enabled"] is False
    assert lifetime["status"] == "disabled"
    assert lifetime["reason"] == DISABLED_LIFETIME_REASON
    assert listed["disabled_count"] == 1


def test_disabled_lifetime_preset_refuses_execution() -> None:
    with pytest.raises(TradeStudyError) as exc:
        validate_trade_study_request({"preset_id": "lifetime_vs_enrichment", "design": _design()})
    assert exc.value.code == "preset_disabled"
    assert DISABLED_LIFETIME_REASON in exc.value.message
    body = exc.value.to_dict()
    assert body["details"]["reason"] == DISABLED_LIFETIME_REASON


def test_custom_1d_sweep_records_hook_evaluations(tmp_path: Path) -> None:
    request = {
        "dimensionality": "x_vs_y",
        "design": _design(),
        "axes": [{"name": "x", "parameter": "core.x", "unit": "1", "min_value": 1.0, "max_value": 3.0, "n_points": 3}],
        "metrics": [{"name": "k_eff", "unit": "1"}],
        "objectives": [
            {"metric": "k_eff", "direction": "maximize"},
            {"metric": "x", "direction": "minimize"},
        ],
    }
    result = run_trade_study(request, tmp_path, "study1d", evaluator=_hook)
    validate_trade_study_result_schema({k: v for k, v in result.items() if k != "result_path"})
    assert result["status"] == "completed"
    assert result["point_count"] == 3
    assert result["surrogate_used"] is False
    assert result["interpolation_used"] is False
    assert result["points"][1]["not_usable_for_final_margins"] == "loop_solver_unvalidated"
    assert result["pareto"]["frontier_count"] >= 1
    assert (tmp_path / "trade_studies" / "study1d" / "trade_study_result.json").is_file()


def test_custom_2d_sweep_and_partial_failure(tmp_path: Path) -> None:
    request = {
        "dimensionality": "x_y_z",
        "design": _design(),
        "fail_at": 1,
        "axes": [
            {"name": "x", "parameter": "core.x", "unit": "1", "values": [1.0, 2.0]},
            {"name": "y", "parameter": "core.y", "unit": "1", "values": [10.0, 20.0]},
        ],
        "metrics": [{"name": "k_eff", "unit": "1"}, {"name": "score", "unit": "1"}],
        "objectives": [
            {"metric": "k_eff", "direction": "maximize"},
            {"metric": "score", "direction": "maximize"},
        ],
    }
    result = run_trade_study(request, tmp_path, "study2d", evaluator=_hook)
    assert result["point_count"] == 4
    assert result["failed_count"] == 1
    assert result["status"] == "completed_with_failures"
    failed = result["points"][1]
    assert failed["status"] == "failed"
    assert "injected point failure" in failed["error"]
    assert failed["is_pareto_optimal"] is False
    assert result["points"][0]["status"] == "completed"
    assert result["points"][2]["status"] == "completed"


def test_cancellation_marks_remaining_points(tmp_path: Path) -> None:
    request = {
        "dimensionality": "x_vs_y",
        "design": _design(),
        "axes": [{"name": "x", "parameter": "core.x", "unit": "1", "values": [1.0, 2.0, 3.0]}],
        "metrics": [{"name": "k_eff", "unit": "1"}],
    }
    calls = {"n": 0}

    def cancel_after_first() -> bool:
        return calls["n"] >= 1

    def hook(context: dict) -> dict:
        calls["n"] += 1
        return _hook(context)

    result = run_trade_study(request, tmp_path, "studycancel", evaluator=hook, is_canceled=cancel_after_first)
    assert result["canceled"] is True
    assert result["status"] == "cancelled"
    assert result["points"][0]["status"] == "completed"
    assert result["points"][1]["status"] == "cancelled"
    assert result["points"][2]["status"] == "cancelled"
    assert result["cancelled_count"] == 2


def test_cli_presets_pareto_and_disabled_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["presets"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["preset_count"] == 7

    pareto = dispatch(
        {
            "command": "pareto",
            "points": [
                {"point_index": 0, "status": "completed", "metrics": {"a": 1.0, "b": 1.0}},
                {"point_index": 1, "status": "completed", "metrics": {"a": 2.0, "b": 0.5}},
            ],
            "objectives": [
                {"metric": "a", "direction": "maximize"},
                {"metric": "b", "direction": "maximize"},
            ],
        }
    )
    assert pareto["frontier_indices"] == [0, 1]

    with pytest.raises(TradeStudyError):
        dispatch(
            {
                "command": "run",
                "jobs_root": str(tmp_path),
                "study_id": "disabled",
                "request": {"preset_id": "lifetime_vs_enrichment", "design": _design()},
            }
        )


def test_live_evaluator_without_run_config_fails_points_explicitly(tmp_path: Path) -> None:
    request = {
        "preset_id": "keff_vs_enrichment",
        "design": _design(),
        "axes": [
            {
                "name": "enrichment_wt_pct",
                "parameter": "enrichment_wt_pct",
                "unit": "wt%",
                "values": [2.0, 3.0],
                "lower_bound": 0.0,
                "upper_bound": 99.0,
            }
        ],
    }
    result = run_trade_study(request, tmp_path, "livefail")
    assert result["failed_count"] == 2
    assert result["status"] == "failed"
    for point in result["points"]:
        assert point["status"] == "failed"
        assert point["error"]
        assert point["metrics"] == {}
