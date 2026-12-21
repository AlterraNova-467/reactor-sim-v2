"""Tests for M3-T18: moderator-to-fuel and reflector sizing optimizers, sensitivity sweeps, toggles."""

from __future__ import annotations

import copy
import json
import math
import threading
from pathlib import Path
from typing import Any

import pytest

from physics.neutronics.runner import EigenvalueRunConfig, EigenvalueRunResult
from physics.optimizers import (
    ModerationOptimizerConfig,
    OptimizerInputError,
    OptimizerToggleController,
    ParameterRef,
    ReflectorOptimizerConfig,
    SensitivitySweepConfig,
    moderator_to_fuel_ratio,
    run_moderator_to_fuel_optimizer,
    run_reflector_sizing_optimizer,
    run_sensitivity_sweep,
    validate_moderation_optimizer_result_schema,
    validate_reflector_optimizer_result_schema,
    validate_sensitivity_sweep_result_schema,
)
from physics.optimizers.parameters import (
    current_fuel_radius,
    get_path_value,
    set_fuel_radius,
)
from physics.tests.test_criticality_search import _build_search_core
from physics.tests.test_reactivity_coefficients import _build_compact_bwr_core_with_reflector
from physics.worker.job_folder import JobFolder
from physics.worker.queue import SerialJobQueue

QUICK = EigenvalueRunConfig(batches=6, inactive=2, particles=60, seed=7, preset="quick")


def _synthetic(
    k_fn: Any,
    sigma: float = 0.0002,
    tier: str = "screening",
    on_eval: Any = None,
    calls: list[dict[str, Any]] | None = None,
) -> Any:
    """Deterministic stand-in response used only to drive optimizer orchestration tests."""

    def executor(
        snap: dict[str, Any],
        _jobs_root: Path,
        run_id: str,
        cfg: EigenvalueRunConfig,
        folder: JobFolder,
    ) -> tuple[EigenvalueRunResult, dict[str, Any]]:
        voided = tuple(cfg.void_radial_layer_ids or ())
        if calls is not None:
            calls.append(
                {
                    "run_id": run_id,
                    "snapshot": copy.deepcopy(snap),
                    "voided": voided,
                    "boron": cfg.soluble_boron_ppm,
                    "temps": cfg.temperature_overrides_K,
                }
            )
        if on_eval is not None:
            on_eval(len(calls) if calls is not None else 0)
        k_val = float(k_fn(snap, cfg))
        summary = {
            "run_id": run_id,
            "status": "completed",
            "accuracy_tier": tier,
            "verified": {"value": False, "reason": "synthetic orchestration test"},
            "keff": {"mean": k_val, "std_dev": sigma},
        }
        folder.result_summary_path.write_text(json.dumps(summary), encoding="utf-8")
        res = EigenvalueRunResult(
            run_id=run_id,
            status="completed",
            job_dir=folder.root,
            accuracy_tier="screening",
            verified=False,
            verified_reason="synthetic orchestration test",
            wake_lock_released=True,
            keff_mean=k_val,
            keff_std_dev=sigma,
        )
        return res, summary

    return executor


def _moderation_k(snap: dict[str, Any], _cfg: EigenvalueRunConfig) -> float:
    ratio = moderator_to_fuel_ratio(snap)["v_mod_to_v_fuel"]
    return 1.25 - 0.03 * (ratio - 2.2) ** 2


def _reflector_thickness_of(snap: dict[str, Any], cfg: EigenvalueRunConfig) -> float:
    if cfg.void_radial_layer_ids:
        return 0.0
    layer = snap["radial_stack"]["layers"][0]
    return float(layer["outer_radius_cm"]) - float(layer["inner_radius_cm"])


def _reflector_k(snap: dict[str, Any], cfg: EigenvalueRunConfig) -> float:
    t = _reflector_thickness_of(snap, cfg)
    return 0.90 + 0.12 * (1.0 - math.exp(-t / 3.0))


