"""M4-T16 tests: calculated MWt bounds, selection, coupling mode and notes."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import pytest

from physics.coupling.mwt_eval import scale_mapped_power, select_coupling_mode
from physics.power_conversion.mwt_bounds import (
    MWT_SELECTION_OPERATING,
    MWT_SELECTION_SAFE,
    MWtOverrideError,
    MWtSelectionError,
    calculate_mwt_bounds,
    reject_user_mwt_override,
    select_mwt_bound,
    select_mwt_mode,
)
from physics.tests.test_m4_t05_forced_convection import _power_field
from physics.tests.test_m4_t13_th_solver import (
    _two_pin_square_design,
    _water_inputs,
)
from physics.thermal_hydraulics.mesh import build_th_mesh
from physics.thermal_hydraulics.solver import FullCoreTHResult, solve_full_core_th

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULT_SCHEMA = REPO_ROOT / "docs" / "schemas" / "result_summary.schema.json"
BOUNDS_SCHEMA = REPO_ROOT / "docs" / "schemas" / "mwt_bounds.schema.json"

# Stub physics used only to exercise the search. MDNBR = 6.0e4 / P_W, so
# MDNBR = 1.50 at 4.0e4 W and MDNBR = 1.30 at 6.0e4 / 1.30 W.
_STUB_DNBR_NUMERATOR_W = 6.0e4
_STUB_FUEL_SLOPE_K_PER_W = 1.0 / 200.0
_STUB_CLAD_SLOPE_K_PER_W = 1.0 / 2000.0
_STUB_COOLANT_SLOPE_K_PER_W = 1.0 / 4000.0


def _design() -> dict[str, Any]:
    design = _two_pin_square_design()
    design["power_conversion"] = {
        "mwt_selection": "max_operating_mwt",
        "coupling_mode": "one_way",
    }
    return design


def _stub_th_solver(mesh, power, inputs, **kwargs):
    del kwargs
    total = float(power.core_thermal_power_W)
    mdnbr = _STUB_DNBR_NUMERATOR_W / total
    t_fuel = 560.0 + total * _STUB_FUEL_SLOPE_K_PER_W
    t_clad = 560.0 + total * _STUB_CLAD_SLOPE_K_PER_W
    t_cool = 553.0 + total * _STUB_COOLANT_SLOPE_K_PER_W
    fuel_rows = []
    clad_rows = []
    coolant_rows = []
    for column in mesh.columns:
        for cell in mesh.cells:
            if cell.channel_id != column.channel_id:
                continue
            fuel_rows.append(
                {"channel_id": column.channel_id, "axial_zone": cell.axial_zone, "T_K": t_fuel}
            )
            clad_rows.append(
                {"channel_id": column.channel_id, "axial_zone": cell.axial_zone, "T_K": t_clad}
            )
            coolant_rows.append(
                {"channel_id": column.channel_id, "axial_zone": cell.axial_zone, "T_K": t_cool}
            )
    summary = {
        "accuracy_tier": inputs.accuracy_tier,
        "temperature_fields": {
            "fuel": fuel_rows,
            "clad": clad_rows,
            "coolant": coolant_rows,
            "structure": [{"source": "declared_structure_temperature_K", "T_K": 600.0}],
        },
        "mdnbr": mdnbr,
        "mcpr": None,
        "usable_for_final_margins": True,
        "margin_usability_reasons": [],
        "regimes_present": ["forced_convection"],
        "unvalidated_loop_solver": inputs.flow_mode == "natural",
    }
    if summary["unvalidated_loop_solver"]:
        summary["usable_for_final_margins"] = False
        summary["margin_usability_reasons"] = ["unvalidated loop solver"]
    return FullCoreTHResult(
        th_summary=summary,
        plot_data={},
        channels=(),
        usable_for_final_margins=bool(summary["usable_for_final_margins"]),
        accuracy_tier=inputs.accuracy_tier,
        provenance={},
    )


def _mesh_and_power():
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 20.0e3 for c in mesh.columns})
    return mesh, power


def _search_kw() -> dict[str, Any]:
    return {
        "search_relative_tolerance": 1.0e-3,
        "search_max_bisection_iterations": 24,
        "search_max_bracket_expansions": 16,
        "th_solver": _stub_th_solver,
    }


def test_mwt_rejects_user_supplied_override() -> None:
    with pytest.raises(MWtOverrideError, match="rejected"):
        reject_user_mwt_override(12.5)
    with pytest.raises(MWtOverrideError, match="rejected"):
        reject_user_mwt_override({"mwt_override": 3400.0})
    with pytest.raises(MWtOverrideError, match="rejected"):
        select_mwt_mode(3400.0)
    mesh, power = _mesh_and_power()
    with pytest.raises(MWtOverrideError, match="rejected"):
        calculate_mwt_bounds(
            design=_design(),
            th_inputs=_water_inputs(),
            reference_power=power,
            mesh=mesh,
            user_mwt_override=100.0,
            **_search_kw(),
        )
    design = _design()
    design["power_conversion"]["thermal_power_MWt"] = 10.0
    with pytest.raises(MWtOverrideError, match="rejected"):
        calculate_mwt_bounds(
            design=design,
            th_inputs=_water_inputs(),
            reference_power=power,
            mesh=mesh,
            **_search_kw(),
        )


def test_mwt_selection_only_max_operating_or_max_safe() -> None:
    assert select_mwt_mode("max_operating") == MWT_SELECTION_OPERATING
    assert select_mwt_mode("max_safe") == MWT_SELECTION_SAFE
    assert select_mwt_mode("max_operating_mwt") == MWT_SELECTION_OPERATING
    assert select_mwt_mode("max_safe_mwt") == MWT_SELECTION_SAFE
    with pytest.raises(MWtSelectionError):
        select_mwt_mode("user_power")
    mesh, power = _mesh_and_power()
    bounds = calculate_mwt_bounds(
        design=_design(),
        th_inputs=_water_inputs(),
        reference_power=power,
        mesh=mesh,
        mwt_selection="max_safe",
        **_search_kw(),
    )
    chosen = select_mwt_bound(bounds, "max_operating")
    assert chosen["bound"] == MWT_SELECTION_OPERATING
    assert bounds["selected"]["bound"] == MWT_SELECTION_SAFE
    assert bounds["user_mwt_override_accepted"] is False


def test_mwt_default_coupling_is_one_way() -> None:
    assert select_coupling_mode(None) == "one_way"
    mesh, power = _mesh_and_power()
    design = _design()
    design["power_conversion"].pop("coupling_mode")
    bounds = calculate_mwt_bounds(
        design=design,
        th_inputs=_water_inputs(),
        reference_power=power,
        mesh=mesh,
        **_search_kw(),
    )
    assert bounds["coupling_mode"] == "one_way"
    assert bounds["default_coupling_mode"] == "one_way"
    assert bounds["max_operating"]["coupling_mode"] == "one_way"


def test_mwt_two_way_uses_picard_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    # Load the model builder before Picard so the M4-T14 distributed import cycle
    # is already resolved.
    from physics.neutronics.model_builder import build_full_core_openmc_model

    del build_full_core_openmc_model
    mesh, power = _mesh_and_power()
    calls: list[float] = []

    def fake_picard(config):
        calls.append(float(config.thermal_power_W))
        scaled = scale_mapped_power(power, float(config.thermal_power_W))
        th = _stub_th_solver(mesh, scaled, config.th_inputs)
        return SimpleNamespace(
            run_id=config.run_id,
            status="completed",
            converged=True,
            verified=True,
            verified_reason="stub Picard",
            iterations=2,
            history=[],
            coupling_summary={"converged": True},
            th_summary=th.th_summary,
            keff={"mean": 1.0, "std_dev": 1.0e-5, "six_sigma": 6.0e-5},
            usable_for_final_margins=True,
            gravity_direction=(0.0, 0.0, -1.0),
        )

    monkeypatch.setattr("physics.coupling.picard.run_picard_coupling", fake_picard)
    picard_config = SimpleNamespace(
        thermal_power_W=40.0e3,
        eigenvalue=SimpleNamespace(thermal_power_W=40.0e3, tally_config=None),
        th_inputs=_water_inputs(),
        run_id="mwt_picard",
    )

    def _replace_config(config, candidate_power_W):
        return SimpleNamespace(
            thermal_power_W=candidate_power_W,
            eigenvalue=SimpleNamespace(thermal_power_W=candidate_power_W, tally_config=None),
            th_inputs=config.th_inputs,
            run_id=config.run_id,
        )

    monkeypatch.setattr(
        "physics.coupling.mwt_eval._picard_config_at_power",
        _replace_config,
    )
    bounds = calculate_mwt_bounds(
        design=_design(),
        th_inputs=_water_inputs(),
        reference_power=power,
        mesh=mesh,
        coupling_mode="two_way",
        picard_config=picard_config,
        **_search_kw(),
    )
    assert bounds["coupling_mode"] == "two_way"
    assert calls
    assert bounds["max_operating"]["available"] is True
    assert "two-way" in bounds["max_operating"]["explanatory_note"]


def test_mwt_operating_and_safe_bounds_from_stub_limits() -> None:
    mesh, power = _mesh_and_power()
    bounds = calculate_mwt_bounds(
        design=_design(),
        th_inputs=_water_inputs(),
        reference_power=power,
        mesh=mesh,
        **_search_kw(),
    )
    operating = bounds["max_operating"]
    safe = bounds["max_safe"]
    assert operating["available"] is True
    assert safe["available"] is True
    # Operating DNBR threshold 1.50: P = 6.0e4 / 1.50 = 4.0e4 W = 0.04 MWt
    assert operating["mwt"] == pytest.approx(0.04, rel=2.0e-3)
    # Safe DNBR limit 1.30: P = 6.0e4 / 1.30 W
    assert safe["mwt"] == pytest.approx((6.0e4 / 1.30) / 1.0e6, rel=2.0e-3)
    assert safe["mwt"] > operating["mwt"]
    assert operating["governing_constraint"]["role"] == "dnbr"
    assert operating["governing_constraint"]["threshold"] == 1.50
    assert safe["governing_constraint"]["threshold"] == 1.30
    assert "normal_operating" in operating["active_limit_tiers"]
    assert "design_basis_accident" in safe["active_limit_tiers"]
    assert "melting_boiling_freezing" in safe["active_limit_tiers"]


def test_mwt_data_gap_does_not_invent_normal_operating_limits() -> None:
    mesh, power = _mesh_and_power()
    bounds = calculate_mwt_bounds(
        design=_design(),
        th_inputs=_water_inputs(),
        reference_power=power,
        mesh=mesh,
        **_search_kw(),
    )
    operating = bounds["max_operating"]
    gap_ids = {gap.get("material_id") for gap in operating["data_gaps"]}
    assert "fuel.uo2" in gap_ids
    assert "clad.zircaloy_4" in gap_ids
    assert operating["limited_by_available_cited_limits"] is True
    assert operating["usable_for_final_margins"] is False
    invented = [
        c
        for c in operating["constraints"]
        if c.get("material_id") in {"fuel.uo2", "clad.zircaloy_4"}
        and c.get("tier") == "normal_operating"
        and c.get("available")
    ]
    assert invented == []


def test_mwt_explanatory_note_carries_required_fields() -> None:
    mesh, power = _mesh_and_power()
    bounds = calculate_mwt_bounds(
        design=_design(),
        th_inputs=_water_inputs(),
        reference_power=power,
        mesh=mesh,
        **_search_kw(),
    )
    for key in ("max_operating", "max_safe"):
        note = bounds[key]["explanatory_note"]
        assert "Assumptions:" in note
        assert "Active limit tiers:" in note
        assert "Governing limiting constraint:" in note
        assert "Coupling mode:" in note
        assert "Data gaps:" in note
        assert bounds[key]["assumptions"]
        assert bounds[key]["search"]["method"] == "bracketed_bisection"
        assert bounds[key]["search"]["kind"] == "numerical_settings_not_physics_values"


def test_mwt_bounds_update_when_design_or_flow_changes() -> None:
    mesh, power = _mesh_and_power()
    first = calculate_mwt_bounds(
        design=_design(),
        th_inputs=_water_inputs(),
        reference_power=power,
        mesh=mesh,
        **_search_kw(),
    )

    def tighter_flow_solver(mesh, power, inputs, **kwargs):
        result = _stub_th_solver(mesh, power, inputs, **kwargs)
        # Lower flow is represented here by a lower DNBR numerator.
        scale = float(inputs.total_mass_flow_kg_s) / 0.64
        result.th_summary["mdnbr"] = float(result.th_summary["mdnbr"]) * scale
        return result

    second = calculate_mwt_bounds(
        design=_design(),
        th_inputs=_water_inputs(total_mass_flow_kg_s=0.32),
        reference_power=power,
        mesh=mesh,
        th_solver=tighter_flow_solver,
        search_relative_tolerance=1.0e-3,
        search_max_bisection_iterations=24,
        search_max_bracket_expansions=16,
    )
    assert first["design_fingerprint"] != second["design_fingerprint"]
    assert second["max_operating"]["mwt"] < first["max_operating"]["mwt"]


def test_mwt_t09_unvalidated_flag_propagates() -> None:
    mesh, power = _mesh_and_power()
    bounds = calculate_mwt_bounds(
        design=_design(),
        th_inputs=_water_inputs(flow_mode="natural", total_mass_flow_kg_s=0.64),
        reference_power=power,
        mesh=mesh,
        **_search_kw(),
    )
    assert bounds["max_operating"]["usable_for_final_margins"] is False
    assert any("unvalidated loop solver" in note for note in bounds["max_operating"]["notes"])
    assert "unvalidated loop solver" in bounds["max_operating"]["explanatory_note"]


def test_mwt_real_th_fixture_one_way_operating_bound() -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 20.0e3 for c in mesh.columns})
    bounds = calculate_mwt_bounds(
        design=_design(),
        th_inputs=_water_inputs(),
        reference_power=power,
        mesh=mesh,
        th_solver=solve_full_core_th,
        search_relative_tolerance=2.0e-2,
        search_max_bisection_iterations=8,
        search_max_bracket_expansions=6,
        mwt_selection="max_operating",
    )
    operating = bounds["max_operating"]
    safe = bounds["max_safe"]
    assert operating["available"] is True
    assert safe["available"] is True
    assert operating["mwt"] > 0.0
    assert safe["mwt"] >= operating["mwt"]
    assert operating["mdnbr"] >= 1.50
    assert operating["governing_constraint"]["role"] == "dnbr"
    assert operating["explanatory_note"]
    assert operating["limited_by_available_cited_limits"] is True
    assert operating["usable_for_final_margins"] is False
    assert bounds["selected"]["bound"] == MWT_SELECTION_OPERATING
    schema = json.loads(BOUNDS_SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(bounds, schema)
    result_schema = json.loads(RESULT_SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(
        {
            "schema_version": "1.0.0",
            "run_id": "mwt_fixture",
            "status": "completed",
            "verified": {"value": False, "reason": "MWt fixture"},
            "accuracy_tier": "screening",
            "th_summary": {
                "accuracy_tier": "screening",
                "temperature_fields": {
                    "fuel": [],
                    "clad": [],
                    "coolant": [],
                    "structure": [],
                },
                "usable_for_final_margins": False,
                "margin_usability_reasons": ["fixture"],
                "provenance": {"computed_by": "fixture"},
            },
            "power_conversion": bounds,
        },
        result_schema,
    )
