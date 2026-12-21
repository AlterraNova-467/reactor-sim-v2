"""Tests for M3-T17: criticality search over enrichment, rod position, drum angle, core size, boron."""

from __future__ import annotations

import copy
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from physics.geometry.control import (
    ControlElementPlacement,
    ControlSystem,
    ControlType,
    InsertionDirection,
    ReferenceControlState,
)
from physics.neutronics.coefficients import ControlBankSpec
from physics.neutronics.runner import EigenvalueRunConfig, EigenvalueRunResult
from physics.optimizers import (
    CriticalitySearchConfig,
    CriticalitySearchInputError,
    SearchParameterSpec,
    convergence_tolerance,
    run_criticality_search,
    validate_criticality_search_result_schema,
)
from physics.tests.test_reactivity_coefficients import _build_compact_bwr_core_with_reflector
from physics.worker.job_folder import JobFolder
from physics.worker.queue import SerialJobQueue


def _build_search_core() -> dict[str, Any]:
    """Larger full-3D water-reflected UO2 pin lattice used for live criticality searches."""
    design, _banks = _build_compact_bwr_core_with_reflector()
    n = 16
    design["archetype_config"]["map"] = [["pin.fuel"] * n for _ in range(n)]
    r_clip = 17.0
    design["archetype_config"]["cylindrical_clip"]["radius_cm"] = r_clip
    design["archetype_config"]["height_cm"] = 100.0
    design["radial_stack"]["core_outer_radius_cm"] = r_clip
    design["radial_stack"]["layers"][0]["inner_radius_cm"] = r_clip
    design["radial_stack"]["layers"][0]["outer_radius_cm"] = r_clip + 15.0
    return design


QUICK = EigenvalueRunConfig(batches=6, inactive=2, particles=60, seed=7, preset="quick")


def _top_entry_rod_bank() -> ControlBankSpec:
    return ControlBankSpec(
        bank_id="top_rod_bank",
        control_system=ControlSystem(
            control_id="top_rod_bank",
            control_type=ControlType.ROD_CLUSTER,
            component_ids=("ctrl.bwr_blade",),
            reference_state=ReferenceControlState.ARO,
            placements=(
                ControlElementPlacement(
                    component_id="ctrl.bwr_blade",
                    x_cm=0.0,
                    y_cm=0.0,
                    z_bottom_cm=-20.0,
                    z_top_cm=20.0,
                    insertion_fraction=0.0,
                    blade_span_cm=1.0,
                    blade_thickness_cm=0.3,
                ),
            ),
            core_z_bottom_cm=-20.0,
            core_z_top_cm=20.0,
            insertion_direction=InsertionDirection.TOP_ENTRY,
        ),
    )


def _drum_bank() -> ControlBankSpec:
    return ControlBankSpec(
        bank_id="drum_bank",
        control_system=ControlSystem(
            control_id="drum_bank",
            control_type=ControlType.ROTATING_DRUM,
            component_ids=("ctrl.bwr_blade",),
            reference_state=ReferenceControlState.ARO,
            placements=(
                ControlElementPlacement(
                    component_id="ctrl.bwr_blade",
                    x_cm=2.6,
                    y_cm=0.0,
                    z_bottom_cm=-20.0,
                    z_top_cm=20.0,
                    insertion_fraction=0.0,
                    drum_angle_deg=0.0,
                    absorber_arc_deg=120.0,
                ),
            ),
            core_z_bottom_cm=-20.0,
            core_z_top_cm=20.0,
        ),
    )


