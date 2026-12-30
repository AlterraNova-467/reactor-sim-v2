"""M5-T15 tests: true combined cycle with Brayton topping, HRSG and Rankine bottoming."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from CoolProp.CoolProp import PropsSI

from physics.power_conversion.errors import (
    CycleFluidOutOfRangeError,
    CycleSelectionError,
    IncompatibleCycleFluidError,
    MissingPowerConversionInputError,
    SecondLawViolationError,
)
from physics.power_conversion.orc import ORC_FLUID_IDS, orc_coolprop_limits
from physics.power_conversion.properties import require_coolprop
from physics.power_conversion.selection import (
    compatibility_record,
    select_combined_cycle_fluids,
    select_cycle_and_fluid,
    select_thermodynamic_cycle,
)
from physics.power_conversion.solver import BALANCE_RELATIVE_TOLERANCE, solve_power_conversion
from physics.tests.test_m4_t17_combined_indirect import test_combined_indirect_helium_to_steam
from physics.tests.test_m4_t17_power_conversion import _brayton_he_design, _rankine_design

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPAT_PATH = REPO_ROOT / "data" / "power_conversion" / "cycle_fluid_compatibility.json"

# Fixture efficiencies are explicit test inputs, not production defaults.
_FIX = "M5-T15 verification fixture explicit input"
_HE_THERMAL_POWER_W = 2.0e8
_AIR_THERMAL_POWER_W = 8.0e7


def _eta(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def _num(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def _combined_design(
    topping_fluid: str = "He",
    bottoming_fluid: str = "H2O",
    **hrsg_overrides: Any,
) -> dict[str, Any]:
    if topping_fluid == "Air":
        topping_inlet = {"pressure_Pa": 5.0e5, "temperature_K": 320.0}
        compressor_p = 2.0e6
        heater_t = 1100.0
        heater_dp = 2.0e4
        turbine_p = 5.2e5
        cooler_t = 320.0
        cooler_dp = 1.0e4
        cooler_pinch = 5.0
        cooler_sink_t = 298.15
    elif topping_fluid == "CO2":
        topping_inlet = {"pressure_Pa": 2.5e6, "temperature_K": 320.0}
        compressor_p = 7.0e6
        heater_t = 1073.15
        heater_dp = 5.0e4
        turbine_p = 2.55e6
        cooler_t = 320.0
        cooler_dp = 4.0e4
        cooler_pinch = 5.0
        cooler_sink_t = 298.15
    else:
        topping_inlet = {"pressure_Pa": 2.5e6, "temperature_K": 308.15}
        compressor_p = 7.0e6
        heater_t = 1073.15
        heater_dp = 5.0e4
        turbine_p = 2.55e6
        cooler_t = 308.15
        cooler_dp = 4.0e4
        cooler_pinch = 5.0
        cooler_sink_t = 298.15

    if bottoming_fluid == "H2O":
        bottoming_inlet = {"pressure_Pa": 1.0e4, "saturated_liquid": True}
        pump_p = 6.0e6
        steam_t = 673.15
        condenser_sink_t = 300.0
        condenser_pinch = 3.0
        turbine_out_p = 1.0e4
    else:
        limits = orc_coolprop_limits(bottoming_fluid)
        p_crit = limits["p_critical_Pa"]
        p_cond = 0.08 * p_crit
        p_evap = 0.35 * p_crit
        t_sat_cond = float(PropsSI("T", "P", p_cond, "Q", 0.0, bottoming_fluid))
        t_dew_evap = float(PropsSI("T", "P", p_evap, "Q", 1.0, bottoming_fluid))
        steam_t = min(t_dew_evap + 20.0, limits["Tmax_K"] - 1.0)
        bottoming_inlet = {"pressure_Pa": p_cond, "saturated_liquid": True}
        pump_p = p_evap
        condenser_sink_t = t_sat_cond - 15.0
        condenser_pinch = 3.0
        turbine_out_p = p_cond

    # Approach is an explicit fixture input. Air/ORC economizer duty is larger
    # than Air/H2O at the same pinch, so the Air/ORC fixture uses a larger
    # cited approach so the stack stays hotter than the bottoming inlet.
    approach_K = 40.0 if topping_fluid == "Air" and bottoming_fluid != "H2O" else 5.0
    hrsg = {
        "component_id": "hrsg1",
        "pinch_K": _num(10.0),
        "approach_K": _num(approach_K),
        "gas_pressure_drop_Pa": _num(1.0e4),
        "fluid_pressure_drop_Pa": _num(1.0e5),
        "steam_outlet_temperature_K": steam_t,
    }
    hrsg.update(hrsg_overrides)
    return {
        "power_conversion": {
            "thermodynamic_cycle": "combined_cycle",
            "topping_fluid": topping_fluid,
            "bottoming_fluid": bottoming_fluid,
            "motor_efficiency": _eta(0.96),
            "auxiliary_power_W": _num(1.0e5),
            "generator": {"component_id": "gen1", "efficiency": _eta(0.985)},
            "heat_sinks": [
                {
                    "heat_sink_id": "topping_cooler_sink",
                    "heat_sink_type": "cooler",
                    "sink_temperature_K": cooler_sink_t,
                    "sink_pressure_Pa": 101325.0,
                },
                {
                    "heat_sink_id": "bottoming_condenser_sink",
                    "heat_sink_type": "main_condenser",
                    "sink_temperature_K": condenser_sink_t,
                    "sink_pressure_Pa": 101325.0,
                },
            ],
            "topping": {
                "cycle_inlet": topping_inlet,
                "components": [
                    {
                        "component_id": "comp1",
                        "component_type": "compressor",
                        "isentropic_efficiency": _eta(0.88),
                        "outlet_pressure_Pa": compressor_p,
                    },
                    {
                        "component_id": "heater1",
                        "component_type": "heater",
                        "pressure_drop_Pa": _num(heater_dp),
                        "outlet_temperature_K": heater_t,
                    },
                    {
                        "component_id": "turbine_top",
                        "component_type": "turbine",
                        "isentropic_efficiency": _eta(0.90),
                        "outlet_pressure_Pa": turbine_p,
                    },
                    {
                        "component_id": "cooler1",
                        "component_type": "cooler",
                        "heat_sink_id": "topping_cooler_sink",
                        "pressure_drop_Pa": _num(cooler_dp),
                        "pinch_K": _num(cooler_pinch),
                        "outlet_state": "temperature",
                        "outlet_temperature_K": cooler_t,
                    },
                ],
            },
            "bottoming": {
                "cycle_inlet": bottoming_inlet,
                "components": [
                    {
                        "component_id": "pump1",
                        "component_type": "pump",
                        "isentropic_efficiency": _eta(0.82),
                        "outlet_pressure_Pa": pump_p,
                    },
                    {
                        "component_id": "turbine_bot",
                        "component_type": "turbine",
                        "isentropic_efficiency": _eta(0.87),
                        "outlet_pressure_Pa": turbine_out_p,
                    },
                    {
                        "component_id": "condenser1",
                        "component_type": "condenser",
                        "heat_sink_id": "bottoming_condenser_sink",
                        "pressure_drop_Pa": _num(0.0),
                        "pinch_K": _num(condenser_pinch),
                        "outlet_state": "saturated_liquid",
                    },
                ],
            },
            "hrsg": hrsg,
        }
    }


def _thermal_power(topping_fluid: str) -> float:
    return _AIR_THERMAL_POWER_W if topping_fluid == "Air" else _HE_THERMAL_POWER_W


def _coolprop_name(fluid: str) -> str:
    return {
        "He": "Helium",
        "CO2": "CarbonDioxide",
        "H2O": "Water",
        "Air": "Air",
        "R245fa": "R245fa",
        "Toluene": "Toluene",
        "Isopentane": "Isopentane",
        "n-Pentane": "n-Pentane",
    }[fluid]


def test_selection_accepts_valid_pairs_and_rejects_invalid_ones() -> None:
    assert select_thermodynamic_cycle("combined_cycle") == "combined_cycle"
    assert select_thermodynamic_cycle("combined") == "combined_indirect"
    for topping, bottoming in (("He", "H2O"), ("Air", "water"), ("Air", "R245fa"), ("CO2", "H2O")):
        selected = select_combined_cycle_fluids("combined_cycle", topping, bottoming)
        assert selected["thermodynamic_cycle"] == "combined_cycle"
        assert selected["topping_fluid"] in {"He", "Air", "CO2"}
        assert selected["bottoming_fluid"] in {"H2O", "R245fa"}
    via_pair = select_cycle_and_fluid(
        "combined_cycle",
        None,
        topping_fluid="He",
        bottoming_fluid="H2O",
    )
    assert via_pair["topping_fluid"] == "He"
    assert via_pair["bottoming_fluid"] == "H2O"
    with pytest.raises(IncompatibleCycleFluidError):
        select_combined_cycle_fluids("combined_cycle", "R245fa", "H2O")
    with pytest.raises(IncompatibleCycleFluidError):
        select_combined_cycle_fluids("combined_cycle", "Air", "Air")
    with pytest.raises(IncompatibleCycleFluidError):
        select_combined_cycle_fluids("combined_cycle", "H2O", "H2O")
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("combined_indirect", "Air", primary_fluid="He")
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("combined_indirect", "R245fa", primary_fluid="He")
    indirect = select_cycle_and_fluid("combined_indirect", "H2O", primary_fluid="He")
    assert indirect["thermodynamic_cycle"] == "combined_indirect"
    with pytest.raises(CycleSelectionError):
        select_combined_cycle_fluids("combined_indirect", "He", "H2O")


def test_combined_cycle_solves_and_energy_balances_close_against_coolprop() -> None:
    require_coolprop()
    result = solve_power_conversion(
        _combined_design("He", "H2O"), thermal_power_W=_HE_THERMAL_POWER_W
    )
    assert result["thermodynamic_cycle"] == "combined_cycle"
    assert result["working_fluid"] == "He"
    cc = result["balances"]["combined_cycle"]
    assert result["balances"]["closed"] is True
    assert result["balances"]["energy_residual_relative"] <= BALANCE_RELATIVE_TOLERANCE
    q_reactor = float(result["thermal_power_W"])
    w_top = float(cc["topping_net_work_W"])
    w_bot = float(cc["bottoming_net_work_W"])
    w_comb = float(cc["combined_net_work_W"])
    q_hrsg = float(cc["hrsg_duty_W"])
    q_cooler = float(cc["topping_cooler_heat_rejection_W"])
    q_stack = float(cc["stack_heat_rejection_W"])
    q_cond = float(cc["bottoming_condenser_heat_rejection_W"])
    assert w_comb == pytest.approx(w_top + w_bot, rel=BALANCE_RELATIVE_TOLERANCE)
    assert q_reactor == pytest.approx(
        w_comb + q_cooler + q_stack + q_cond, rel=BALANCE_RELATIVE_TOLERANCE
    )
    assert q_reactor == pytest.approx(w_top + q_hrsg + q_cooler, rel=BALANCE_RELATIVE_TOLERANCE)
    assert q_hrsg == pytest.approx(w_bot + q_cond, rel=BALANCE_RELATIVE_TOLERANCE)

    hrsg = next(c for c in result["components"] if c["component_type"] == "hrsg")
    gas_in = hrsg["gas_inlet"]
    gas_out = hrsg["gas_outlet"]
    fluid_in = hrsg["fluid_inlet"]
    fluid_out = hrsg["fluid_outlet"]
    he = _coolprop_name("He")
    water = "IF97::Water"
    h_gas_in = float(PropsSI("H", "H", float(gas_in["enthalpy_J_kg"]), "P", float(gas_in["pressure_Pa"]), he))
    h_gas_out = float(
        PropsSI("H", "H", float(gas_out["enthalpy_J_kg"]), "P", float(gas_out["pressure_Pa"]), he)
    )
    h_fluid_in = float(
        PropsSI("H", "H", float(fluid_in["enthalpy_J_kg"]), "P", float(fluid_in["pressure_Pa"]), water)
    )
    h_fluid_out = float(
        PropsSI("H", "H", float(fluid_out["enthalpy_J_kg"]), "P", float(fluid_out["pressure_Pa"]), water)
    )
    q_gas = float(hrsg["gas_mass_flow_kg_s"]) * (h_gas_in - h_gas_out)
    q_fluid = float(hrsg["fluid_mass_flow_kg_s"]) * (h_fluid_out - h_fluid_in)
    assert q_hrsg == pytest.approx(q_gas, rel=1.0e-8)
    assert q_hrsg == pytest.approx(q_fluid, rel=1.0e-8)
    t_gas_out = float(
        PropsSI("T", "H", float(gas_out["enthalpy_J_kg"]), "P", float(gas_out["pressure_Pa"]), he)
    )
    assert float(cc["stack_temperature_K"]) == pytest.approx(t_gas_out, rel=1.0e-8)
    assert result["usable_for_final_margins"] is False
    assert any(flag.get("flag") == "pending_nuclear_engineer_milestone_review" for flag in result["flags"])


@pytest.mark.parametrize(
    ("topping", "bottoming"),
    (("Air", "H2O"), ("Air", "R245fa")),
)
def test_air_topping_pairs_solve(topping: str, bottoming: str) -> None:
    require_coolprop()
    result = solve_power_conversion(
        _combined_design(topping, bottoming), thermal_power_W=_thermal_power(topping)
    )
    assert result["balances"]["closed"] is True
    assert result["balances"]["combined_cycle"]["bottoming_fluid"] == (
        "H2O" if bottoming == "H2O" else bottoming
    )


def test_hrsg_minimum_temperature_difference_meets_user_pinch() -> None:
    require_coolprop()
    design = _combined_design("He", "H2O")
    pinch = float(design["power_conversion"]["hrsg"]["pinch_K"]["value"])
    result = solve_power_conversion(design, thermal_power_W=_HE_THERMAL_POWER_W)
    hrsg = next(c for c in result["components"] if c["component_type"] == "hrsg")
    profile = hrsg["pinch_profile"]
    assert profile
    zones = {row["zone"] for row in profile}
    assert zones == {"economizer", "evaporator", "superheater"}
    min_delta = min(float(row["delta_T_K"]) for row in profile)
    assert min_delta >= pinch
    assert float(hrsg["min_delta_T_K"]) == pytest.approx(min_delta)
    he = _coolprop_name("He")
    water = "IF97::Water"
    coolprop_deltas = []
    for row in profile:
        t_gas = float(PropsSI("T", "H", float(row["h_gas_J_kg"]), "P", float(row["p_gas_Pa"]), he))
        t_fluid = float(
            PropsSI("T", "H", float(row["h_fluid_J_kg"]), "P", float(row["p_fluid_Pa"]), water)
        )
        coolprop_deltas.append(t_gas - t_fluid)
        assert t_gas - t_fluid >= pinch
    assert min(coolprop_deltas) >= pinch


def test_pinch_crossover_missing_inputs_and_out_of_range_fail_closed() -> None:
    require_coolprop()
    design = _combined_design("He", "H2O")
    design["power_conversion"]["hrsg"]["pinch_K"] = _num(400.0)
    with pytest.raises(SecondLawViolationError) as pinch:
        solve_power_conversion(design, thermal_power_W=_HE_THERMAL_POWER_W)
    assert pinch.value.payload["flag"] == "pinch_point_violated"
    assert pinch.value.payload["usable_for_final_margins"] is False

    design = _combined_design("He", "H2O")
    design["power_conversion"]["hrsg"]["steam_outlet_temperature_K"] = 900.0
    with pytest.raises(SecondLawViolationError) as cross:
        solve_power_conversion(design, thermal_power_W=_HE_THERMAL_POWER_W)
    assert cross.value.payload["flag"] in {"temperature_crossover", "pinch_point_violated"}
    assert cross.value.payload["usable_for_final_margins"] is False

    design = _combined_design("He", "H2O")
    del design["power_conversion"]["hrsg"]["pinch_K"]
    with pytest.raises(MissingPowerConversionInputError) as missing_pinch:
        solve_power_conversion(design, thermal_power_W=_HE_THERMAL_POWER_W)
    assert "pinch_K" in missing_pinch.value.missing_fields

    design = _combined_design("He", "H2O")
    del design["power_conversion"]["hrsg"]["approach_K"]
    with pytest.raises(MissingPowerConversionInputError) as missing_approach:
        solve_power_conversion(design, thermal_power_W=_HE_THERMAL_POWER_W)
    assert "approach_K" in missing_approach.value.missing_fields

    limits = orc_coolprop_limits("R245fa")
    design = _combined_design("Air", "R245fa")
    design["power_conversion"]["hrsg"]["steam_outlet_temperature_K"] = limits["Tmax_K"] + 1.0
    with pytest.raises(CycleFluidOutOfRangeError) as oor:
        solve_power_conversion(design, thermal_power_W=_AIR_THERMAL_POWER_W)
    assert oor.value.payload["flag"] == "out_of_validity_range"
    assert oor.value.payload["usable_for_final_margins"] is False


def test_combined_efficiency_exceeds_standalone_topping_efficiency() -> None:
    require_coolprop()
    result = solve_power_conversion(
        _combined_design("He", "H2O"), thermal_power_W=_HE_THERMAL_POWER_W
    )
    cc = result["balances"]["combined_cycle"]
    topping_eta = float(cc["topping_thermal_efficiency"])
    overall_eta = float(cc["overall_thermal_efficiency"])
    assert float(cc["bottoming_net_work_W"]) > 0.0
    assert overall_eta > topping_eta
    assert overall_eta == pytest.approx(
        float(cc["combined_net_work_W"]) / float(result["thermal_power_W"])
    )


def test_compatibility_json_schema_validator_and_existing_cycles_stay_green() -> None:
    require_coolprop()
    record = json.loads(COMPAT_PATH.read_text(encoding="utf-8"))
    cycle = record["cycles"]["combined_cycle"]
    assert cycle["topping_fluids"] == ["He", "CO2", "Air"]
    assert cycle["bottoming_fluids"] == ["H2O", "R245fa", "Toluene", "Isopentane", "n-Pentane"]
    assert cycle["source_citation"]
    assert cycle["source_page_or_table"]
    assert cycle["date_added"]
    assert "Air" not in record["cycles"]["combined_indirect"]["working_fluids"]
    for fluid in ORC_FLUID_IDS:
        assert fluid not in record["cycles"]["combined_indirect"]["working_fluids"]
        assert fluid in record["cycles"]["combined_cycle"]["bottoming_fluids"]
        assert fluid not in record["cycles"]["combined_cycle"]["topping_fluids"]
    cached = compatibility_record()
    assert "combined_cycle" in cached["cycles"]
    completed = subprocess.run(
        [sys.executable, str(REPO_ROOT / "data" / "schema_validator.py")],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    rankine = solve_power_conversion(_rankine_design(), thermal_power_W=1.5e8)
    helium = solve_power_conversion(_brayton_he_design(), thermal_power_W=2.0e8)
    assert rankine["working_fluid"] == "H2O"
    assert rankine["balances"]["closed"] is True
    assert helium["working_fluid"] == "He"
    assert helium["balances"]["closed"] is True
    test_combined_indirect_helium_to_steam()
