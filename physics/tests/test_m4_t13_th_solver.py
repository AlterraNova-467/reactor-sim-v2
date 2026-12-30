"""M4-T13 tests: full-core 3D TH solver assembly, th_summary outputs and regime coverage."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from physics.tests.test_m4_t05_forced_convection import (
    CLAD_KW,
    COSINE_SHAPE,
    LOSSES,
    _ap1000_dims,
    _pin_parts,
    _power_field,
)
from physics.tests.test_m4_t06_liquid_metal import (
    CLAD_KW as LM_CLAD_KW,
)
from physics.tests.test_m4_t06_liquid_metal import (
    LOSSES as LM_LOSSES,
)
from physics.tests.test_m4_t06_liquid_metal import (
    _hex_pin_design as _lm_hex_pin_design,
)
from physics.tests.test_m4_t06_liquid_metal import (
    _power_field as _lm_power_field,
)
from physics.tests.test_m4_t07_gas_regime import _hex_block_channel_design
from physics.tests.test_m4_t07_gas_regime import _power_field as _gas_power_field
from physics.tests.test_m4_t07_molten_salt import _power_field as _salt_power_field
from physics.tests.test_m4_t07_molten_salt import _rings_design
from physics.tests.test_m4_t07_pebble_bed_th import _pebble_design
from physics.tests.test_m4_t07_pebble_bed_th import _power_field as _pebble_power_field
from physics.thermal_hydraulics import (
    FLOW_NATURAL,
    REGIME_FORCED,
    REGIME_GAS,
    REGIME_LIQUID_METAL,
    REGIME_MOLTEN_SALT,
    REGIME_NATURAL_MIXED,
    REGIME_PEBBLE,
    REGIME_TWO_PHASE,
    THSolveInputs,
    THSolverError,
    build_th_mesh,
    solve_full_core_th,
)
from physics.thermal_hydraulics.natural_circulation import (
    UNVALIDATED_LOOP_SOLVER_FLAG,
    evaluate_loop_pressure_balance,
    rectangular_loop_segments,
)
from physics.worker.th_runner import run_th_solve

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "docs" / "schemas" / "result_summary.schema.json"

GAP_DESIGN = {
    "thermal_hydraulics": {
        "gap_fill_gas": {
            "gas_species": "helium",
            "cold_fill_pressure_MPa": 2.0,
            "fill_temperature_K": 293.15,
            "fuel_surface_roughness_m": 1.0e-6,
            "clad_surface_roughness_m": 5.0e-7,
            "fuel_emissivity": 0.8,
            "clad_emissivity": 0.7,
            "contact_pressure_MPa": 0.0,
        }
    }
}

CONDUCTION_KW = {
    "fuel_outer_radius_m": 0.00409575,
    "porosity": 0.05,
    "burnup_MWd_kgU": 0.0,
    "irradiated": False,
    "fabrication_temp_K": 293.15,
    "n_fuel_nodes": 6,
    "n_clad_nodes": 3,
    "conduction_temperature_tolerance_K": 0.05,
    "conduction_max_iterations": 40,
    "gap_pressure_MPa": 2.5,
    "fuel_material_id": "fuel.uo2",
    "clad_material_id": "clad.zircaloy_4",
    "coolant_material_id": "coolant.h2o",
    "structure_material_id": "clad.zircaloy_4",
    "structure_temperature_K": 600.0,
    "design": GAP_DESIGN,
}


def _two_pin_square_design() -> dict[str, Any]:
    r_fuel, r_gap, r_clad, _pitch, height = _ap1000_dims()
    return {
        "archetype": "square_pin_lattice",
        "sub_parts": _pin_parts("sq", r_fuel, r_gap, r_clad),
        "archetype_config": {
            "pitch_cm": 1.20,
            "height_cm": height,
            "map": [["sq.rod", "sq.rod"]],
            "coolant_material_id": "coolant.h2o",
        },
    }


def _water_inputs(**overrides: Any) -> THSolveInputs:
    payload: dict[str, Any] = {
        "inlet_temperature_K": 553.0,
        "inlet_pressure_Pa": 15.5e6,
        "total_mass_flow_kg_s": 0.64,
        "coolant_id": "H2O",
        "form_losses": LOSSES,
        "reactor_type": "PWR",
        "dnbr_limit_id": "LIMIT-DNBR-DEFAULT",
        "accuracy_tier": "screening",
        **CLAD_KW,
        **CONDUCTION_KW,
    }
    payload.update(overrides)
    return THSolveInputs(**payload)


def _schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _assert_no_null(value: Any) -> None:
    if value is None:
        raise AssertionError("payload contains a null placeholder")
    if isinstance(value, dict):
        for item in value.values():
            _assert_no_null(item)
    elif isinstance(value, list):
        for item in value:
            _assert_no_null(item)


def test_th_solver_water_forced_convection_writes_fields_mdnbr_and_plot_data() -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 20.0e3 for c in mesh.columns})
    result = solve_full_core_th(mesh, power, _water_inputs())
    summary = result.th_summary
    assert REGIME_FORCED in summary["regimes_present"]
    assert len(summary["channels"]) == 2
    flows = [ch["mass_flow_kg_s"] for ch in summary["channels"]]
    assert sum(flows) == pytest.approx(0.64, rel=1.0e-8)
    assert summary["temperature_fields"]["coolant"]
    assert summary["temperature_fields"]["clad"]
    assert summary["temperature_fields"]["fuel"]
    assert summary["temperature_fields"]["structure"]
    assert summary["mdnbr"] is not None
    assert summary["accuracy_tier"] == "screening"
    assert summary["provenance"]["computed_by"] == (
        "physics.thermal_hydraulics.solver.solve_full_core_th"
    )
    assert "usable_for_final_margins" in summary
    assert isinstance(summary["margin_usability_reasons"], list)
    if not summary["usable_for_final_margins"]:
        assert summary["margin_usability_reasons"]
    plot = result.plot_data
    assert plot["axial_temperature_profiles"]
    assert plot["radial_temperature_profiles"]
    assert plot["safety_margins"]["mdnbr"] == summary["mdnbr"]
    assert plot["export_formats"] == ["png", "svg"]
    _assert_no_null(summary)
    _assert_no_null(plot)


def test_th_solver_two_phase_boiling_regime_is_selected_when_saturation_is_reached() -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(
        mesh, {c.channel_id: 90.0e3 for c in mesh.columns}, COSINE_SHAPE[:2]
    )
    result = solve_full_core_th(
        mesh,
        power,
        _water_inputs(total_mass_flow_kg_s=0.24, inlet_temperature_K=565.0),
    )
    assert REGIME_TWO_PHASE in result.th_summary["regimes_present"]
    assert result.th_summary["usable_for_final_margins"] is False
    assert result.th_summary["margin_usability_reasons"]


def test_th_solver_d2o_boiling_is_refused_and_not_usable() -> None:
    design = _two_pin_square_design()
    design["archetype_config"]["map"] = [["sq.rod"]]
    mesh = build_th_mesh(design, axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 90.0e3 for c in mesh.columns})
    result = solve_full_core_th(
        mesh,
        power,
        _water_inputs(
            coolant_id="D2O",
            coolant_material_id="coolant.d2o",
            inlet_temperature_K=560.0,
            inlet_pressure_Pa=10.0e6,
            total_mass_flow_kg_s=0.10,
        ),
    )
    assert result.th_summary["usable_for_final_margins"] is False
    joined = " ".join(result.th_summary["margin_usability_reasons"])
    assert "D2O" in joined
    assert "B1, B2 and B3 apply to H2O only" in joined or "not usable" in joined


def test_th_solver_liquid_metal_regime() -> None:
    design = _lm_hex_pin_design()
    design["archetype_config"]["rings"] = [["lm.rod"]]
    mesh = build_th_mesh(design, axial_zones=2)
    power = _lm_power_field(mesh, {c.channel_id: 15.0e3 for c in mesh.columns})
    inputs = THSolveInputs(
        inlet_temperature_K=673.15,
        inlet_pressure_Pa=0.2e6,
        total_mass_flow_kg_s=0.35 * len(mesh.columns),
        coolant_id="Na",
        form_losses=LM_LOSSES,
        clad_conductivity_model_id=LM_CLAD_KW["clad_conductivity_model_id"],
        clad_inner_radius_m=LM_CLAD_KW["clad_inner_radius_m"],
        clad_outer_radius_m=LM_CLAD_KW["clad_outer_radius_m"],
        coolant_material_id="coolant.sodium",
        fuel_material_id="fuel.uo2",
        clad_material_id="clad.ht9",
        structure_material_id="clad.ht9",
        structure_temperature_K=700.0,
        accuracy_tier="screening",
    )
    result = solve_full_core_th(mesh, power, inputs)
    assert REGIME_LIQUID_METAL in result.th_summary["regimes_present"]
    assert result.th_summary["temperature_fields"]["coolant"]
    assert result.th_summary["temperature_fields"]["clad"]


def test_th_solver_gas_regime() -> None:
    design = _hex_block_channel_design()
    design["archetype_config"]["block_channels"]["blk"] = [
        {"component_id": "cool_hole", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "fuel_compact", "x_cm": 3.0, "y_cm": 0.0},
    ]
    mesh = build_th_mesh(design, axial_zones=2)
    power = _gas_power_field(mesh, 8.0e3)
    inputs = THSolveInputs(
        inlet_temperature_K=800.0,
        inlet_pressure_Pa=7.0e6,
        total_mass_flow_kg_s=0.05 * len(mesh.columns),
        coolant_id="He",
        form_losses=[],
        relative_roughness=0.0,
        coolant_material_id="coolant.helium",
        accuracy_tier="screening",
    )
    result = solve_full_core_th(mesh, power, inputs)
    assert REGIME_GAS in result.th_summary["regimes_present"]
    assert result.th_summary["temperature_fields"]["coolant"]


def test_th_solver_molten_salt_regime() -> None:
    design = _rings_design("coolant.flibe")
    design["archetype_config"]["rings"] = [
        {
            "ring_id": "r0",
            "inner_radius_cm": 0.0,
            "outer_radius_cm": 5.0,
            "component_id": "salt_inner",
        }
    ]
    mesh = build_th_mesh(design, axial_zones=2)
    power = _salt_power_field(mesh, 4.0e3)
    inputs = THSolveInputs(
        inlet_temperature_K=900.0,
        inlet_pressure_Pa=0.2e6,
        total_mass_flow_kg_s=2.0,
        coolant_id="FLiBe",
        form_losses=[],
        relative_roughness=0.0,
        coolant_material_id="coolant.flibe",
        accuracy_tier="screening",
    )
    result = solve_full_core_th(mesh, power, inputs)
    assert REGIME_MOLTEN_SALT in result.th_summary["regimes_present"]
    assert result.th_summary["temperature_fields"]["coolant"]


def test_th_solver_flibe_uf4_is_unavailable_and_does_not_substitute_flibe() -> None:
    design = _rings_design("fuel.flibe_uf4")
    design["archetype_config"]["rings"] = [
        {
            "ring_id": "r0",
            "inner_radius_cm": 0.0,
            "outer_radius_cm": 5.0,
            "component_id": "salt_inner",
        }
    ]
    mesh = build_th_mesh(design, axial_zones=2)
    power = _salt_power_field(mesh, 4.0e3)
    inputs = THSolveInputs(
        inlet_temperature_K=900.0,
        inlet_pressure_Pa=0.2e6,
        total_mass_flow_kg_s=2.0,
        coolant_id="FLiBe-UF4",
        salt_wall_boundary="adiabatic",
        form_losses=[],
        relative_roughness=0.0,
        accuracy_tier="screening",
    )
    result = solve_full_core_th(mesh, power, inputs)
    assert result.th_summary["usable_for_final_margins"] is False
    joined = " ".join(result.th_summary["margin_usability_reasons"]).lower()
    assert "flibe-uf4" in joined
    assert "pure flibe" in joined
    assert result.th_summary["temperature_fields"]["coolant"] == []


def test_th_solver_pebble_bed_gas_regime() -> None:
    design = _pebble_design(0.61)
    mesh = build_th_mesh(design, axial_zones=2)
    power = _pebble_power_field(mesh, 20.0e3)
    inputs = THSolveInputs(
        inlet_temperature_K=900.0,
        inlet_pressure_Pa=7.0e6,
        total_mass_flow_kg_s=0.8,
        coolant_id="He",
        design=design,
        coolant_material_id="coolant.helium",
        accuracy_tier="screening",
    )
    result = solve_full_core_th(mesh, power, inputs)
    assert REGIME_PEBBLE in result.th_summary["regimes_present"]
    assert REGIME_GAS in result.th_summary["regimes_present"]
    assert result.th_summary["temperature_fields"]["coolant"]


def test_th_solver_mixed_water_and_gas_regimes_in_one_solve() -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 8.0e3 for c in mesh.columns})
    ids = [c.channel_id for c in mesh.columns]
    inputs = _water_inputs(
        total_mass_flow_kg_s=0.40,
        channel_coolant_ids={ids[0]: "H2O", ids[1]: "He"},
        channel_inlet_temperature_K={ids[1]: 800.0},
        channel_inlet_pressure_Pa={ids[1]: 7.0e6},
        relative_roughness=0.0,
        form_losses=[],
    )
    result = solve_full_core_th(mesh, power, inputs)
    regimes = set(result.th_summary["regimes_present"])
    assert REGIME_FORCED in regimes
    assert REGIME_GAS in regimes
    coolants = {ch["coolant_id"] for ch in result.th_summary["channels"]}
    assert coolants == {"H2O", "He"}


def test_th_solver_natural_circulation_keeps_unvalidated_loop_flag() -> None:
    design_mesh = _two_pin_square_design()
    design_mesh["archetype_config"]["map"] = [["sq.rod"]]
    mesh = build_th_mesh(design_mesh, axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 8.0e3 for c in mesh.columns})
    area = 1.0e-4
    design = {
        "thermal_hydraulics": {
            "natural_circulation_loop": {
                "delta_z_m": 1.0,
                "segments": [
                    {
                        "segment_id": "core",
                        "role": "core",
                        "length_m": 1.0,
                        "hydraulic_diameter_m": 0.01,
                        "flow_area_m2": area,
                        "elevation_change_m": 1.0,
                    },
                    {
                        "segment_id": "downcomer",
                        "role": "downcomer",
                        "length_m": 1.0,
                        "hydraulic_diameter_m": 0.01,
                        "flow_area_m2": area,
                        "elevation_change_m": -1.0,
                    },
                ],
            },
            "form_loss_coefficients": [
                {"location": "loop", "K": 1.0, "citation": "test cited loop loss"}
            ],
            "surface_roughness_m": 0.0,
        }
    }
    inputs = _water_inputs(
        flow_mode=FLOW_NATURAL,
        total_mass_flow_kg_s=None,
        design=design,
        loop_segment_states={
            "core": {"temperature_K": 560.0, "relative_roughness": 0.0},
            "downcomer": {"temperature_K": 540.0, "relative_roughness": 0.0},
        },
    )
    result = solve_full_core_th(mesh, power, inputs)
    summary = result.th_summary
    assert REGIME_NATURAL_MIXED in summary["regimes_present"]
    assert summary["unvalidated_loop_solver"] is True
    assert summary["usable_for_final_margins"] is False
    assert UNVALIDATED_LOOP_SOLVER_FLAG in summary["margin_usability_reasons"]
    assert summary["total_mass_flow_kg_s"] > 0.0


def test_th_summary_propagates_unusable_channel_flags() -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 20.0e3 for c in mesh.columns}, usable=False)
    result = solve_full_core_th(mesh, power, _water_inputs())
    assert result.th_summary["usable_for_final_margins"] is False
    assert any("power mapping" in r for r in result.th_summary["margin_usability_reasons"])


def test_th_solver_missing_coolant_raises() -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 8.0e3 for c in mesh.columns})
    with pytest.raises(THSolverError):
        solve_full_core_th(
            mesh,
            power,
            THSolveInputs(
                inlet_temperature_K=553.0,
                inlet_pressure_Pa=15.5e6,
                total_mass_flow_kg_s=0.64,
            ),
        )


def test_th_solver_run_emits_events_and_writes_th_summary(tmp_path: Path) -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 12.0e3 for c in mesh.columns})
    job_dir = tmp_path / "th_run_ok"
    result = run_th_solve(
        run_id="th_run_ok",
        job_dir=job_dir,
        mesh=mesh,
        power=power,
        inputs=_water_inputs(total_mass_flow_kg_s=0.64),
    )
    assert result.status == "completed"
    summary = json.loads((job_dir / "result_summary.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(_schema()).validate(summary)
    assert summary["th_summary"]["accuracy_tier"] == "screening"
    plot = json.loads((job_dir / "th_plot_data.json").read_text(encoding="utf-8"))
    assert plot["export_formats"] == ["png", "svg"]
    events = [
        json.loads(line)
        for line in (job_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    types = [ev["event_type"] for ev in events]
    assert types[0] == "stage_start"
    assert "heartbeat" in types
    assert types[-1] == "complete"


def test_th_solver_pause_resume_cancel_and_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 12.0e3 for c in mesh.columns})
    inputs = _water_inputs()

    flag_dir = tmp_path / "th_pause_flag"
    flag_dir.mkdir()
    (flag_dir / ".pause_request").write_text("pause\n", encoding="utf-8")
    paused_flag = run_th_solve(
        run_id="th_pause_flag",
        job_dir=flag_dir,
        mesh=mesh,
        power=power,
        inputs=inputs,
    )
    assert paused_flag.status == "paused"
    paused_summary = json.loads((flag_dir / "result_summary.json").read_text(encoding="utf-8"))
    assert paused_summary["status"] == "paused"
    assert paused_summary["status"] != "failed"
    jsonschema.Draft202012Validator(_schema()).validate(paused_summary)
    events = [
        json.loads(line)
        for line in (flag_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    assert any(ev["event_type"] == "checkpoint" for ev in events)
    assert not any(ev["event_type"] == "error" for ev in events)

    resumed = run_th_solve(
        run_id="th_pause_flag",
        job_dir=flag_dir,
        mesh=mesh,
        power=power,
        inputs=inputs,
        resume_from_checkpoint=True,
    )
    assert resumed.status == "completed"
    assert (flag_dir / "th_plot_data.json").exists()

    cancel_dir = tmp_path / "th_cancel"
    cancel_dir.mkdir()
    (cancel_dir / ".cancel_request").write_text("cancel\n", encoding="utf-8")
    cancelled = run_th_solve(
        run_id="th_cancel",
        job_dir=cancel_dir,
        mesh=mesh,
        power=power,
        inputs=inputs,
    )
    assert cancelled.status == "cancelled"
    assert not (cancel_dir / "result_summary.json").exists()

    interrupt_dir = tmp_path / "th_interrupt"

    def _boom(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("synthetic worker crash")

    monkeypatch.setattr("physics.worker.th_runner.solve_full_core_th", _boom)
    failed = run_th_solve(
        run_id="th_interrupt",
        job_dir=interrupt_dir,
        mesh=mesh,
        power=power,
        inputs=inputs,
    )
    assert failed.status == "failed"
    assert failed.failure_reason is not None
    assert failed.failure_reason.startswith("interrupted:")
    failed_summary = json.loads((interrupt_dir / "result_summary.json").read_text(encoding="utf-8"))
    assert failed_summary["status"] == "failed"
    assert "failure_reason" in failed_summary
    jsonschema.Draft202012Validator(_schema()).validate(failed_summary)
    interrupt_events = [
        json.loads(line)
        for line in (interrupt_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    assert interrupt_events[-1]["event_type"] == "error"
    assert interrupt_events[-1]["payload"]["interrupted"] is True


def _one_pin_water_mesh_and_power(power_W: float = 20.0e3):
    design = _two_pin_square_design()
    design["archetype_config"]["map"] = [["sq.rod"]]
    mesh = build_th_mesh(design, axial_zones=2)
    power = _power_field(mesh, {c.channel_id: power_W for c in mesh.columns})
    return mesh, power


def test_th_solver_default_gravity_matches_explicit_vertical() -> None:
    mesh, power = _one_pin_water_mesh_and_power()
    default = solve_full_core_th(mesh, power, _water_inputs())
    explicit = solve_full_core_th(
        mesh,
        power,
        _water_inputs(
            gravity_direction=(0.0, 0.0, -1.0),
            inclination_from_vertical_deg=0.0,
        ),
    )
    assert default.th_summary["temperature_fields"]["coolant"] == (
        explicit.th_summary["temperature_fields"]["coolant"]
    )
    assert default.channels[0].pressure_drop is not None
    assert explicit.channels[0].pressure_drop is not None
    assert default.channels[0].pressure_drop.dP_grav_Pa == pytest.approx(
        explicit.channels[0].pressure_drop.dP_grav_Pa
    )
    provenance = default.th_summary["provenance"]
    assert provenance["gravity_direction"] == [0.0, 0.0, -1.0]
    assert provenance["inclination_from_vertical_deg"] == 0.0
    assert provenance["elevation_scale"] == pytest.approx(1.0)


def test_th_solver_horizontal_channel_has_zero_elevation_and_driving_head() -> None:
    mesh, power = _one_pin_water_mesh_and_power()
    result = solve_full_core_th(
        mesh, power, _water_inputs(inclination_from_vertical_deg=90.0)
    )
    assert result.channels[0].pressure_drop is not None
    assert result.channels[0].pressure_drop.dP_grav_Pa == pytest.approx(0.0)
    segments = rectangular_loop_segments(
        height_m=1.0,
        width_m=0.5,
        hydraulic_diameter_m=0.01,
        hot_leg_temperature_K=560.0,
        cold_leg_temperature_K=540.0,
        pressure_Pa=15.5e6,
        relative_roughness=0.0,
    )
    vertical = evaluate_loop_pressure_balance("H2O", segments, 0.05)
    horizontal = evaluate_loop_pressure_balance(
        "H2O",
        segments,
        0.05,
        inclination_from_vertical_deg=90.0,
    )
    assert vertical.buoyancy_pressure_Pa != pytest.approx(0.0)
    assert horizontal.buoyancy_pressure_Pa == pytest.approx(0.0)
    assert result.th_summary["provenance"]["elevation_scale"] == pytest.approx(0.0)


def test_th_solver_tilted_channel_elevation_scales_by_cos_theta() -> None:
    mesh, power = _one_pin_water_mesh_and_power()
    vertical = solve_full_core_th(mesh, power, _water_inputs())
    tilted = solve_full_core_th(
        mesh, power, _water_inputs(inclination_from_vertical_deg=60.0)
    )
    assert vertical.channels[0].pressure_drop is not None
    assert tilted.channels[0].pressure_drop is not None
    scale = math.cos(math.radians(60.0))
    assert tilted.channels[0].pressure_drop.dP_grav_Pa == pytest.approx(
        vertical.channels[0].pressure_drop.dP_grav_Pa * scale, rel=5.0e-3
    )
    segments = rectangular_loop_segments(
        height_m=1.0,
        width_m=0.5,
        hydraulic_diameter_m=0.01,
        hot_leg_temperature_K=560.0,
        cold_leg_temperature_K=540.0,
        pressure_Pa=15.5e6,
        relative_roughness=0.0,
    )
    vertical_loop = evaluate_loop_pressure_balance("H2O", segments, 0.05)
    tilted_loop = evaluate_loop_pressure_balance(
        "H2O",
        segments,
        0.05,
        inclination_from_vertical_deg=60.0,
    )
    assert tilted_loop.buoyancy_pressure_Pa == pytest.approx(
        vertical_loop.buoyancy_pressure_Pa * scale
    )


def test_th_solver_nonvertical_two_phase_channel_is_flagged() -> None:
    mesh, power = _one_pin_water_mesh_and_power(90.0e3)
    result = solve_full_core_th(
        mesh,
        power,
        _water_inputs(
            total_mass_flow_kg_s=0.12,
            inlet_temperature_K=565.0,
            inclination_from_vertical_deg=90.0,
        ),
    )
    assert REGIME_TWO_PHASE in result.th_summary["regimes_present"]
    assert result.th_summary["usable_for_final_margins"] is False
    joined = " ".join(result.th_summary["margin_usability_reasons"])
    assert "non-vertical" in joined
    assert "vertical flow" in joined
    assert result.channels[0].usable_for_final_margins is False


def test_boiling_channel_acceleration_and_form_losses_are_not_silently_zero() -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(
        mesh, {c.channel_id: 90.0e3 for c in mesh.columns}, COSINE_SHAPE[:2]
    )
    result = solve_full_core_th(
        mesh,
        power,
        _water_inputs(total_mass_flow_kg_s=0.24, inlet_temperature_K=565.0),
    )
    assert REGIME_TWO_PHASE in result.th_summary["regimes_present"]
    boiling = [ch for ch in result.channels if REGIME_TWO_PHASE in ch.regimes]
    assert boiling
    for channel in boiling:
        assert channel.pressure_drop is not None
        assert channel.pressure_drop.dP_acc_Pa != 0.0
        assert channel.pressure_drop.dP_form_Pa != 0.0
        joined = " ".join(channel.pressure_drop.notes)
        assert "Eq. (2)" in joined
        assert "Eq. (5)" in joined


def test_boiling_channel_includes_subcooled_zone_friction() -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(
        mesh, {c.channel_id: 90.0e3 for c in mesh.columns}, COSINE_SHAPE[:2]
    )
    result = solve_full_core_th(
        mesh,
        power,
        _water_inputs(total_mass_flow_kg_s=0.24, inlet_temperature_K=565.0),
    )
    assert REGIME_TWO_PHASE in result.th_summary["regimes_present"]
    boiling = [ch for ch in result.channels if REGIME_TWO_PHASE in ch.regimes]
    assert boiling
    for channel in boiling:
        zones = channel.raw["boiling"]["details"]["zones"]
        subcooled = [z for z in zones if z.get("flow_quality") == 0.0]
        assert subcooled
        assert all(z.get("dp_fric_Pa") is not None and z["dp_fric_Pa"] > 0.0 for z in subcooled)
        assert channel.pressure_drop is not None
        zone_sum = sum(float(z["dp_fric_Pa"]) for z in zones if z.get("dp_fric_Pa") is not None)
        assert channel.pressure_drop.dP_fric_Pa == pytest.approx(zone_sum)
        assert channel.pressure_drop.dP_fric_Pa > sum(
            float(z["dp_fric_Pa"]) for z in zones if z.get("flow_quality") not in (0.0, None)
        )
        joined = " ".join(channel.pressure_drop.notes)
        assert "single-phase friction" in joined


def test_th_solver_gravity_inputs_are_validated() -> None:
    mesh, power = _one_pin_water_mesh_and_power()
    with pytest.raises(THSolverError, match="non-zero"):
        solve_full_core_th(mesh, power, _water_inputs(gravity_direction=(0.0, 0.0, 0.0)))
    with pytest.raises(THSolverError, match=r"\[0"):
        solve_full_core_th(
            mesh, power, _water_inputs(inclination_from_vertical_deg=181.0)
        )
    scaled = solve_full_core_th(
        mesh, power, _water_inputs(gravity_direction=(0.0, 0.0, -2.0))
    )
    assert scaled.th_summary["provenance"]["gravity_direction"] == [0.0, 0.0, -1.0]