def _read_point(snap: dict[str, Any], cfg: EigenvalueRunConfig) -> dict[str, float]:
    parts = snap["hierarchy"]["sub_parts"] if "hierarchy" in snap else snap["sub_parts"]
    point: dict[str, float] = {}
    for p in parts:
        if p.get("enrichment_wt_pct") is not None:
            point["enrichment"] = float(p["enrichment_wt_pct"])
    cfg_a = snap["archetype_config"]
    point["core_size:active_height_cm"] = float(cfg_a["height_cm"])
    if "cylindrical_clip" in cfg_a:
        point["core_size:clip_radius_cm"] = float(cfg_a["cylindrical_clip"]["radius_cm"])
    point["core_size:radial_scale"] = float(cfg_a["pitch_cm"]) / 1.5
    if cfg.soluble_boron_ppm is not None:
        point["boron_concentration"] = float(cfg.soluble_boron_ppm)
    for sys_obj in cfg.control_systems or ():
        pl = sys_obj.placements[0]
        if sys_obj.control_type == ControlType.ROTATING_DRUM:
            point["drum_angle"] = float(pl.drum_angle_deg or 0.0)
        else:
            point["rod_position"] = float(pl.insertion_fraction)
            point["_rod_direction"] = sys_obj.insertion_direction
    return point


def _model_k(point: dict[str, float]) -> float:
    """Smooth deterministic stand-in response used only to drive search orchestration tests."""
    k = 1.0
    if "enrichment" in point:
        k += 0.04 * (point["enrichment"] - 4.0)
    if "rod_position" in point:
        k -= 0.08 * point["rod_position"]
    if "drum_angle" in point:
        k -= 0.0005 * point["drum_angle"]
    if "boron_concentration" in point:
        k -= 0.00005 * point["boron_concentration"]
    return k


def _synthetic(
    k_fn: Any,
    sigma: float = 0.0002,
    tier: str = "screening",
    verified: bool = False,
    on_eval: Any = None,
    calls: list[dict[str, Any]] | None = None,
) -> Any:
    def executor(
        snap: dict[str, Any],
        _jobs_root: Path,
        run_id: str,
        cfg: EigenvalueRunConfig,
        folder: JobFolder,
    ) -> tuple[EigenvalueRunResult, dict[str, Any]]:
        point = _read_point(snap, cfg)
        if calls is not None:
            calls.append({"run_id": run_id, "point": point, "snapshot": copy.deepcopy(snap)})
        if on_eval is not None:
            on_eval(len(calls) if calls is not None else 0)
        k_val = float(k_fn(point))
        summary = {
            "run_id": run_id,
            "status": "completed",
            "accuracy_tier": tier,
            "verified": {"value": verified, "reason": "synthetic orchestration test"},
            "keff": {"mean": k_val, "std_dev": sigma},
        }
        folder.result_summary_path.write_text(json.dumps(summary), encoding="utf-8")
        res = EigenvalueRunResult(
            run_id=run_id,
            status="completed",
            job_dir=folder.root,
            accuracy_tier="verification" if tier == "verification" else "screening",
            verified=verified,
            verified_reason="synthetic orchestration test",
            wake_lock_released=True,
            keff_mean=k_val,
            keff_std_dev=sigma,
        )
        return res, summary

    return executor


def _run(
    tmp_path: Path,
    design: dict[str, Any],
    cfg: CriticalitySearchConfig,
    executor: Any,
    parent: str = "search_case",
    **kw: Any,
) -> Any:
    jobs_root = tmp_path / "jobs"
    return run_criticality_search(
        design,
        jobs_root,
        parent,
        QUICK,
        cfg,
        queue=SerialJobQueue(jobs_root),
        child_executor=executor,
        skip_prerun_gate=True,
        **kw,
    )


def test_convergence_tolerance_exact_formula() -> None:
    assert convergence_tolerance(0.0002) == 0.001  # 2 sigma = 0.0004 < 0.001
    assert convergence_tolerance(0.0005) == 0.001  # boundary: 2 sigma = 0.001
    assert convergence_tolerance(0.0015) == pytest.approx(0.003)  # 2 sigma > 0.001
    assert convergence_tolerance(0.0) == 0.001