def _run_mod(tmp_path: Path, design: dict[str, Any], cfg: ModerationOptimizerConfig, ex: Any, **kw: Any) -> Any:
    jobs_root = tmp_path / "jobs"
    return run_moderator_to_fuel_optimizer(
        design, jobs_root, "mod_case", QUICK, cfg,
        queue=SerialJobQueue(jobs_root), child_executor=ex, skip_prerun_gate=True, **kw,
    )


def _run_refl(tmp_path: Path, design: dict[str, Any], cfg: ReflectorOptimizerConfig, ex: Any, **kw: Any) -> Any:
    jobs_root = tmp_path / "jobs"
    return run_reflector_sizing_optimizer(
        design, jobs_root, "refl_case", QUICK, cfg,
        queue=SerialJobQueue(jobs_root), child_executor=ex, skip_prerun_gate=True, **kw,
    )


def _run_sweep(tmp_path: Path, design: dict[str, Any], cfg: SensitivitySweepConfig, ex: Any, **kw: Any) -> Any:
    jobs_root = tmp_path / "jobs"
    return run_sensitivity_sweep(
        design, jobs_root, "sweep_case", QUICK, cfg,
        queue=SerialJobQueue(jobs_root), child_executor=ex, skip_prerun_gate=True, **kw,
    )


# ------------------------------------------------------------------ moderator-to-fuel


def test_moderator_to_fuel_ratio_matches_geometry_formula() -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    geo = moderator_to_fuel_ratio(design)
    expected = (1.5**2 - math.pi * 0.50**2) / (math.pi * 0.50**2)
    assert geo["v_mod_to_v_fuel"] == pytest.approx(expected, rel=1e-12)
    assert geo["fuel_positions"] == 4


def test_moderation_optimizer_vary_fuel_radius_default(tmp_path: Path) -> None:
    design = _build_search_core()
    original = copy.deepcopy(design)
    calls: list[dict[str, Any]] = []
    res = _run_mod(
        tmp_path, design,
        ModerationOptimizerConfig(min_value=0.30, max_value=0.62, n_points=9),
        _synthetic(_moderation_k, calls=calls),
    )
    assert res.status == "completed"
    p = res.payload
    validate_moderation_optimizer_result_schema(p)
    assert p["mode"] == "vary_fuel_radius"
    assert len(p["points"]) == 9
    assert design == original
    ratios = [pt["v_mod_to_v_fuel"] for pt in sorted(p["points"], key=lambda x: x["value"])]
    assert ratios == sorted(ratios, reverse=True)
    for pt, call in zip(p["points"], calls, strict=True):
        assert pt["v_mod_to_v_fuel"] == pytest.approx(
            moderator_to_fuel_ratio(call["snapshot"])["v_mod_to_v_fuel"], rel=1e-12
        )
        assert call["snapshot"]["archetype_config"]["pitch_cm"] == original["archetype_config"]["pitch_cm"]
        r_fuel = call["snapshot"]["sub_parts"][0]["geometry"]["outer_radius_cm"]
        assert pt["fuel_radius_cm"] == pytest.approx(r_fuel)
    ranges = p["ranges"]
    assert ranges["peak_optimum_range"]["point_count"] >= 1
    assert ranges["under_moderated_range"] is not None
    assert ranges["over_moderated_range"] is not None
    assert ranges["peak_is_interior"] is True
    peak_ratio = ranges["peak"]["v_mod_to_v_fuel"]
    assert abs(peak_ratio - 2.2) < 0.35
    assert p["optimized_value"] == ranges["peak"]["value"]
    assert p["precomputed_tables_used"] is False
    assert res.optimized_design is not None
    assert current_fuel_radius(res.optimized_design) == pytest.approx(p["optimized_value"])
    manifest = json.loads((tmp_path / "jobs" / "mod_case" / "multi_run_manifest.json").read_text())
    assert manifest["job_kind"] == "sweep"
    assert len(manifest["child_run_ids"]) == 9
    assert p["accuracy_tier"] == "screening"
    assert len(p["child_accuracy_tiers"]) == 9


