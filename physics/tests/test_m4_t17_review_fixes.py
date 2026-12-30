"""M4-T21b regression tests for the M4-T20 power-conversion review addendum."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from physics.power_conversion.errors import (
    CycleBalanceError,
    HeatCapacityLimitError,
    MissingPowerConversionInputError,
    PowerConversionError,
)
from physics.power_conversion.properties import require_coolprop, state_from_hP
from physics.power_conversion.solver import solve_power_conversion
from physics.tests.test_m4_t17_combined_indirect import _eta as _c_eta
from physics.tests.test_m4_t17_combined_indirect import _num as _c_num
from physics.tests.test_m4_t17_power_conversion import (
    _brayton_he_design,
    _num,
    _rankine_design,
    _sco2_recuperated_design,
)

# Baseline single-heater fixture results from the M4-T17 implementation.
_RANKINE_NET_MWE = 47.10620416220441
_HE_NET_MWE = 40.12299841917214
_SCO2_NET_MWE = 11.582246411231298
REPO_ROOT = Path(__file__).resolve().parents[2]
DESIGN_SCHEMA = REPO_ROOT / "docs" / "schemas" / "design.schema.json"


def _reheater() -> dict[str, Any]:
    return {
        "component_id": "reheater1",
        "component_type": "heater",
        "pressure_drop_Pa": _num(0.0),
    }


def _combined_design(primary_mass_flow: float = 80.0) -> dict[str, Any]:
    return {
        "power_conversion": {
            "thermodynamic_cycle": "combined_indirect",
            "working_fluid": "H2O",
            "primary_fluid": "He",
            "mass_flow_kg_s": 40.0,
            "cycle_inlet": {"pressure_Pa": 1.0e4, "saturated_liquid": True},
            "primary_inlet": {
                "temperature_K": 1073.15,
                "pressure_Pa": 7.0e6,
                "mass_flow_kg_s": primary_mass_flow,
            },
            "motor_efficiency": _c_eta(0.96),
            "auxiliary_power_W": _c_num(1.0e5),
            "generator": {"component_id": "gen1", "efficiency": _c_eta(0.985)},
            "heat_sinks": [
                {
                    "heat_sink_id": "main_condenser_sink",
                    "heat_sink_type": "main_condenser",
                    "sink_temperature_K": 300.0,
                    "sink_pressure_Pa": 101325.0,
                }
            ],
            "components": [
                {
                    "component_id": "pump1",
                    "component_type": "pump",
                    "isentropic_efficiency": _c_eta(0.82),
                    "outlet_pressure_Pa": 6.0e6,
                },
                {
                    "component_id": "ihx1",
                    "component_type": "intermediate_heat_exchanger",
                    "effectiveness": _c_eta(0.90),
                    "pinch_K": _c_num(10.0),
                    "primary_pressure_drop_Pa": _c_num(5.0e4),
                    "secondary_pressure_drop_Pa": _c_num(1.5e5),
                },
                {
                    "component_id": "turbine1",
                    "component_type": "turbine",
                    "isentropic_efficiency": _c_eta(0.87),
                    "outlet_pressure_Pa": 1.0e4,
                },
                {
                    "component_id": "condenser1",
                    "component_type": "condenser",
                    "heat_sink_id": "main_condenser_sink",
                    "pressure_drop_Pa": _c_num(0.0),
                    "pinch_K": _c_num(3.0),
                    "outlet_state": "saturated_liquid",
                },
            ],
        }
    }


def _pipe(component_id: str) -> dict[str, Any]:
    return {
        "component_id": component_id,
        "component_type": "pipe",
        "length_m": 8.0,
        "hydraulic_diameter_m": 0.20,
        "flow_area_m2": 0.031415926535897934,
        "relative_roughness": 0.0001,
        "form_loss_coefficients": [],
        "heat_loss_model": "adiabatic",
        "heat_loss_citation": "M4-T17 verification fixture explicit input",
    }


def test_single_heater_fixtures_preserve_net_mwe() -> None:
    require_coolprop()
    rankine = solve_power_conversion(_rankine_design(), thermal_power_W=1.5e8)
    helium = solve_power_conversion(_brayton_he_design(), thermal_power_W=2.0e8)
    sco2 = solve_power_conversion(_sco2_recuperated_design(), thermal_power_W=8.0e7)
    assert rankine["net_MWe"] == pytest.approx(_RANKINE_NET_MWE)
    assert helium["net_MWe"] == pytest.approx(_HE_NET_MWE)
    assert sco2["net_MWe"] == pytest.approx(_SCO2_NET_MWE)
    assert rankine["balances"]["Q_in_W"] == pytest.approx(1.5e8)
    assert helium["balances"]["Q_in_W"] == pytest.approx(2.0e8)
    assert sco2["balances"]["Q_in_W"] == pytest.approx(8.0e7)
    assert rankine["usable_for_final_margins"] is True
    assert rankine["moisture_limit"]["status"] == "no_moisture_limit_supplied"


def test_reheater_without_split_is_refused_and_valid_split_does_not_double_count() -> None:
    require_coolprop()
    design = _rankine_design()
    design["power_conversion"]["components"].insert(2, _reheater())
    with pytest.raises((MissingPowerConversionInputError, PowerConversionError)):
        solve_power_conversion(design, thermal_power_W=1.5e8)

    design["power_conversion"]["components"][1]["heat_fraction"] = _num(0.90)
    design["power_conversion"]["components"][2]["heat_fraction"] = _num(0.10)
    result = solve_power_conversion(design, thermal_power_W=1.5e8)
    assert result["balances"]["Q_in_W"] == pytest.approx(1.5e8)
    heaters = [
        c
        for c in result["components"]
        if c["component_type"] in {"heater", "steam_generator", "boiler"}
    ]
    assert sum(float(c["Q_W"]) for c in heaters) == pytest.approx(1.5e8)
    assert result["heat_input"]["allocation_W"]["boiler1"] == pytest.approx(1.35e8)
    assert result["heat_input"]["allocation_W"]["reheater1"] == pytest.approx(1.5e7)
    assert result["thermal_efficiency_net"] < result["carnot"]["eta_carnot"]


def test_multiple_heat_sinks_without_splitter_are_refused() -> None:
    require_coolprop()
    design = _rankine_design()
    design["power_conversion"]["heat_sinks"].append(
        {
            "heat_sink_id": "district_sink",
            "heat_sink_type": "district_heat",
            "sink_temperature_K": 300.0,
            "sink_pressure_Pa": 101325.0,
            "split_fraction": _num(0.15),
        }
    )
    with pytest.raises(PowerConversionError, match="splitter"):
        solve_power_conversion(design, thermal_power_W=1.5e8)


def test_moisture_limit_violation_flags_and_blocks_final_margins() -> None:
    require_coolprop()
    design = _rankine_design()
    design["power_conversion"]["minimum_exhaust_quality"] = _num(0.90)
    result = solve_power_conversion(design, thermal_power_W=1.5e8)
    assert result["moisture_limit"]["status"] == "violated"
    assert result["usable_for_final_margins"] is False
    assert any(flag.get("flag") == "out_of_validity_range" for flag in result["flags"])


def test_saturated_liquid_boundary_is_not_two_phase() -> None:
    require_coolprop()
    from physics.power_conversion.properties import saturation_enthalpies

    sat = saturation_enthalpies("H2O", 1.0e4)
    state = state_from_hP("H2O", float(sat["h_f"]), 1.0e4, mass_flow_kg_s=50.0)
    assert state.phase == "saturated_liquid"
    assert state.quality == 0.0
    assert state.usable_for_final_margins is True
    assert state.out_of_validity_range is False


def test_one_joule_below_hf_is_liquid_not_two_phase() -> None:
    require_coolprop()
    from physics.power_conversion.properties import saturation_enthalpies

    for pressure in (1.0e4, 6.0e6):
        sat = saturation_enthalpies("H2O", pressure)
        state = state_from_hP("H2O", float(sat["h_f"]) - 1.0, pressure)
        assert state.phase == "liquid"
        assert state.quality is None
        assert state.usable_for_final_margins is True
        assert state.out_of_validity_range is False


def test_low_primary_flow_raises_capacity_limit() -> None:
    require_coolprop()
    with pytest.raises(HeatCapacityLimitError, match="capacity"):
        solve_power_conversion(_combined_design(primary_mass_flow=5.0), thermal_power_W=1.2e8)


def test_combined_ihx_reports_undelivered_heat_and_endpoint_pinch() -> None:
    require_coolprop()
    result = solve_power_conversion(_combined_design(), thermal_power_W=1.2e8)
    ihx = next(c for c in result["components"] if c["component_type"] == "intermediate_heat_exchanger")
    assert result["undelivered_reactor_heat_W"] == pytest.approx(0.0)
    assert ihx["pinch_check"]["kind"] == "endpoint_only"
    assert ihx["pinch_check"]["internal_two_phase_boiling_pinch"] == "deferred"
    assert "Q_max_primary_W" in ihx


def test_recuperated_pipe_honours_declared_placement() -> None:
    require_coolprop()
    design = _sco2_recuperated_design()
    components = design["power_conversion"]["components"]
    components.insert(1, _pipe("pipe_after_compressor"))
    result = solve_power_conversion(design, thermal_power_W=8.0e7)
    pipe = next(c for c in result["components"] if c["component_id"] == "pipe_after_compressor")
    compressor = next(c for c in result["components"] if c["component_type"] == "compressor")
    recup = next(c for c in result["components"] if c["component_type"] == "recuperator")
    assert pipe["inlet"]["pressure_Pa"] == pytest.approx(compressor["outlet"]["pressure_Pa"])
    assert recup["cold_inlet"]["pressure_Pa"] == pytest.approx(pipe["outlet"]["pressure_Pa"])
    cooler = next(c for c in result["components"] if c["component_type"] == "cooler")
    assert cooler["inlet"]["pressure_Pa"] == pytest.approx(recup["hot_outlet"]["pressure_Pa"])


def test_heat_split_must_sum_to_thermal_power() -> None:
    require_coolprop()
    design = _rankine_design()
    design["power_conversion"]["components"].insert(2, _reheater())
    design["power_conversion"]["components"][1]["heat_fraction"] = _num(0.50)
    design["power_conversion"]["components"][2]["heat_fraction"] = _num(0.40)
    with pytest.raises(CycleBalanceError, match="heat split"):
        solve_power_conversion(design, thermal_power_W=1.5e8)


def test_cycle_closure_mismatch_is_named_as_closure() -> None:
    require_coolprop()
    design = _rankine_design()
    design["power_conversion"]["components"][3]["outlet_state"] = "temperature"
    design["power_conversion"]["components"][3]["outlet_temperature_K"] = 310.0
    with pytest.raises(CycleBalanceError, match="cycle did not close"):
        solve_power_conversion(design, thermal_power_W=1.5e8)

    design = _rankine_design()
    design["power_conversion"]["components"][2]["outlet_pressure_Pa"] = 2.0e4
    with pytest.raises(CycleBalanceError, match="cycle did not close"):
        solve_power_conversion(design, thermal_power_W=1.5e8)


def test_combined_indirect_reheater_is_refused_as_unsupported() -> None:
    require_coolprop()
    design = _combined_design()
    design["power_conversion"]["components"].insert(2, _reheater())
    design["power_conversion"]["components"][1]["heat_fraction"] = _num(0.90)
    design["power_conversion"]["components"][2]["heat_fraction"] = _num(0.10)
    with pytest.raises(PowerConversionError, match="does not support a secondary reheater"):
        solve_power_conversion(design, thermal_power_W=1.2e8)


def test_design_schema_accepts_heat_split_and_moisture_fields() -> None:
    schema = json.loads(DESIGN_SCHEMA.read_text(encoding="utf-8"))
    pc_schema = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        **schema["properties"]["power_conversion"],
    }
    design = _rankine_design()
    design["power_conversion"]["components"].insert(2, _reheater())
    design["power_conversion"]["components"][1]["heat_fraction"] = _num(0.90)
    design["power_conversion"]["components"][2]["heat_input_W"] = _num(1.5e7)
    design["power_conversion"]["minimum_exhaust_quality"] = _num(0.90)
    design["power_conversion"]["maximum_exhaust_moisture"] = _num(0.12)
    jsonschema.Draft202012Validator(pc_schema).validate(design["power_conversion"])
    component_schema = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        **schema["$defs"]["power_conversion_component"],
    }
    jsonschema.Draft202012Validator(component_schema).validate(
        design["power_conversion"]["components"][1]
    )
    jsonschema.Draft202012Validator(component_schema).validate(
        design["power_conversion"]["components"][2]
    )