def test_single_enrichment_search_wt_pct(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    original = copy.deepcopy(design)
    calls: list[dict[str, Any]] = []
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(SearchParameterSpec("enrichment", 2.0, 8.0),), max_evaluations=30
        ),
        _synthetic(_model_k, calls=calls),
    )
    assert design == original
    assert res.status == "converged" and res.converged
    payload = json.loads(res.result_path.read_text(encoding="utf-8"))
    validate_criticality_search_result_schema(payload)
    assert payload["search_parameters"][0]["unit"] == "wt%"
    assert payload["enrichment_basis"] == "wt%"
    e = payload["converged_values"]["enrichment"]
    assert abs(e - 4.0) < 0.05
    assert abs(payload["converged_k_eff"] - 1.0) <= payload["converged_tolerance"]
    assert payload["accuracy_tier"] == "screening"
    assert len(payload["child_accuracy_tiers"]) == len(payload["child_run_ids"])
    manifest = json.loads(
        (tmp_path / "jobs" / "search_case" / "multi_run_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["job_kind"] == "search"
    assert manifest["child_run_ids"] == payload["child_run_ids"]
    assert res.applied_design is not None
    assert res.applied_design["sub_parts"][0]["enrichment_wt_pct"] == pytest.approx(e)


def test_enrichment_above_twenty_wt_pct_is_not_blocked(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(parameters=(SearchParameterSpec("enrichment", 20.0, 90.0),)),
        _synthetic(lambda p: 1.0 + 0.002 * (p["enrichment"] - 60.0)),
    )
    assert res.converged
    assert res.payload["converged_values"]["enrichment"] == pytest.approx(60.0, abs=0.6)


@pytest.mark.parametrize(
    "direction", [InsertionDirection.TOP_ENTRY, InsertionDirection.BOTTOM_ENTRY]
)
def test_single_rod_position_search_both_entry_directions(
    tmp_path: Path, direction: InsertionDirection
) -> None:
    design, banks = _build_compact_bwr_core_with_reflector()
    if direction == InsertionDirection.TOP_ENTRY:
        bank = _top_entry_rod_bank()
    else:
        bank = banks[0]
        assert bank.direction_label == "bottom_entry"
    calls: list[dict[str, Any]] = []
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(
                SearchParameterSpec("rod_position", 0.0, 1.0, control_banks=(bank,)),
            ),
            base_control_banks=(bank,),
        ),
        _synthetic(lambda p: 1.03 - 0.08 * p["rod_position"], calls=calls),
    )
    assert res.converged
    assert res.payload["converged_values"]["rod_position"] == pytest.approx(0.375, abs=0.02)
    assert all(c["point"]["_rod_direction"] == direction for c in calls)
    assert res.applied_control_systems is not None


def test_single_drum_angle_search(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    drum = _drum_bank()
    calls: list[dict[str, Any]] = []
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(SearchParameterSpec("drum_angle", 0.0, 180.0, control_banks=(drum,)),),
            base_control_banks=(drum,),
        ),
        _synthetic(lambda p: 1.04 - 0.0005 * p["drum_angle"], calls=calls),
    )
    assert res.converged
    assert res.payload["search_parameters"][0]["unit"] == "deg"
    assert res.payload["converged_values"]["drum_angle"] == pytest.approx(80.0, abs=3.0)
    assert all(0.0 <= c["point"]["drum_angle"] <= 180.0 for c in calls)


@pytest.mark.parametrize("mode", ["active_height_cm", "clip_radius_cm", "radial_scale"])
def test_single_core_size_search_modes(tmp_path: Path, mode: str) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    key = f"core_size:{mode}"
    bounds = {
        "active_height_cm": (20.0, 80.0),
        "clip_radius_cm": (2.0, 4.0),
        "radial_scale": (0.8, 1.4),
    }[mode]
    targets = {"active_height_cm": 50.0, "clip_radius_cm": 3.2, "radial_scale": 1.1}
    slope = {"active_height_cm": 0.002, "clip_radius_cm": 0.05, "radial_scale": 0.1}[mode]
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(
                SearchParameterSpec("core_size", bounds[0], bounds[1], core_size_mode=mode),
            )
        ),
        _synthetic(lambda p: 1.0 + slope * (p[key] - targets[mode])),
    )
    assert res.converged, res.payload
    assert res.payload["converged_values"][key] == pytest.approx(targets[mode], rel=0.02)
    assert res.payload["search_parameters"][0]["core_size_mode"] == mode