def test_moderation_optimizer_vary_pitch(tmp_path: Path) -> None:
    design = _build_search_core()
    res = _run_mod(
        tmp_path, design,
        ModerationOptimizerConfig(mode="vary_pitch", values=(1.25, 1.4, 1.55, 1.7, 1.9, 2.1)),
        _synthetic(_moderation_k),
    )
    p = res.payload
    validate_moderation_optimizer_result_schema(p)
    assert p["mode"] == "vary_pitch" and p["varied_parameter"] == "pitch_cm"
    for pt in p["points"]:
        assert pt["pitch_cm"] == pytest.approx(pt["value"])
        assert pt["fuel_radius_cm"] == pytest.approx(0.50)
    ratios = [pt["v_mod_to_v_fuel"] for pt in p["points"]]
    assert ratios == sorted(ratios)


def test_moderation_optimizer_rejects_clearance_violation(tmp_path: Path) -> None:
    design = _build_search_core()
    with pytest.raises(OptimizerInputError) as exc:
        _run_mod(
            tmp_path, design,
            ModerationOptimizerConfig(values=(0.5, 0.8)),
            _synthetic(_moderation_k),
        )
    assert exc.value.code == "pin_clearance_violation"


def test_fuel_radius_change_preserves_clad_and_gap_thickness() -> None:
    design = _build_search_core()
    parts = design["sub_parts"]
    pellet = copy.deepcopy(parts[0])
    pellet["component_id"] = "pellet"
    clad = copy.deepcopy(parts[1])
    clad["geometry"] = {"inner_radius_cm": 0.52, "outer_radius_cm": 0.60}
    pin = {
        "component_id": "pin.nested",
        "name": "nested fuel pin",
        "kind": "pin",
        "shape": "circular",
        "geometry": {"outer_radius_cm": 0.60},
        "origin": "user_defined",
        "children": ["pellet", "pin.clad"],
    }
    clad["component_id"] = "pin.clad"
    design["sub_parts"] = [pellet, clad, pin]
    n = 16
    design["archetype_config"]["map"] = [["pin.nested"] * n for _ in range(n)]
    set_fuel_radius(design, 0.45)
    by_id = {p["component_id"]: p for p in design["sub_parts"]}
    assert by_id["pellet"]["geometry"]["outer_radius_cm"] == pytest.approx(0.45)
    g = by_id["pin.clad"]["geometry"]
    assert g["inner_radius_cm"] == pytest.approx(0.47)
    assert g["outer_radius_cm"] == pytest.approx(0.55)
    assert g["inner_radius_cm"] - 0.45 == pytest.approx(0.02)
    assert g["outer_radius_cm"] - g["inner_radius_cm"] == pytest.approx(0.08)
    geo = moderator_to_fuel_ratio(design)
    expected = (1.5**2 - math.pi * 0.55**2) / (math.pi * 0.45**2)
    assert geo["v_mod_to_v_fuel"] == pytest.approx(expected, rel=1e-12)


def test_moderation_optimizer_cancellation_writes_no_stale_optimum(tmp_path: Path) -> None:
    design = _build_search_core()
    original = copy.deepcopy(design)
    state = {"cancel": False}
    calls: list[dict[str, Any]] = []

    def on_eval(n: int) -> None:
        if n >= 3:
            state["cancel"] = True

    res = _run_mod(
        tmp_path, design,
        ModerationOptimizerConfig(min_value=0.3, max_value=0.6, n_points=7),
        _synthetic(_moderation_k, on_eval=on_eval, calls=calls),
        is_canceled=lambda: state["cancel"],
    )
    assert res.status == "failed"
    assert res.payload["canceled"] is True
    assert res.payload["reason"] == "canceled_by_user"
    assert res.payload["stale_value_written"] is False
    assert "optimized_value" not in res.payload
    assert "ranges" not in res.payload
    assert res.optimized_design is None and res.optimized_value is None
    assert design == original
    assert not (tmp_path / "jobs" / "mod_case" / "moderation_optimizer_result.json").exists()
    assert res.result_path is not None and res.result_path.name == "moderation_optimizer_pass_record.json"


def test_moderation_cancel_event_before_start_creates_nothing(tmp_path: Path) -> None:
    design = _build_search_core()
    ev = threading.Event()
    ev.set()
    res = _run_mod(
        tmp_path, design, ModerationOptimizerConfig(values=(0.4, 0.5)),
        _synthetic(_moderation_k), cancel_event=ev,
    )
    assert res.status == "failed" and res.result_path is None
    assert res.child_run_ids == ()


