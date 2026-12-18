"""Tests for M3-T15: all six reactivity coefficients by exact paired OpenMC runs."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest
from CoolProp.CoolProp import PropsSI

from physics.geometry.control import (
    ControlElementPlacement,
    ControlSystem,
    ControlType,
    InsertionDirection,
    ReferenceControlState,
)
from physics.neutronics.coefficients import (
    ALL_COEFFICIENTS,
    CoefficientSuiteConfig,
    ControlBankSpec,
    compute_paired_reactivity,
    compute_shutdown_margin_metrics,
    default_checkbox_state_for_preset,
    run_reactivity_coefficients_suite,
    set_control_system_insertion,
    validate_coefficients_result_schema,
)
from physics.neutronics.model_builder import build_full_core_openmc_model
from physics.neutronics.runner import EigenvalueRunConfig, EigenvalueRunResult
from physics.worker.job_folder import JobFolder
from physics.worker.queue import SerialJobQueue

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"


def _load_ap1000() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))


def _build_compact_bwr_core_with_reflector() -> tuple[dict[str, Any], tuple[ControlBankSpec, ...]]:
    """Compact 2x2 full-3D BWR-like core with water reflector and bottom-entry cruciform blades."""
    design: dict[str, Any] = {
        "archetype": "square_pin_lattice",
        "sub_parts": [
            {
                "component_id": "pin.fuel",
                "name": "UO2 fuel pin",
                "kind": "fuel_pellet",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.50},
                "origin": "user_defined",
                "material_id": "fuel.uo2",
                "enrichment_wt_pct": 4.5,
            },
            {
                "component_id": "pin.clad",
                "name": "Zircaloy-2 clad",
                "kind": "structural_element",
                "shape": "annular",
                "geometry": {"inner_radius_cm": 0.50, "outer_radius_cm": 0.60},
                "origin": "user_defined",
                "material_id": "clad.zircaloy_2",
            },
            {
                "component_id": "ctrl.bwr_blade",
                "name": "B4C cruciform control blade",
                "kind": "control_element",
                "shape": "plate",
                "geometry": {"thickness_cm": 0.30, "width_cm": 2.4, "length_cm": 40.0},
                "origin": "user_defined",
                "material_id": "absorber.b4c",
            },
        ],
        "archetype_config": {
            "pitch_cm": 1.5,
            "height_cm": 40.0,
            "coolant_material_id": "coolant.h2o",
            "map": [
                ["pin.fuel", "pin.fuel"],
                ["pin.fuel", "pin.fuel"],
            ],
            "cylindrical_clip": {
                "radial_layer_id": "water_reflector",
                "radius_cm": 3.0,
                "surrounding_material_id": "coolant.h2o",
            },
        },
        "radial_stack": {
            "core_outer_radius_cm": 3.0,
            "layers": [
                {
                    "layer_id": "water_reflector",
                    "role": "reflector",
                    "inner_radius_cm": 3.0,
                    "outer_radius_cm": 6.0,
                    "material_id": "reflector.h2o",
                }
            ],
        },
    }

    bank_a = ControlBankSpec(
        bank_id="bwr_bank_a",
        control_system=ControlSystem(
            control_id="bwr_bank_a",
            control_type=ControlType.CRUCIFORM_BLADE,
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
                    blade_span_cm=2.4,
                    blade_thickness_cm=0.30,
                ),
                ControlElementPlacement(
                    component_id="ctrl.bwr_blade",
                    x_cm=1.5,
                    y_cm=1.5,
                    z_bottom_cm=-20.0,
                    z_top_cm=20.0,
                    insertion_fraction=0.0,
                    blade_span_cm=1.4,
                    blade_thickness_cm=0.25,
                ),
            ),
            core_z_bottom_cm=-20.0,
            core_z_top_cm=20.0,
            insertion_direction=InsertionDirection.BOTTOM_ENTRY,
        ),
    )

    bank_b = ControlBankSpec(
        bank_id="bwr_bank_b",
        control_system=ControlSystem(
            control_id="bwr_bank_b",
            control_type=ControlType.CRUCIFORM_BLADE,
            component_ids=("ctrl.bwr_blade",),
            reference_state=ReferenceControlState.ARO,
            placements=(
                ControlElementPlacement(
                    component_id="ctrl.bwr_blade",
                    x_cm=-1.5,
                    y_cm=-1.5,
                    z_bottom_cm=-20.0,
                    z_top_cm=20.0,
                    insertion_fraction=0.0,
                    blade_span_cm=1.4,
                    blade_thickness_cm=0.25,
                ),
            ),
            core_z_bottom_cm=-20.0,
            core_z_top_cm=20.0,
            insertion_direction=InsertionDirection.BOTTOM_ENTRY,
        ),
    )
    return design, (bank_a, bank_b)


def test_paired_reactivity_exact_math_and_uncertainty_propagation() -> None:
    k_ref, s_ref = 1.05000, 0.00020
    k_pert, s_pert = 1.04100, 0.00025
    dT = 300.0

    val = compute_paired_reactivity(
        coefficient="fuel_doppler",
        ref_run_id="run_ref",
        pert_run_id="run_pert",
        k_ref=k_ref,
        sigma_ref=s_ref,
        k_pert=k_pert,
        sigma_pert=s_pert,
        unit="(dk/k)/K",
        perturbation_description="Fuel T +300 K",
        perturbation_magnitude=dT,
        perturbation_unit="K",
    )

    exp_dk = k_pert - k_ref
    exp_s_dk = math.hypot(s_pert, s_ref)
    exp_dk_k = exp_dk / k_ref
    exp_s_dk_k = math.hypot(s_pert / k_ref, (k_pert * s_ref) / (k_ref**2))
    exp_drho = (k_pert - k_ref) / (k_pert * k_ref)
    exp_s_drho = math.hypot(s_ref / (k_ref**2), s_pert / (k_pert**2))

    assert val.delta_k == pytest.approx(exp_dk, rel=1e-12)
    assert val.sigma_delta_k == pytest.approx(exp_s_dk, rel=1e-12)
    assert val.dk_over_k == pytest.approx(exp_dk_k, rel=1e-12)
    assert val.sigma_dk_over_k == pytest.approx(exp_s_dk_k, rel=1e-12)
    assert val.delta_rho == pytest.approx(exp_drho, rel=1e-12)
    assert val.sigma_delta_rho == pytest.approx(exp_s_drho, rel=1e-12)
    assert val.coefficient_dk_over_k_per_unit == pytest.approx(exp_dk_k / dT, rel=1e-12)
    assert val.sigma_coefficient_dk_over_k_per_unit == pytest.approx(exp_s_dk_k / dT, rel=1e-12)
    assert val.coefficient_pcm_per_unit == pytest.approx((exp_drho * 1e5) / dT, rel=1e-12)
    assert val.statistically_significant is True
    assert val.warnings == ()


def test_statistical_significance_warning_triggered_below_two_sigma() -> None:
    val = compute_paired_reactivity(
        coefficient="fuel_doppler",
        ref_run_id="r0",
        pert_run_id="r1",
        k_ref=1.0000,
        sigma_ref=0.0020,
        k_pert=0.9990,
        sigma_pert=0.0020,
        unit="(dk/k)/K",
        perturbation_description="Noisy Doppler test",
        perturbation_magnitude=300.0,
        perturbation_unit="K",
    )
    assert val.statistically_significant is False
    assert len(val.warnings) == 1
    assert val.warnings[0].code == "NOT_STATISTICALLY_SIGNIFICANT"
    assert val.z_score_delta_k is not None and val.z_score_delta_k < 2.0


def test_shutdown_margin_exact_math_and_non_subcritical_warning() -> None:
    sdm_ok = compute_shutdown_margin_metrics(
        ari_run_id="ari",
        n_minus_1_run_id="nm1",
        k_eff_ari=0.9200,
        sigma_k_eff_ari=0.0003,
        k_eff_ari_n_minus_1=0.9550,
        sigma_k_eff_ari_n_minus_1=0.0004,
        stuck_bank_id="bwr_bank_a",
        stuck_element_index=0,
        stuck_element_insertion_direction="bottom_entry",
        candidate_evaluations=[
            {
                "bank_id": "bwr_bank_a",
                "element_index": 0,
                "run_id": "nm1",
                "k_eff": 0.9550,
                "sigma_k_eff": 0.0004,
                "insertion_direction": "bottom_entry",
            }
        ],
    )
    assert sdm_ok["subcritical"] is True
    assert sdm_ok["shutdown_margin_dk_over_k"] == pytest.approx((1.0 - 0.9550) / 0.9550, rel=1e-12)
    assert sdm_ok["sigma_shutdown_margin_dk_over_k"] == pytest.approx(0.0004 / (0.9550**2), rel=1e-12)
    assert sdm_ok["warnings"] == []

    sdm_bad = compute_shutdown_margin_metrics(
        ari_run_id="ari",
        n_minus_1_run_id="nm1",
        k_eff_ari=0.9900,
        sigma_k_eff_ari=0.0003,
        k_eff_ari_n_minus_1=1.0120,
        sigma_k_eff_ari_n_minus_1=0.0004,
        stuck_bank_id="bwr_bank_a",
        stuck_element_index=0,
        stuck_element_insertion_direction="bottom_entry",
        candidate_evaluations=[
            {
                "bank_id": "bwr_bank_a",
                "element_index": 0,
                "run_id": "nm1",
                "k_eff": 1.0120,
                "sigma_k_eff": 0.0004,
                "insertion_direction": "bottom_entry",
            }
        ],
    )
    assert sdm_bad["subcritical"] is False
    assert any(w["code"] == "SHUTDOWN_MARGIN_NON_SUBCRITICAL" for w in sdm_bad["warnings"])


def test_preset_defaults_high_auto_vs_quick_standard_checkboxes() -> None:
    high_flags = default_checkbox_state_for_preset("high")
    assert all(high_flags[name] is True for name in ALL_COEFFICIENTS)
    cfg_high = CoefficientSuiteConfig.for_preset("high")
    assert cfg_high.selected_coefficients == ALL_COEFFICIENTS

    for preset in ("quick", "standard"):
        flags = default_checkbox_state_for_preset(preset)
        assert all(flags[name] is False for name in ALL_COEFFICIENTS)
        cfg_sel = CoefficientSuiteConfig.for_preset(
            preset,
            selected={"fuel_doppler": True, "coolant_void": True},
            delta_T_fuel_K=250.0,
            delta_void_fraction=0.15,
            include_full_void=True,
        )
        assert cfg_sel.selected_coefficients == ("fuel_doppler", "coolant_void")
        assert cfg_sel.delta_T_fuel_K == 250.0
        assert cfg_sel.delta_void_fraction == 0.15
        assert cfg_sel.include_full_void is True

    with pytest.raises(ValueError, match="delta_T_fuel_K"):
        CoefficientSuiteConfig(fuel_doppler=True, delta_T_fuel_K=0.0)
    with pytest.raises(ValueError, match="delta_void_fraction"):
        CoefficientSuiteConfig(coolant_void=True, delta_void_fraction=1.0)


def test_moderator_coolprop_density_sab_and_void_and_bottom_entry_blade_models(tmp_path: Path) -> None:
    design, banks = _build_compact_bwr_core_with_reflector()
    jobs_root = tmp_path / "jobs"

    # 1. Moderator temperature perturbation: CoolProp real density + S(alpha,beta) preserved
    t_ref, t_pert, p_mpa = 298.15, 348.15, 0.101325
    ref_build = build_full_core_openmc_model(
        design,
        jobs_root=jobs_root,
        run_id="mod_ref",
        batches=4,
        inactive=1,
        particles=10,
        temperature_overrides_K={"coolant.h2o": t_ref},
        pressure_overrides_MPa={"coolant.h2o": p_mpa},
    )
    pert_build = build_full_core_openmc_model(
        design,
        jobs_root=jobs_root,
        run_id="mod_pert",
        batches=4,
        inactive=1,
        particles=10,
        temperature_overrides_K={"coolant.h2o": t_pert},
        pressure_overrides_MPa={"coolant.h2o": p_mpa},
    )
    rho_ref_cp = float(PropsSI("D", "T", t_ref, "P", p_mpa * 1e6, "Water")) / 1000.0
    rho_pert_cp = float(PropsSI("D", "T", t_pert, "P", p_mpa * 1e6, "Water")) / 1000.0

    rec_ref = ref_build.material_records["coolant.h2o"]
    rec_pert = pert_build.material_records["coolant.h2o"]
    assert rec_ref.density_g_cm3 == pytest.approx(rho_ref_cp, rel=1e-9)
    assert rec_pert.density_g_cm3 == pytest.approx(rho_pert_cp, rel=1e-9)
    assert rec_pert.density_g_cm3 < rec_ref.density_g_cm3
    assert rec_ref.temperature_K == pytest.approx(t_ref)
    assert rec_pert.temperature_K == pytest.approx(t_pert)
    assert len(rec_ref.sab_tables) >= 1
    assert rec_pert.sab_tables == rec_ref.sab_tables

    # 2. Coolant +10% void density scaling & 100% full void
    void10 = build_full_core_openmc_model(
        design,
        jobs_root=jobs_root,
        run_id="void_10",
        batches=4,
        inactive=1,
        particles=10,
        density_scale_overrides={"coolant.h2o": 0.90},
    )
    assert void10.material_records["coolant.h2o"].density_g_cm3 == pytest.approx(
        0.90 * rec_ref.density_g_cm3, rel=1e-9
    )

    void100 = build_full_core_openmc_model(
        design,
        jobs_root=jobs_root,
        run_id="void_100",
        batches=4,
        inactive=1,
        particles=10,
        void_material_ids=("coolant.h2o",),
    )
    assert "coolant.h2o" not in void100.material_records

    # 3. Bottom-entry BWR cruciform blade ARO / half / ARI / N-1 stuck blade
    bank_a = banks[0]
    sys_aro = set_control_system_insertion(bank_a, 0.0)
    sys_half = set_control_system_insertion(bank_a, 0.5)
    sys_ari = set_control_system_insertion(bank_a, 1.0)
    sys_nm1 = set_control_system_insertion(bank_a, 1.0, stuck_placement_index=0)

    assert sys_aro.insertion_direction == InsertionDirection.BOTTOM_ENTRY
    assert sys_half.placements[0].active_z_bounds(InsertionDirection.BOTTOM_ENTRY) == (-20.0, 0.0)
    assert sys_half.placements[0].active_z_bounds(InsertionDirection.TOP_ENTRY) == (0.0, 20.0)
    assert sys_ari.placements[0].active_z_bounds(InsertionDirection.BOTTOM_ENTRY) == (-20.0, 20.0)
    assert sys_nm1.placements[0].insertion_fraction == 0.0
    assert sys_nm1.placements[1].insertion_fraction == 1.0

    # Verify OpenMC geometry builds cleanly with bottom-entry blades at ARI
    ari_build = build_full_core_openmc_model(
        design,
        jobs_root=jobs_root,
        run_id="bwr_ari_xml",
        batches=4,
        inactive=1,
        particles=10,
        control_systems=(sys_ari,),
    )
    assert "absorber.b4c" in ari_build.material_records
    assert "bwr_bank_a_blade_0" in ari_build.geometry_xml.read_text(encoding="utf-8")


def test_suite_all_six_coefficients_and_accuracy_tier_rollup_no_silent_upgrade(tmp_path: Path) -> None:
    """Verify all 6 coefficients, N-1 highest-worth selection, and M3-T14 accuracy_tier rollup."""
    design, banks = _build_compact_bwr_core_with_reflector()

    # Deterministic synthetic k_eff map keyed by run suffix to verify full suite orchestration & rollup
    k_by_suffix: dict[str, tuple[float, float, str, bool]] = {
        "nominal": (1.0600, 0.00010, "verification", True),
        "fuel_doppler_pert": (1.0520, 0.00010, "verification", True),
        "moderator_temp_pert": (1.0560, 0.00010, "verification", True),
        "coolant_void_partial": (1.0450, 0.00010, "verification", True),
        "coolant_void_full": (0.8800, 0.00015, "verification", True),
        "reflector_void": (1.0200, 0.00010, "verification", True),
        "control_aro": (1.0600, 0.00010, "verification", True),
        "control_ari": (0.9100, 0.00010, "verification", True),
        "control_bank_0": (0.9600, 0.00010, "verification", True),
        "control_bank_1": (1.0250, 0.00010, "verification", True),
        # N-1 candidates: element 0 of bank_a has highest k_eff (0.9650), so highest worth stuck out
        "shutdown_n_minus_1_0": (0.9650, 0.00010, "verification", True),
        "shutdown_n_minus_1_1": (0.9350, 0.00010, "verification", True),
        "shutdown_n_minus_1_2": (0.9280, 0.00010, "screening", False),  # intentionally unverified!
    }

    def fake_executor(
        _snap: dict[str, Any],
        _jobs_root: Path,
        run_id: str,
        _cfg: EigenvalueRunConfig,
        folder: JobFolder,
    ) -> tuple[EigenvalueRunResult, dict[str, Any]]:
        suffix = run_id.split("__", 1)[1]
        k_val, s_val, tier, verified = k_by_suffix[suffix]
        summary = {
            "run_id": run_id,
            "status": "completed",
            "accuracy_tier": tier,
            "verified": {"value": verified, "reason": "test"},
            "keff": {"mean": k_val, "std_dev": s_val},
        }
        folder.result_summary_path.write_text(json.dumps(summary), encoding="utf-8")
        res = EigenvalueRunResult(
            run_id=run_id,
            status="completed",
            job_dir=folder.root,
            accuracy_tier="verification" if tier == "verification" else "screening",
            verified=verified,
            verified_reason="test",
            wake_lock_released=True,
            keff_mean=k_val,
            keff_std_dev=s_val,
        )
        return res, summary

    suite_cfg = CoefficientSuiteConfig.for_preset(
        "high",
        include_full_void=True,
        control_banks=banks,
    )
    base_cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=50,
        preset="high",
        accuracy_tier="verification",
    )

    result = run_reactivity_coefficients_suite(
        design,
        tmp_path / "jobs",
        "coeff_all6_test",
        base_cfg,
        suite_cfg,
        child_executor=fake_executor,
        skip_prerun_gate=True,
    )

    payload = result.payload
    validate_coefficients_result_schema(payload)
    assert set(payload["coefficients"].keys()) == set(ALL_COEFFICIENTS)
    assert "full_void_worth" in payload["coefficients"]["coolant_void"]
    assert len(payload["coefficients"]["control_worth"]["per_bank_worth"]) == 2
    assert payload["coefficients"]["control_worth"]["per_bank_worth"][0]["insertion_direction"] == "bottom_entry"

    sdm = payload["coefficients"]["shutdown_margin"]
    assert sdm["stuck_bank_id"] == "bwr_bank_a"
    assert sdm["stuck_element_index"] == 0
    assert sdm["stuck_element_insertion_direction"] == "bottom_entry"
    assert sdm["k_eff_ari_n_minus_1"] == pytest.approx(0.9650)
    assert sdm["subcritical"] is True

    # Because 1 child run was screening/unverified, suite MUST roll up to screening (never silently upgraded)
    assert payload["accuracy_tier"] == "screening"
    assert payload["all_verified"] is False
    assert len(payload["child_accuracy_tiers"]) == len(payload["child_run_ids"])

    # Schema must reject illegal verification tier when all_verified is False
    illegal = json.loads(json.dumps(payload))
    illegal["accuracy_tier"] = "verification"
    with pytest.raises(ValueError, match="schema validation"):
        validate_coefficients_result_schema(illegal)


def test_live_openmc_paired_coefficients_via_serial_job_queue(tmp_path: Path) -> None:
    """Live OpenMC 0.16.0 paired runs through SerialJobQueue covering all 6 coefficients + schema."""
    design, banks = _build_compact_bwr_core_with_reflector()
    jobs_root = tmp_path / "jobs"
    queue = SerialJobQueue(jobs_root)

    suite_cfg = CoefficientSuiteConfig.for_preset(
        "high",
        delta_T_fuel_K=300.0,
        delta_T_mod_K=50.0,
        delta_void_fraction=0.10,
        include_full_void=True,
        control_banks=banks,
        shutdown_margin_candidates=(("bwr_bank_a", 0), ("bwr_bank_b", 0)),
    )
    base_cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=100,
        seed=42,
        preset="quick",
        accuracy_tier="screening",
        threads=2,
    )

    result = run_reactivity_coefficients_suite(
        design,
        jobs_root,
        "live_bwr_coeff_suite",
        base_cfg,
        suite_cfg,
        queue=queue,
    )

    assert result.result_path.exists()
    payload = result.payload
    validate_coefficients_result_schema(payload)

    # Serial queue executed every child run sequentially and wrote multi_run_manifest.json
    manifest_path = jobs_root / "live_bwr_coeff_suite" / "multi_run_manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["job_kind"] == "paired_run"
    assert manifest["child_run_ids"] == payload["child_run_ids"]
    assert payload["execution_order"] == payload["child_run_ids"]

    # Every child run produced a real OpenMC statepoint
    for rid in payload["child_run_ids"]:
        sp_files = list((jobs_root / rid / "openmc_xml").glob("statepoint.*.h5"))
        assert len(sp_files) >= 1, f"Missing OpenMC statepoint for child run {rid}"

    # All 6 coefficients present with real finite values and 1-sigma uncertainties
    coeffs = payload["coefficients"]
    assert set(coeffs.keys()) == set(ALL_COEFFICIENTS)
    assert math.isfinite(coeffs["fuel_doppler"]["coefficient_dk_over_k_per_unit"])
    assert math.isfinite(coeffs["moderator_temperature"]["coefficient_dk_over_k_per_unit"])
    assert math.isfinite(coeffs["coolant_void"]["partial_void"]["coefficient_dk_over_k_per_unit"])
    assert math.isfinite(coeffs["coolant_void"]["full_void_worth"]["dk_over_k"])
    assert math.isfinite(coeffs["reflector_worth"]["dk_over_k"])
    assert math.isfinite(coeffs["control_worth"]["total_worth_aro_to_ari"]["dk_over_k"])
    assert len(coeffs["control_worth"]["per_bank_worth"]) == 2
    assert coeffs["shutdown_margin"]["stuck_element_insertion_direction"] == "bottom_entry"
    assert math.isfinite(coeffs["shutdown_margin"]["shutdown_margin_dk_over_k"])

    # Moderator temperature metadata captured CoolProp density decrease and S(alpha,beta) tables
    mod_meta = coeffs["moderator_temperature"]["metadata"]
    rho_ref = mod_meta["material_state_ref"]["coolant.h2o"]["density_g_cm3"]
    rho_pert = mod_meta["material_state_pert"]["coolant.h2o"]["density_g_cm3"]
    assert rho_pert < rho_ref
    assert len(mod_meta["material_state_pert"]["coolant.h2o"]["sab_tables"]) >= 1

    # Accuracy tier explicitly recorded (quick screening -> never silently upgraded)
    assert payload["accuracy_tier"] == "screening"
    assert payload["all_verified"] is False
    assert len(payload["child_accuracy_tiers"]) == len(payload["child_run_ids"])