def test_single_boron_concentration_search(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    calls: list[dict[str, Any]] = []
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(SearchParameterSpec("boron_concentration", 0.0, 4000.0),)
        ),
        _synthetic(lambda p: 1.06 - 0.00005 * p["boron_concentration"], calls=calls),
    )
    assert res.converged
    assert res.payload["search_parameters"][0]["unit"] == "ppm_wt"
    assert res.payload["converged_values"]["boron_concentration"] == pytest.approx(1200.0, abs=25.0)


def test_tolerance_uses_two_sigma_when_larger_than_floor(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    # sigma 0.0015 -> tol 0.003; response slope small so a coarse point already passes 0.003
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(parameters=(SearchParameterSpec("enrichment", 2.0, 6.0),)),
        _synthetic(lambda p: 1.0 + 0.001 * (p["enrichment"] - 4.0), sigma=0.0015),
    )
    assert res.converged
    for h in res.payload["iteration_history"]:
        assert h["tolerance"] == pytest.approx(max(0.001, 2.0 * h["sigma_k"]))
        assert h["tolerance"] == pytest.approx(0.003)
    # With small sigma the floor 0.001 applies
    res2 = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(parameters=(SearchParameterSpec("enrichment", 2.0, 6.0),)),
        _synthetic(lambda p: 1.0 + 0.001 * (p["enrichment"] - 4.0), sigma=0.0001),
        parent="search_case_floor",
    )
    assert all(h["tolerance"] == 0.001 for h in res2.payload["iteration_history"])
    assert abs(res2.payload["converged_k_eff"] - 1.0) <= 0.001


def test_combined_multi_parameter_search(tmp_path: Path) -> None:
    design, banks = _build_compact_bwr_core_with_reflector()
    rod = banks[0]
    drum = _drum_bank()

    def k_fn(p: dict[str, float]) -> float:
        return (
            1.0
            + 0.04 * (p["enrichment"] - 4.5)
            - 0.08 * p["rod_position"]
            - 0.00005 * p["boron_concentration"]
            + 0.002 * (p["core_size:active_height_cm"] - 40.0)
        )

    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(
                SearchParameterSpec("rod_position", 0.0, 1.0, control_banks=(rod,)),
                SearchParameterSpec("boron_concentration", 0.0, 4000.0),
                SearchParameterSpec("enrichment", 3.0, 6.0),
                SearchParameterSpec(
                    "core_size", 30.0, 60.0, core_size_mode="active_height_cm"
                ),
            ),
            base_control_banks=(rod, drum),
            max_evaluations=60,
        ),
        _synthetic(k_fn),
    )
    assert res.converged, res.payload
    assert res.payload["combined_search"] is True
    vals = res.payload["converged_values"]
    assert set(vals) == {
        "rod_position",
        "boron_concentration",
        "enrichment",
        "core_size:active_height_cm",
    }
    assert abs(res.payload["converged_k_eff"] - 1.0) <= res.payload["converged_tolerance"]
    validate_criticality_search_result_schema(res.payload)