# ------------------------------------------------------------------ reflector sizing


def test_reflector_optimizer_caps_at_double_effective_optimum(tmp_path: Path) -> None:
    design = _build_search_core()
    original = copy.deepcopy(design)
    calls: list[dict[str, Any]] = []
    res = _run_refl(
        tmp_path, design, ReflectorOptimizerConfig(thickness_step_cm=1.0),
        _synthetic(_reflector_k, calls=calls),
    )
    p = res.payload
    validate_reflector_optimizer_result_schema(p)
    assert res.status == "completed", p
    m = p["markers"]
    assert p["points"][0]["thickness_cm"] == 0.0
    assert p["points"][0]["reflector_voided"] is True
    assert calls[0]["voided"] == ("water_reflector",)
    opt = m["effective_optimum_cm"]
    assert m["cap_thickness_cm"] == pytest.approx(2.0 * opt)
    assert m["zero_thickness_cm"] == 0.0
    assert max(pt["thickness_cm"] for pt in p["points"]) <= m["cap_thickness_cm"] + 1e-12
    assert p["evaluated_thickness_max_cm"] == pytest.approx(m["cap_thickness_cm"])
    w_asym = m["asymptotic_worth_dk"]
    knee_pt = next(pt for pt in p["points"] if pt["thickness_cm"] == opt)
    assert knee_pt["reflector_worth_dk"] >= 0.95 * w_asym
    earlier = [pt for pt in p["points"] if 0.0 < pt["thickness_cm"] < opt]
    assert all(pt["reflector_worth_dk"] < 0.95 * w_asym for pt in earlier)
    # Analytic check for W(t) = 0.12 (1 - exp(-t/3)): 95% worth at t = -3 ln(0.05) ~ 8.99 cm.
    assert 8.0 <= opt <= 10.0
    assert design == original
    assert res.optimized_thickness_cm == pytest.approx(opt)
    outer_layers_contiguous = res.optimized_design["radial_stack"]["layers"][0]
    assert outer_layers_contiguous["outer_radius_cm"] - outer_layers_contiguous["inner_radius_cm"] == pytest.approx(opt)
    assert p["accuracy_tier"] == "screening"


def test_reflector_optimizer_knee_fraction_configurable(tmp_path: Path) -> None:
    design = _build_search_core()
    res = _run_refl(
        tmp_path, design,
        ReflectorOptimizerConfig(thickness_step_cm=1.0, knee_worth_fraction=0.90),
        _synthetic(_reflector_k),
    )
    assert res.status == "completed"
    assert res.payload["knee_worth_fraction"] == pytest.approx(0.90)
    # 90% worth at t = -3 ln(0.10) ~ 6.9 cm.
    assert 6.0 <= res.payload["markers"]["effective_optimum_cm"] <= 7.0


def test_reflector_optimizer_outer_layers_shift_with_thickness(tmp_path: Path) -> None:
    design = _build_search_core()
    stack = design["radial_stack"]
    refl_outer = stack["layers"][0]["outer_radius_cm"]
    stack["layers"].append(
        {
            "layer_id": "barrel",
            "role": "core_barrel",
            "inner_radius_cm": refl_outer,
            "outer_radius_cm": refl_outer + 2.0,
            "material_id": "clad.zircaloy_2",
        }
    )
    calls: list[dict[str, Any]] = []
    res = _run_refl(
        tmp_path, design, ReflectorOptimizerConfig(thickness_step_cm=1.5),
        _synthetic(_reflector_k, calls=calls),
    )
    assert res.status == "completed"
    for call in calls:
        layers = call["snapshot"]["radial_stack"]["layers"]
        assert layers[1]["inner_radius_cm"] == pytest.approx(layers[0]["outer_radius_cm"])
        assert layers[1]["outer_radius_cm"] - layers[1]["inner_radius_cm"] == pytest.approx(2.0)


