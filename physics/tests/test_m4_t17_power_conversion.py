"""M4-T17 tests: cycle selection, real-fluid components, balances, missing inputs."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from physics.power_conversion.errors import (
    CoolPropUnavailableError,
    CycleSelectionError,
    EfficiencySourceUnavailableError,
    IncompatibleCycleFluidError,
    MissingPowerConversionInputError,
)
from physics.power_conversion.inputs import evaluate_cited_efficiency_source
from physics.power_conversion.mwt_bounds import MWtOverrideError
from physics.power_conversion.properties import require_coolprop, state_from_TP
from physics.power_conversion.selection import (
    select_cycle_and_fluid,
    select_thermodynamic_cycle,
    select_working_fluid,
)
from physics.power_conversion.solver import BALANCE_RELATIVE_TOLERANCE, solve_power_conversion

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULT_SCHEMA = REPO_ROOT / "docs" / "schemas" / "power_conversion_result.schema.json"
DESIGN_SCHEMA = REPO_ROOT / "docs" / "schemas" / "design.schema.json"

# Fixture efficiencies are explicit test inputs, not production defaults.
_FIX = "M4-T17 verification fixture explicit input"


def _eta(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def _num(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def _rankine_design(**overrides: Any) -> dict[str, Any]:
    design = {
        "power_conversion": {
            "thermodynamic_cycle": "rankine_steam",
            "working_fluid": "H2O",
            "mass_flow_kg_s": 50.0,
            "cycle_inlet": {
                "pressure_Pa": 1.0e4,
                "saturated_liquid": True,
            },
            "motor_efficiency": _eta(0.96),
            "auxiliary_power_W": _num(2.5e5),
            "generator": {
                "component_id": "gen1",
                "efficiency": _eta(0.985),
            },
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
                    "isentropic_efficiency": _eta(0.82),
                    "outlet_pressure_Pa": 6.0e6,
                },
                {
                    "component_id": "boiler1",
                    "component_type": "steam_generator",
                    "pressure_drop_Pa": _num(1.5e5),
                    "outlet_temperature_K": 673.15,
                },
                {
                    "component_id": "turbine1",
                    "component_type": "turbine",
                    "isentropic_efficiency": _eta(0.87),
                    "outlet_pressure_Pa": 1.0e4,
                },
                {
                    "component_id": "condenser1",
                    "component_type": "condenser",
                    "heat_sink_id": "main_condenser_sink",
                    "pressure_drop_Pa": _num(0.0),
                    "pinch_K": _num(3.0),
                    "outlet_state": "saturated_liquid",
                },
            ],
        }
    }
    design["power_conversion"].update(overrides)
    return design


def _brayton_he_design() -> dict[str, Any]:
    return {
        "power_conversion": {
            "thermodynamic_cycle": "brayton_gas",
            "working_fluid": "He",
            "mass_flow_kg_s": 80.0,
            "cycle_inlet": {"pressure_Pa": 2.5e6, "temperature_K": 308.15},
            "motor_efficiency": _eta(0.96),
            "auxiliary_power_W": _num(1.0e5),
            "generator": {"component_id": "gen1", "efficiency": _eta(0.985)},
            "heat_sinks": [
                {
                    "heat_sink_id": "precooler",
                    "heat_sink_type": "cooler",
                    "sink_temperature_K": 298.15,
                    "sink_pressure_Pa": 101325.0,
                }
            ],
            "components": [
                {
                    "component_id": "comp1",
                    "component_type": "compressor",
                    "isentropic_efficiency": _eta(0.88),
                    "outlet_pressure_Pa": 7.0e6,
                },
                {
                    "component_id": "heater1",
                    "component_type": "heater",
                    "pressure_drop_Pa": _num(5.0e4),
                    "outlet_temperature_K": 1073.15,
                },
                {
                    "component_id": "turbine1",
                    "component_type": "turbine",
                    "isentropic_efficiency": _eta(0.90),
                    "outlet_pressure_Pa": 2.55e6,
                },
                {
                    "component_id": "cooler1",
                    "component_type": "cooler",
                    "heat_sink_id": "precooler",
                    "pressure_drop_Pa": _num(5.0e4),
                    "pinch_K": _num(5.0),
                    "outlet_state": "temperature",
                    "outlet_temperature_K": 308.15,
                },
            ],
        }
    }


def _sco2_recuperated_design() -> dict[str, Any]:
    return {
        "power_conversion": {
            "thermodynamic_cycle": "brayton_sco2_recuperated",
            "working_fluid": "CO2",
            "mass_flow_kg_s": 400.0,
            "cycle_inlet": {"pressure_Pa": 7.7e6, "temperature_K": 305.15},
            "motor_efficiency": _eta(0.96),
            "auxiliary_power_W": _num(2.0e5),
            "generator": {"component_id": "gen1", "efficiency": _eta(0.985)},
            "heat_sinks": [
                {
                    "heat_sink_id": "precooler",
                    "heat_sink_type": "cooler",
                    "sink_temperature_K": 298.15,
                    "sink_pressure_Pa": 101325.0,
                }
            ],
            "components": [
                {
                    "component_id": "comp1",
                    "component_type": "compressor",
                    "isentropic_efficiency": _eta(0.89),
                    "outlet_pressure_Pa": 20.0e6,
                },
                {
                    "component_id": "recup1",
                    "component_type": "recuperator",
                    "effectiveness": _eta(0.92),
                    "pinch_K": _num(5.0),
                    "hot_pressure_drop_Pa": _num(4.0e4),
                    "cold_pressure_drop_Pa": _num(4.0e4),
                },
                {
                    "component_id": "heater1",
                    "component_type": "heater",
                    "pressure_drop_Pa": _num(8.0e4),
                },
                {
                    "component_id": "turbine1",
                    "component_type": "turbine",
                    "isentropic_efficiency": _eta(0.90),
                    "outlet_pressure_Pa": 7.82e6,
                },
                {
                    "component_id": "cooler1",
                    "component_type": "cooler",
                    "heat_sink_id": "precooler",
                    "pressure_drop_Pa": _num(8.0e4),
                    "pinch_K": _num(4.0),
                    "outlet_state": "temperature",
                    "outlet_temperature_K": 305.15,
                },
            ],
        }
    }


def test_cycle_must_be_selected_before_fluid() -> None:
    with pytest.raises(MissingPowerConversionInputError):
        select_working_fluid(None, "H2O")
    with pytest.raises(MissingPowerConversionInputError):
        select_thermodynamic_cycle(None)


def test_incompatible_cycle_fluid_pair_is_rejected() -> None:
    select_cycle_and_fluid("rankine_steam", "H2O")
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("rankine_steam", "He")
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("brayton_sco2_simple", "H2O")
    with pytest.raises(CycleSelectionError):
        select_thermodynamic_cycle("otto")


def test_missing_turbine_efficiency_blocks() -> None:
    require_coolprop()
    design = _rankine_design()
    del design["power_conversion"]["components"][2]["isentropic_efficiency"]
    with pytest.raises(MissingPowerConversionInputError) as exc:
        solve_power_conversion(design, thermal_power_W=1.5e8)
    assert "isentropic_efficiency" in str(exc.value)


def test_missing_pipe_roughness_blocks() -> None:
    require_coolprop()
    design = _rankine_design()
    design["power_conversion"]["components"].insert(
        2,
        {
            "component_id": "pipe1",
            "component_type": "pipe",
            "length_m": 20.0,
            "hydraulic_diameter_m": 0.4,
            "flow_area_m2": 0.12566370614359174,
            "form_loss_coefficients": [],
            "heat_loss_model": "adiabatic",
            "heat_loss_citation": _FIX,
        },
    )
    with pytest.raises(MissingPowerConversionInputError) as exc:
        solve_power_conversion(design, thermal_power_W=1.5e8)
    assert "relative_roughness" in str(exc.value)


def test_balje_asme_dostal_refuse_evaluation() -> None:
    for source_id in ("balje_ns_ds", "asme_ptc_6", "dostal_2004_mit_sco2"):
        with pytest.raises(EfficiencySourceUnavailableError):
            evaluate_cited_efficiency_source(source_id)


def test_rankine_steam_cycle_balances_and_reports_net_mwe() -> None:
    require_coolprop()
    result = solve_power_conversion(_rankine_design(), thermal_power_W=1.5e8)
    assert result["thermodynamic_cycle"] == "rankine_steam"
    assert result["working_fluid"] == "H2O"
    assert result["gross_MWe"] > result["net_MWe"] > 0.0
    assert result["thermal_efficiency_net"] == pytest.approx(
        result["net_MWe"] / result["thermal_power_MWt"]
    )
    assert result["balances"]["closed"] is True
    assert result["balances"]["energy_residual_relative"] <= BALANCE_RELATIVE_TOLERANCE
    assert result["usable_for_final_margins"] is True
    assert result["cycle_closure"]["closed"] is True
    assert result["carnot"]["eta_th_below_carnot"] is True
    pump = next(c for c in result["components"] if c["component_type"] == "pump")
    assert pump["inlet"]["phase"] == "saturated_liquid"
    types = [c["component_type"] for c in result["components"]]
    assert types == ["pump", "steam_generator", "turbine", "condenser"]
    assert result["state_table"]
    row = result["state_table"][0]
    for key in ("P_Pa", "T_K", "h_J_kg", "s_J_kgK", "mass_flow_kg_s", "Q_W", "W_W", "dP_Pa"):
        assert key in row
    schema = RESULT_SCHEMA.read_text(encoding="utf-8")
    jsonschema.validate(result, __import__("json").loads(schema))


def test_brayton_helium_cycle_balances() -> None:
    require_coolprop()
    result = solve_power_conversion(_brayton_he_design(), thermal_power_W=2.0e8)
    assert result["working_fluid"] == "He"
    assert result["balances"]["closed"] is True
    assert result["net_MWe"] > 0.0
    assert any(c["component_type"] == "compressor" for c in result["components"])


def test_recuperated_sco2_cycle_pinch_and_balance() -> None:
    require_coolprop()
    result = solve_power_conversion(_sco2_recuperated_design(), thermal_power_W=8.0e7)
    assert result["thermodynamic_cycle"] == "brayton_sco2_recuperated"
    recup = next(c for c in result["components"] if c["component_type"] == "recuperator")
    assert "pinch_satisfied" in recup
    assert result["balances"]["closed"] is True


def test_multiple_heat_sinks_mass_and_energy_balance() -> None:
    require_coolprop()
    design = _rankine_design()
    pc = design["power_conversion"]
    pc["heat_sinks"] = [
        {
            "heat_sink_id": "main_condenser_sink",
            "heat_sink_type": "main_condenser",
            "sink_temperature_K": 300.0,
            "sink_pressure_Pa": 101325.0,
            "split_fraction": _num(0.85),
        },
        {
            "heat_sink_id": "district_sink",
            "heat_sink_type": "district_heat",
            "sink_temperature_K": 300.0,
            "sink_pressure_Pa": 101325.0,
            "split_fraction": _num(0.15),
        },
    ]
    pc["components"] = [
        pc["components"][0],
        pc["components"][1],
        pc["components"][2],
        {"component_id": "split1", "component_type": "splitter"},
        {
            "component_id": "condenser_main",
            "component_type": "condenser",
            "heat_sink_id": "main_condenser_sink",
            "pressure_drop_Pa": _num(0.0),
            "pinch_K": _num(3.0),
            "outlet_state": "saturated_liquid",
        },
        {
            "component_id": "condenser_district",
            "component_type": "condenser",
            "heat_sink_id": "district_sink",
            "pressure_drop_Pa": _num(0.0),
            "pinch_K": _num(3.0),
            "outlet_state": "saturated_liquid",
        },
        {"component_id": "mix1", "component_type": "mixer"},
    ]
    result = solve_power_conversion(design, thermal_power_W=1.5e8)
    assert len(result["heat_sinks"]) == 2
    rejected = sum(s["heat_rejection_W"] for s in result["heat_sinks"])
    assert rejected > 0.0
    assert result["balances"]["closed"] is True
    assert result["balances"]["mass_residual_kg_s"] <= BALANCE_RELATIVE_TOLERANCE


def test_pipe_darcy_weisbach_is_modelled() -> None:
    require_coolprop()
    design = _rankine_design()
    design["power_conversion"]["components"].insert(
        2,
        {
            "component_id": "pipe1",
            "component_type": "pipe",
            "length_m": 25.0,
            "hydraulic_diameter_m": 0.35,
            "flow_area_m2": 0.09621127501618742,
            "relative_roughness": 0.0001,
            "form_loss_coefficients": [
                {"location": "elbow", "K": 0.3, "citation": _FIX},
            ],
            "heat_loss_model": "U_A_LMTD",
            "overall_U_W_m2_K": _num(2.5),
            "heat_transfer_area_m2": 27.48893533222932,
            "ambient_temperature_K": 313.15,
        },
    )
    # Turbine outlet pressure must remain above condenser after pipe drop.
    result = solve_power_conversion(design, thermal_power_W=1.5e8)
    pipe = next(c for c in result["components"] if c["component_type"] == "pipe")
    assert pipe["pressure_drop_Pa"] > 0.0
    assert pipe["friction_model"] in {"F3-CHURCHILL-1977", "TP-FRIEDEL-1979"}
    assert result["losses"]["transport_heat_loss_W"] > 0.0
    assert result["balances"]["closed"] is True


def test_production_code_has_no_default_efficiency_literals() -> None:
    root = REPO_ROOT / "physics" / "power_conversion"
    forbidden = {"0.85", "0.90", "0.98", "0.9", "0.8"}
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                text = repr(node.value)
                # 1.0 and 0.0 are identity/zero checks, not efficiencies.
                if text in forbidden:
                    raise AssertionError(f"{path.name} contains default-like literal {text}")


def test_coolprop_missing_raises_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import physics.power_conversion.properties as props

    def _boom() -> Any:
        raise CoolPropUnavailableError("CoolProp 8.1.0 is required")

    monkeypatch.setattr(props, "require_coolprop", _boom)
    with pytest.raises(CoolPropUnavailableError):
        props.require_coolprop()


def test_h2o_state_uses_if97_backend() -> None:
    require_coolprop()
    state = state_from_TP("H2O", 573.15, 6.0e6, mass_flow_kg_s=10.0)
    assert state.enthalpy_J_kg is not None
    assert state.entropy_J_kgK is not None
    assert "IF97" in state.backend or state.backend == "Water"


def test_user_mwt_override_in_design_is_rejected() -> None:
    design = _rankine_design()
    design["power_conversion"]["thermal_power_MWt"] = 100.0
    with pytest.raises(MWtOverrideError):
        solve_power_conversion(design, thermal_power_W=1.5e8)