def test_combined_saturated_parameter_hands_off_to_next(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()

    # Boron alone (enrichment at its lower bound 3.0 -> k = 1.05 - 5e-5*B) cannot reach 1.0
    # below 4000 ppm? 1.05 - 0.2 = 0.85, so it can. Use enrichment bounds that keep k high.
    def k_fn(p: dict[str, float]) -> float:
        return 1.20 + 0.01 * (p["enrichment"] - 3.0) - 0.00002 * p["boron_concentration"]

    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(
                SearchParameterSpec("enrichment", 3.0, 6.0),
                SearchParameterSpec("boron_concentration", 0.0, 4000.0),
            ),
            max_evaluations=60,
        ),
        _synthetic(k_fn),
    )
    # enrichment saturates at 3.0 (lowest k), boron then solves 1.20 - 2e-5 B = 1 -> B = 10000 > 4000?
    # 1.20 - 0.08 = 1.12 > 1 at 4000 ppm, so both saturate.
    assert not res.converged
    assert res.payload["reason"] == "bounds_saturated"
    assert res.payload["best_achieved"]["parameter_values"]["boron_concentration"] == 4000.0


def test_user_editable_target_k_eff(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(SearchParameterSpec("enrichment", 2.0, 8.0),), target_k_eff=1.02
        ),
        _synthetic(_model_k),
    )
    assert res.converged
    assert res.payload["target_k_eff"] == 1.02
    assert res.payload["converged_values"]["enrichment"] == pytest.approx(4.5, abs=0.05)


@pytest.mark.parametrize(
    ("spec", "code"),
    [
        (SearchParameterSpec("enrichment", 6.0, 2.0), "inverted_or_empty_bounds"),
        (SearchParameterSpec("enrichment", 2.0, 2.0), "inverted_or_empty_bounds"),
        (SearchParameterSpec("enrichment", 0.0, 5.0), "bounds_outside_validity_range"),
        (SearchParameterSpec("enrichment", 2.0, 99.5), "bounds_outside_validity_range"),
        (SearchParameterSpec("enrichment", math.nan, 5.0), "non_finite_bounds"),
        (SearchParameterSpec("rod_position", -0.1, 1.0), "bounds_outside_validity_range"),
        (SearchParameterSpec("rod_position", 0.0, 1.2), "bounds_outside_validity_range"),
        (SearchParameterSpec("drum_angle", 0.0, 181.0), "bounds_outside_validity_range"),
        (SearchParameterSpec("boron_concentration", -1.0, 100.0), "bounds_outside_validity_range"),
        (SearchParameterSpec("boron_concentration", 0.0, 4000.1), "bounds_outside_validity_range"),
        (
            SearchParameterSpec("core_size", 0.0, 50.0, core_size_mode="active_height_cm"),
            "bounds_outside_validity_range",
        ),
        (
            SearchParameterSpec("core_size", 2.0, 6.5, core_size_mode="clip_radius_cm"),
            "bounds_outside_validity_range",
        ),
    ],
)
def test_bounds_validation_rejects_invalid_inputs(
    tmp_path: Path, spec: SearchParameterSpec, code: str
) -> None:
    design, banks = _build_compact_bwr_core_with_reflector()
    if spec.name == "rod_position":
        spec = SearchParameterSpec(spec.name, spec.lower_bound, spec.upper_bound, control_banks=(banks[0],))
    if spec.name == "drum_angle":
        spec = SearchParameterSpec(spec.name, spec.lower_bound, spec.upper_bound, control_banks=(_drum_bank(),))
    with pytest.raises(CriticalitySearchInputError) as exc:
        _run(tmp_path, design, CriticalitySearchConfig(parameters=(spec,)), _synthetic(_model_k))
    assert exc.value.code == code
    assert exc.value.to_dict()["code"] == code
    assert not (tmp_path / "jobs" / "search_case").exists()