def test_reflector_optimizer_cancellation_writes_no_stale_value(tmp_path: Path) -> None:
    design = _build_search_core()
    original = copy.deepcopy(design)
    state = {"cancel": False}
    calls: list[dict[str, Any]] = []

    def on_eval(n: int) -> None:
        if n >= 4:
            state["cancel"] = True

    res = _run_refl(
        tmp_path, design, ReflectorOptimizerConfig(thickness_step_cm=1.0),
        _synthetic(_reflector_k, on_eval=on_eval, calls=calls),
        is_canceled=lambda: state["cancel"],
    )
    assert res.status == "failed"
    assert res.payload["canceled"] is True and res.payload["stale_value_written"] is False
    assert "markers" not in res.payload and "optimized_thickness_cm" not in res.payload
    assert res.optimized_design is None
    assert design == original
    assert not (tmp_path / "jobs" / "refl_case" / "reflector_optimizer_result.json").exists()


# ------------------------------------------------------------------ sensitivity sweeps


def _pitch_k(snap: dict[str, Any], _cfg: EigenvalueRunConfig) -> float:
    return 0.8 + 0.1 * float(snap["archetype_config"]["pitch_cm"])


def test_sensitivity_sweep_arbitrary_numeric_dot_path(tmp_path: Path) -> None:
    design = _build_search_core()
    original = copy.deepcopy(design)
    calls: list[dict[str, Any]] = []
    res = _run_sweep(
        tmp_path, design,
        SensitivitySweepConfig(
            parameter="archetype_config.cylindrical_clip.radius_cm",
            min_value=16.0, max_value=17.0, n_points=5,
        ),
        _synthetic(lambda s, c: 1.0 + 0.001 * s["archetype_config"]["cylindrical_clip"]["radius_cm"], calls=calls),
    )
    p = res.payload
    validate_sensitivity_sweep_result_schema(p)
    assert res.status == "completed"
    assert p["parameter"]["path"] == "archetype_config.cylindrical_clip.radius_cm"
    assert [pt["value"] for pt in p["points"]] == pytest.approx([16.0, 16.25, 16.5, 16.75, 17.0])
    for pt, call in zip(p["points"], calls, strict=True):
        assert get_path_value(call["snapshot"], "archetype_config.cylindrical_clip.radius_cm") == pt["value"]
    assert p["warnings"] == []
    assert design == original
    assert p["accuracy_tier"] == "screening" and len(p["child_accuracy_tiers"]) == 5
    manifest = json.loads((tmp_path / "jobs" / "sweep_case" / "multi_run_manifest.json").read_text())
    assert manifest["job_kind"] == "sweep"
    assert res.child_run_ids == tuple(manifest["child_run_ids"])


def test_sensitivity_sweep_component_selector_and_shortcuts(tmp_path: Path) -> None:
    design = _build_search_core()
    res = _run_sweep(
        tmp_path, design,
        SensitivitySweepConfig(
            parameter="sub_parts[component_id=pin.fuel].geometry.outer_radius_cm", values=(0.45, 0.5)
        ),
        _synthetic(lambda s, c: 1.0),
    )
    assert res.status == "completed"
    res2 = _run_sweep(
        tmp_path / "b", design,
        SensitivitySweepConfig(parameter=ParameterRef(shortcut="boron_ppm"), values=(0.0, 500.0, 1000.0)),
        _synthetic(lambda s, c: 1.0 - 1e-4 * float(c.soluble_boron_ppm or 0.0)),
    )
    assert [pt["k_eff"] for pt in res2.payload["points"]] == pytest.approx([1.0, 0.95, 0.9])
    calls: list[dict[str, Any]] = []
    res3 = _run_sweep(
        tmp_path / "c", design,
        SensitivitySweepConfig(
            parameter=ParameterRef(shortcut="temperature_K", material_ids=("coolant.h2o",)),
            values=(300.0, 560.0),
        ),
        _synthetic(lambda s, c: 1.0, calls=calls),
    )
    assert res3.status == "completed"
    assert calls[1]["temps"] == {"coolant.h2o": 560.0}
    res4 = _run_sweep(
        tmp_path / "d", design,
        SensitivitySweepConfig(parameter="reflector_thickness_cm", values=(0.0, 5.0, 15.0)),
        _synthetic(_reflector_k),
    )
    ks = [pt["k_eff"] for pt in res4.payload["points"]]
    assert ks == sorted(ks)