def test_duplicate_and_missing_bank_rejected(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    with pytest.raises(CriticalitySearchInputError) as exc:
        _run(
            tmp_path,
            design,
            CriticalitySearchConfig(
                parameters=(
                    SearchParameterSpec("enrichment", 2.0, 5.0),
                    SearchParameterSpec("enrichment", 3.0, 6.0),
                )
            ),
            _synthetic(_model_k),
        )
    assert exc.value.code == "duplicate_parameter"
    with pytest.raises(CriticalitySearchInputError) as exc2:
        _run(
            tmp_path,
            design,
            CriticalitySearchConfig(parameters=(SearchParameterSpec("rod_position", 0.0, 1.0),)),
            _synthetic(_model_k),
        )
    assert exc2.value.code == "missing_control_banks"


def test_not_converged_target_not_bracketed(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(parameters=(SearchParameterSpec("enrichment", 2.0, 3.0),)),
        _synthetic(_model_k),
    )
    assert res.status == "not_converged" and res.converged is False
    assert res.payload["reason"] == "target_not_bracketed"
    assert "converged_values" not in res.payload
    assert res.payload["best_achieved"]["parameter_values"]["enrichment"] == 3.0
    assert len(res.payload["iteration_history"]) == 2
    validate_criticality_search_result_schema(res.payload)


def test_not_converged_iteration_cap_reached(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    # Noisy alternating response so the tolerance is never met.
    counter = {"n": 0}

    def noisy(p: dict[str, float]) -> float:
        counter["n"] += 1
        base = 1.0 + 0.04 * (p["enrichment"] - 4.0)
        return base + (0.01 if counter["n"] % 2 else -0.01)

    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(SearchParameterSpec("enrichment", 2.0, 8.0),), max_evaluations=5
        ),
        _synthetic(noisy, sigma=0.0002),
    )
    assert res.status == "not_converged" and not res.converged
    assert res.payload["reason"] == "iteration_cap_reached"
    assert res.payload["evaluations_used"] == 5
    assert "best_achieved" in res.payload
    assert "converged_values" not in res.payload
    validate_criticality_search_result_schema(res.payload)


def test_noisy_response_never_leaves_bounds(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    calls: list[dict[str, Any]] = []
    counter = {"n": 0}

    def noisy(p: dict[str, float]) -> float:
        counter["n"] += 1
        return 1.0 + 0.04 * (p["enrichment"] - 4.0) + (0.0004 if counter["n"] % 2 else -0.0004)

    _run(
        tmp_path,
        design,
        CriticalitySearchConfig(
            parameters=(SearchParameterSpec("enrichment", 2.0, 8.0),), max_evaluations=25
        ),
        _synthetic(noisy, calls=calls),
    )
    assert calls
    assert all(2.0 <= c["point"]["enrichment"] <= 8.0 for c in calls)


def test_cancellation_mid_search_marks_failed_without_stale_values(tmp_path: Path) -> None:
    design, _ = _build_compact_bwr_core_with_reflector()
    original = copy.deepcopy(design)
    state = {"cancel": False}
    calls: list[dict[str, Any]] = []

    def on_eval(n: int) -> None:
        if n >= 3:
            state["cancel"] = True

    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(parameters=(SearchParameterSpec("enrichment", 2.0, 8.0),)),
        _synthetic(lambda p: 1.0 + 0.04 * (p["enrichment"] - 4.37), on_eval=on_eval, calls=calls),
        is_canceled=lambda: state["cancel"],
    )
    assert res.status == "failed"
    assert res.converged is False
    assert res.payload["canceled"] is True
    assert res.payload["reason"] == "canceled_by_user"
    assert "converged_values" not in res.payload
    assert "best_achieved" not in res.payload
    assert res.applied_design is None
    assert design == original
    parent_dir = tmp_path / "jobs" / "search_case"
    assert not (parent_dir / "criticality_search_result.json").exists()
    assert res.result_path is not None and res.result_path.name == "criticality_search_pass_record.json"
    record = json.loads(res.result_path.read_text(encoding="utf-8"))
    assert record["status"] == "failed" and record["stale_value_written"] is False
    assert "converged_values" not in record


def test_cancel_event_before_start_writes_nothing(tmp_path: Path) -> None:
    import threading

    design, _ = _build_compact_bwr_core_with_reflector()
    ev = threading.Event()
    ev.set()
    res = _run(
        tmp_path,
        design,
        CriticalitySearchConfig(parameters=(SearchParameterSpec("enrichment", 2.0, 8.0),)),
        _synthetic(_model_k),
        cancel_event=ev,
    )
    assert res.status == "failed" and res.payload["reason"] == "canceled_by_user"
    assert res.result_path is None
    assert res.child_run_ids == ()
    assert not (tmp_path / "jobs" / "search_case").exists()


def test_live_openmc_criticality_search_enrichment_via_serial_job_queue(tmp_path: Path) -> None:
    """Live OpenMC 0.16.0 enrichment criticality search through SerialJobQueue."""
    import openmc

    assert openmc.__version__ == "0.16.0"
    design = _build_search_core()
    jobs_root = tmp_path / "jobs"
    queue = SerialJobQueue(jobs_root)
    base_cfg = EigenvalueRunConfig(
        batches=30, inactive=10, particles=3000, seed=11, preset="quick", accuracy_tier="screening", threads=12
    )
    res = run_criticality_search(
        design,
        jobs_root,
        "live_enrichment_search",
        base_cfg,
        CriticalitySearchConfig(
            parameters=(SearchParameterSpec("enrichment", 1.0, 20.0),), max_evaluations=16
        ),
        queue=queue,
    )
    payload = json.loads(res.result_path.read_text(encoding="utf-8"))
    validate_criticality_search_result_schema(payload)
    for rid in payload["child_run_ids"]:
        assert list((jobs_root / rid / "openmc_xml").glob("statepoint.*.h5")), rid
    manifest = json.loads(
        (jobs_root / "live_enrichment_search" / "multi_run_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["job_kind"] == "search"
    assert payload["accuracy_tier"] in ("screening", "verification")
    assert len(payload["child_accuracy_tiers"]) == len(payload["child_run_ids"])
    print("LIVE_ENRICHMENT_SEARCH", json.dumps({
        "status": payload["status"],
        "reason": payload["reason"],
        "best": payload["best_achieved"],
        "converged_values": payload.get("converged_values"),
        "evaluations": payload["evaluations_used"],
        "accuracy_tier": payload["accuracy_tier"],
        "history": [(h["parameter_values"], h["k_eff"], h["sigma_k"], h["tolerance"]) for h in payload["iteration_history"]],
    }))
    assert payload["status"] == "converged", payload
    assert abs(payload["converged_k_eff"] - 1.0) <= payload["converged_tolerance"]


def test_live_openmc_boron_changes_executed_materials(tmp_path: Path) -> None:
    """Live OpenMC boron evaluation writes B10/B11 into coolant materials.xml."""
    design, _ = _build_compact_bwr_core_with_reflector()
    jobs_root = tmp_path / "jobs"
    res = run_criticality_search(
        design,
        jobs_root,
        "live_boron_bounds",
        EigenvalueRunConfig(
            batches=6, inactive=2, particles=200, seed=3, preset="quick", accuracy_tier="screening", threads=4
        ),
        CriticalitySearchConfig(
            parameters=(SearchParameterSpec("boron_concentration", 0.0, 4000.0),), max_evaluations=2
        ),
        queue=SerialJobQueue(jobs_root),
    )
    rid = res.payload["child_run_ids"][1]
    root = ET.parse(jobs_root / rid / "openmc_xml" / "materials.xml").getroot()
    boron_mats = [
        m.attrib.get("name")
        for m in root.iter("material")
        if any(n.attrib.get("name", "").startswith("B1") for n in m.iter("nuclide"))
    ]
    assert "coolant.h2o" in boron_mats
    print("LIVE_BORON_BOUNDS", json.dumps([
        (h["parameter_values"], h["k_eff"], h["sigma_k"]) for h in res.payload["iteration_history"]
    ]))