def test_sensitivity_sweep_rejects_non_numeric_path(tmp_path: Path) -> None:
    design = _build_search_core()
    with pytest.raises(OptimizerInputError) as exc:
        _run_sweep(
            tmp_path, design,
            SensitivitySweepConfig(parameter="archetype_config.coolant_material_id", values=(1.0, 2.0)),
            _synthetic(_pitch_k),
        )
    assert exc.value.code == "parameter_not_numeric"


def test_sensitivity_sweep_soft_cap_25(tmp_path: Path) -> None:
    design = _build_search_core()
    ok = _run_sweep(
        tmp_path / "ok", design,
        SensitivitySweepConfig(parameter="pitch_cm", min_value=1.3, max_value=2.0, n_points=25),
        _synthetic(_pitch_k),
    )
    assert ok.status == "completed" and ok.payload["warnings"] == []
    assert ok.payload["point_count"] == 25

    calls: list[dict[str, Any]] = []
    rejected = _run_sweep(
        tmp_path / "rej", design,
        SensitivitySweepConfig(parameter="pitch_cm", min_value=1.3, max_value=2.0, n_points=26),
        _synthetic(_pitch_k, calls=calls),
    )
    assert rejected.status == "rejected"
    assert calls == []
    w = rejected.payload["warnings"][0]
    assert w["code"] == "SWEEP_SOFT_CAP_EXCEEDED" and w["point_count"] == 26 and w["soft_cap"] == 25

    allowed = _run_sweep(
        tmp_path / "allow", design,
        SensitivitySweepConfig(
            parameter="pitch_cm", min_value=1.3, max_value=2.0, n_points=26, allow_above_soft_cap=True
        ),
        _synthetic(_pitch_k),
    )
    assert allowed.status == "completed"
    assert allowed.payload["point_count"] == 26
    assert allowed.payload["warnings"][0]["code"] == "SWEEP_SOFT_CAP_EXCEEDED"


def test_sensitivity_sweep_cancellation_writes_no_result(tmp_path: Path) -> None:
    design = _build_search_core()
    original = copy.deepcopy(design)
    state = {"cancel": False}
    calls: list[dict[str, Any]] = []

    def on_eval(n: int) -> None:
        if n >= 2:
            state["cancel"] = True

    res = _run_sweep(
        tmp_path, design,
        SensitivitySweepConfig(parameter="pitch_cm", values=(1.3, 1.5, 1.7, 1.9)),
        _synthetic(_pitch_k, on_eval=on_eval, calls=calls),
        is_canceled=lambda: state["cancel"],
    )
    assert res.status == "failed" and res.payload["canceled"] is True
    assert res.payload["stale_value_written"] is False
    assert "max_k_eff_point" not in res.payload
    assert design == original
    assert not (tmp_path / "jobs" / "sweep_case" / "sensitivity_sweep_result.json").exists()


# ------------------------------------------------------------------ optimizer toggles


def _toggle_runner(tmp_path: Path, calls: list[int], cancel: dict[str, bool] | None = None, run_calls: list[dict[str, Any]] | None = None) -> Any:
    def runner(design: dict[str, Any]) -> Any:
        calls.append(1)
        state = cancel or {"cancel": False}

        def on_eval(n: int) -> None:
            if cancel is not None and n >= 2:
                state["cancel"] = True

        jobs_root = tmp_path / f"toggle_jobs_{len(calls)}"
        return run_moderator_to_fuel_optimizer(
            design, jobs_root, "toggle_mod", QUICK,
            ModerationOptimizerConfig(min_value=0.30, max_value=0.62, n_points=9),
            queue=SerialJobQueue(jobs_root),
            child_executor=_synthetic(_moderation_k, on_eval=on_eval, calls=run_calls),
            skip_prerun_gate=True,
            is_canceled=lambda: state["cancel"],
        )

    return runner


def test_toggle_enabled_updates_on_upstream_change_disabled_does_not(tmp_path: Path) -> None:
    design = _build_search_core()
    ctl = OptimizerToggleController()
    ctl.register("moderation_ratio", "fuel_radius_cm", enabled=True)
    calls: list[int] = []
    runner = _toggle_runner(tmp_path, calls)

    first = ctl.update("moderation_ratio", design, runner)
    assert first.action == "updated"
    assert len(calls) == 1
    optimized = first.assigned_value_after
    assert optimized is not None and optimized != pytest.approx(0.50)
    assert current_fuel_radius(design) == pytest.approx(0.50)
    design_opt = first.design

    again = ctl.update("moderation_ratio", design_opt, runner)
    assert again.action == "unchanged_inputs" and len(calls) == 1

    changed = copy.deepcopy(design_opt)
    changed["sub_parts"][0]["enrichment_wt_pct"] = 3.0
    third = ctl.update("moderation_ratio", changed, runner)
    assert third.action == "updated" and len(calls) == 2

    ctl.set_enabled("moderation_ratio", False)
    manual = copy.deepcopy(third.design)
    manual["sub_parts"][0]["enrichment_wt_pct"] = 5.0
    manual_before = current_fuel_radius(manual)
    fourth = ctl.update("moderation_ratio", manual, runner)
    assert fourth.action == "disabled_manual_value_kept"
    assert len(calls) == 2
    assert fourth.assigned_value_after == pytest.approx(manual_before)
    assert fourth.design == manual


def test_toggle_canceled_pass_marks_failed_and_keeps_previous_value(tmp_path: Path) -> None:
    design = _build_search_core()
    ctl = OptimizerToggleController()
    ctl.register("moderation_ratio", "fuel_radius_cm", enabled=True)
    calls: list[int] = []
    run_calls: list[dict[str, Any]] = []
    cancel = {"cancel": False}
    out = ctl.update("moderation_ratio", design, _toggle_runner(tmp_path, calls, cancel, run_calls))
    assert out.action == "pass_failed_value_kept"
    assert out.pass_status == "failed"
    assert out.optimizer_result.status == "failed"
    assert out.assigned_value_after == pytest.approx(0.50)
    assert current_fuel_radius(out.design) == pytest.approx(0.50)
    assert ctl.state("moderation_ratio").last_pass_status == "failed"
    assert ctl.state("moderation_ratio").last_fingerprint is None


def test_toggle_reflector_assignment(tmp_path: Path) -> None:
    design = _build_search_core()
    ctl = OptimizerToggleController()
    ctl.register("reflector_thickness", "reflector_thickness_cm", enabled=True)

    def runner(d: dict[str, Any]) -> Any:
        jobs_root = tmp_path / "toggle_refl"
        return run_reflector_sizing_optimizer(
            d, jobs_root, "toggle_refl", QUICK, ReflectorOptimizerConfig(thickness_step_cm=1.0),
            queue=SerialJobQueue(jobs_root), child_executor=_synthetic(_reflector_k),
            skip_prerun_gate=True,
        )

    out = ctl.update("reflector_thickness", design, runner)
    assert out.action == "updated"
    assert out.assigned_value_before == pytest.approx(15.0)
    assert out.assigned_value_after == pytest.approx(out.optimizer_result.optimized_thickness_cm)


# ------------------------------------------------------------------ live OpenMC 0.16.0


LIVE = EigenvalueRunConfig(
    batches=20, inactive=6, particles=800, seed=5, preset="quick", accuracy_tier="screening", threads=12
)


def _live_core() -> dict[str, Any]:
    design, _ = _build_compact_bwr_core_with_reflector()
    n = 6
    design["archetype_config"]["map"] = [["pin.fuel"] * n for _ in range(n)]
    r_clip = 6.4
    design["archetype_config"]["cylindrical_clip"]["radius_cm"] = r_clip
    design["archetype_config"]["height_cm"] = 30.0
    design["radial_stack"]["core_outer_radius_cm"] = r_clip
    design["radial_stack"]["layers"][0]["inner_radius_cm"] = r_clip
    design["radial_stack"]["layers"][0]["outer_radius_cm"] = r_clip + 4.0
    return design


def _assert_live(jobs_root: Path, parent: str, child_ids: list[str], payload: dict[str, Any]) -> None:
    import openmc

    assert openmc.__version__ == "0.16.0"
    for rid in child_ids:
        assert list((jobs_root / rid / "openmc_xml").glob("statepoint.*.h5")), rid
    manifest = json.loads((jobs_root / parent / "multi_run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["job_kind"] == "sweep"
    assert payload["accuracy_tier"] in ("screening", "verification")
    assert len(payload["child_accuracy_tiers"]) == len(child_ids)


def test_live_openmc_moderator_to_fuel_optimizer(tmp_path: Path) -> None:
    design = _live_core()
    jobs_root = tmp_path / "jobs"
    res = run_moderator_to_fuel_optimizer(
        design, jobs_root, "live_moderation", LIVE,
        ModerationOptimizerConfig(mode="vary_pitch", values=(1.25, 1.5, 1.8, 2.1, 2.4)),
        queue=SerialJobQueue(jobs_root),
    )
    p = json.loads(res.result_path.read_text(encoding="utf-8"))
    validate_moderation_optimizer_result_schema(p)
    _assert_live(jobs_root, "live_moderation", p["child_run_ids"], p)
    print("LIVE_MODERATION", json.dumps({
        "points": [(pt["value"], pt["v_mod_to_v_fuel"], pt["k_eff"], pt["sigma_k"]) for pt in p["points"]],
        "ranges": p["ranges"],
        "accuracy_tier": p["accuracy_tier"],
    }))
    assert res.status == "completed"
    ratios = [pt["v_mod_to_v_fuel"] for pt in p["points"]]
    assert ratios == sorted(ratios) and len(set(ratios)) == 5


def test_live_openmc_reflector_sizing_optimizer(tmp_path: Path) -> None:
    design = _live_core()
    jobs_root = tmp_path / "jobs"
    res = run_reflector_sizing_optimizer(
        design, jobs_root, "live_reflector", LIVE,
        ReflectorOptimizerConfig(thickness_step_cm=2.0),
        queue=SerialJobQueue(jobs_root),
    )
    p = json.loads(res.result_path.read_text(encoding="utf-8"))
    validate_reflector_optimizer_result_schema(p)
    _assert_live(jobs_root, "live_reflector", p["child_run_ids"], p)
    print("LIVE_REFLECTOR", json.dumps({
        "status": p["status"],
        "stop_reason": p["stop_reason"],
        "points": [(pt["thickness_cm"], pt["k_eff"], pt["sigma_k"], pt["reflector_worth_dk"]) for pt in p["points"]],
        "markers": p["markers"],
        "accuracy_tier": p["accuracy_tier"],
    }))
    assert p["points"][0]["thickness_cm"] == 0.0
    if res.status == "completed":
        m = p["markers"]
        assert m["cap_thickness_cm"] == pytest.approx(2.0 * m["effective_optimum_cm"])
        assert max(pt["thickness_cm"] for pt in p["points"]) <= m["cap_thickness_cm"] + 1e-9


def test_live_openmc_sensitivity_sweep(tmp_path: Path) -> None:
    design = _live_core()
    jobs_root = tmp_path / "jobs"
    res = run_sensitivity_sweep(
        design, jobs_root, "live_sweep", LIVE,
        SensitivitySweepConfig(parameter="enrichment_wt_pct", values=(2.0, 3.0, 4.5, 6.0)),
        queue=SerialJobQueue(jobs_root),
    )
    p = json.loads(res.result_path.read_text(encoding="utf-8"))
    validate_sensitivity_sweep_result_schema(p)
    _assert_live(jobs_root, "live_sweep", p["child_run_ids"], p)
    print("LIVE_SWEEP", json.dumps({
        "points": [(pt["value"], pt["k_eff"], pt["sigma_k"]) for pt in p["points"]],
        "accuracy_tier": p["accuracy_tier"],
    }))
    ks = [pt["k_eff"] for pt in p["points"]]
    assert ks[-1] > ks[0]
