"""M5-T14 tests: CoolProp real-fluid ORC working fluids on the Rankine path."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from CoolProp.CoolProp import AbstractState, PropsSI, get_fluid_param_string

from physics.power_conversion.errors import (
    CycleFluidOutOfRangeError,
    IncompatibleCycleFluidError,
    OrcConstraintError,
    SecondLawViolationError,
)
from physics.power_conversion.orc import (
    ORC_FLUID_IDS,
    orc_coolprop_limits,
    orc_eos_citation,
)
from physics.power_conversion.properties import (
    require_coolprop,
    state_from_hP,
    state_from_TP,
)
from physics.power_conversion.selection import (
    compatibility_record,
    select_cycle_and_fluid,
    select_working_fluid,
)
from physics.power_conversion.solver import BALANCE_RELATIVE_TOLERANCE, solve_power_conversion
from physics.tests.test_m4_t17_power_conversion import (
    _brayton_he_design,
    _rankine_design,
    _sco2_recuperated_design,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPAT_PATH = REPO_ROOT / "data" / "power_conversion" / "cycle_fluid_compatibility.json"

# Fixture efficiencies are explicit test inputs, not production defaults.
_FIX = "M5-T14 verification fixture explicit input"
# Numerical fractions of CoolProp pcrit used only to place a subcritical fixture.
_CONDENSER_P_FRACTION_OF_PCRIT = 0.08
_EVAPORATOR_P_FRACTION_OF_PCRIT = 0.35
_SUPERHEAT_K = 20.0
_SINK_OFFSET_BELOW_TSAT_K = 15.0
_PINCH_K = 3.0
_MASS_FLOW_KG_S = 25.0


def _eta(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def _num(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def _orc_pressures(fluid: str) -> dict[str, float]:
    limits = orc_coolprop_limits(fluid)
    p_crit = limits["p_critical_Pa"]
    p_cond = _CONDENSER_P_FRACTION_OF_PCRIT * p_crit
    p_evap = _EVAPORATOR_P_FRACTION_OF_PCRIT * p_crit
    t_sat_cond = float(PropsSI("T", "P", p_cond, "Q", 0.0, fluid))
    t_dew_evap = float(PropsSI("T", "P", p_evap, "Q", 1.0, fluid))
    t_boiler_out = min(t_dew_evap + _SUPERHEAT_K, limits["Tmax_K"] - 1.0)
    return {
        "p_crit_Pa": p_crit,
        "p_cond_Pa": p_cond,
        "p_evap_Pa": p_evap,
        "t_sat_cond_K": t_sat_cond,
        "t_dew_evap_K": t_dew_evap,
        "t_boiler_out_K": t_boiler_out,
        "t_sink_K": t_sat_cond - _SINK_OFFSET_BELOW_TSAT_K,
    }


def _orc_rankine_design(fluid: str, **overrides: Any) -> dict[str, Any]:
    pts = _orc_pressures(fluid)
    h_f = float(PropsSI("H", "P", pts["p_cond_Pa"], "Q", 0.0, fluid))
    s_f = float(PropsSI("S", "P", pts["p_cond_Pa"], "Q", 0.0, fluid))
    h_pump_s = float(PropsSI("H", "S", s_f, "P", pts["p_evap_Pa"], fluid))
    eta_pump = 0.82
    h_pump = h_f + (h_pump_s - h_f) / eta_pump
    h_boiler = float(PropsSI("H", "T", pts["t_boiler_out_K"], "P", pts["p_evap_Pa"], fluid))
    thermal_power_W = _MASS_FLOW_KG_S * (h_boiler - h_pump)
    design = {
        "power_conversion": {
            "thermodynamic_cycle": "rankine_steam",
            "working_fluid": fluid,
            "mass_flow_kg_s": _MASS_FLOW_KG_S,
            "cycle_inlet": {
                "pressure_Pa": pts["p_cond_Pa"],
                "saturated_liquid": True,
            },
            "motor_efficiency": _eta(0.96),
            "auxiliary_power_W": _num(1.0e5),
            "generator": {"component_id": "gen1", "efficiency": _eta(0.985)},
            "heat_sinks": [
                {
                    "heat_sink_id": "orc_condenser_sink",
                    "heat_sink_type": "main_condenser",
                    "sink_temperature_K": pts["t_sink_K"],
                    "sink_pressure_Pa": 101325.0,
                }
            ],
            "components": [
                {
                    "component_id": "pump1",
                    "component_type": "pump",
                    "isentropic_efficiency": _eta(eta_pump),
                    "outlet_pressure_Pa": pts["p_evap_Pa"],
                },
                {
                    "component_id": "boiler1",
                    "component_type": "boiler",
                    "pressure_drop_Pa": _num(0.0),
                    "outlet_temperature_K": pts["t_boiler_out_K"],
                },
                {
                    "component_id": "turbine1",
                    "component_type": "turbine",
                    "isentropic_efficiency": _eta(0.87),
                    "outlet_pressure_Pa": pts["p_cond_Pa"],
                },
                {
                    "component_id": "condenser1",
                    "component_type": "condenser",
                    "heat_sink_id": "orc_condenser_sink",
                    "pressure_drop_Pa": _num(0.0),
                    "pinch_K": _num(_PINCH_K),
                    "outlet_state": "saturated_liquid",
                },
            ],
        },
        "_thermal_power_W": thermal_power_W,
        "_orc_points": pts,
    }
    design["power_conversion"].update(overrides)
    return design


def _solve_orc(fluid: str, **overrides: Any) -> dict[str, Any]:
    design = _orc_rankine_design(fluid, **overrides)
    thermal_power_W = float(design.pop("_thermal_power_W"))
    design.pop("_orc_points", None)
    return solve_power_conversion(design, thermal_power_W=thermal_power_W)


@pytest.mark.parametrize("fluid", ORC_FLUID_IDS)
def test_orc_fluids_accepted_for_rankine_and_rejected_elsewhere(fluid: str) -> None:
    selected = select_cycle_and_fluid("rankine_steam", fluid)
    assert selected["working_fluid"] == fluid
    assert select_working_fluid("rankine", fluid) == fluid
    for cycle in (
        "brayton_gas",
        "brayton_sco2_simple",
        "brayton_sco2_recuperated",
        "combined_indirect",
    ):
        kwargs = {"primary_fluid": "He"} if cycle == "combined_indirect" else {}
        with pytest.raises(IncompatibleCycleFluidError):
            select_cycle_and_fluid(cycle, fluid, **kwargs)


def test_air_and_helium_are_rejected_for_rankine() -> None:
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("rankine_steam", "Air")
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("rankine_steam", "He")
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("rankine_steam", "air")


@pytest.mark.parametrize("fluid", ORC_FLUID_IDS)
def test_subcritical_orc_closes_and_matches_coolprop(fluid: str) -> None:
    require_coolprop()
    result = _solve_orc(fluid)
    assert result["thermodynamic_cycle"] == "rankine_steam"
    assert result["working_fluid"] == fluid
    assert result["balances"]["closed"] is True
    assert result["balances"]["energy_residual_relative"] <= BALANCE_RELATIVE_TOLERANCE
    q_in = float(result["balances"]["Q_in_W"])
    q_out = float(result["balances"]["Q_out_W"])
    w_in = float(result["balances"]["W_in_W"])
    w_out = float(result["balances"]["W_out_W"])
    assert (w_out - w_in) == pytest.approx(q_in - q_out, rel=BALANCE_RELATIVE_TOLERANCE)
    backends = {
        row.get("backend")
        for component in result["components"]
        for key in ("inlet", "outlet")
        for row in [component.get(key)]
        if isinstance(row, dict)
    }
    assert backends == {fluid}
    for component in result["components"]:
        for key in ("inlet", "outlet"):
            state = component.get(key)
            if not isinstance(state, dict):
                continue
            pressure_Pa = float(state["pressure_Pa"])
            enthalpy = float(state["enthalpy_J_kg"])
            h_direct = float(PropsSI("H", "H", enthalpy, "P", pressure_Pa, fluid))
            s_direct = float(PropsSI("S", "H", enthalpy, "P", pressure_Pa, fluid))
            t_direct = float(PropsSI("T", "H", enthalpy, "P", pressure_Pa, fluid))
            assert float(state["enthalpy_J_kg"]) == pytest.approx(h_direct, rel=1.0e-8)
            assert float(state["entropy_J_kgK"]) == pytest.approx(s_direct, rel=1.0e-8)
            assert float(state["temp_K"]) == pytest.approx(t_direct, rel=1.0e-8)
            catalog = state_from_hP(fluid, enthalpy, pressure_Pa)
            assert catalog.enthalpy_J_kg == pytest.approx(h_direct, rel=1.0e-8)
            assert catalog.entropy_J_kgK == pytest.approx(s_direct, rel=1.0e-8)
            assert catalog.backend == fluid
            if state.get("temp_K") is not None and state.get("phase") not in {
                "two_phase",
                "saturated_liquid",
                "saturated_vapour",
            }:
                tp = state_from_TP(fluid, float(state["temp_K"]), pressure_Pa)
                h_tp = float(PropsSI("H", "T", float(state["temp_K"]), "P", pressure_Pa, fluid))
                s_tp = float(PropsSI("S", "T", float(state["temp_K"]), "P", pressure_Pa, fluid))
                assert tp.enthalpy_J_kg == pytest.approx(h_tp, rel=1.0e-8)
                assert tp.entropy_J_kgK == pytest.approx(s_tp, rel=1.0e-8)


@pytest.mark.parametrize("fluid", ("Toluene", "R245fa"))
def test_dry_fluid_turbine_exit_does_not_raise_false_moisture_error(fluid: str) -> None:
    require_coolprop()
    result = _solve_orc(fluid)
    turbine = next(c for c in result["components"] if c["component_type"] == "turbine")
    outlet = turbine["outlet"]
    pressure_Pa = float(outlet["pressure_Pa"])
    enthalpy = float(outlet["enthalpy_J_kg"])
    h_g = float(PropsSI("H", "P", pressure_Pa, "Q", 1.0, fluid))
    assert enthalpy > h_g
    assert outlet.get("quality") is None
    assert outlet.get("phase") == "gas"
    assert result["moisture_limit"]["status"] == "no_moisture_limit_supplied"
    exhaust = result["moisture_limit"]["turbine_exhaust"][0]
    assert exhaust.get("quality") is None
    assert exhaust.get("moisture") is None
    catalog = state_from_hP(fluid, enthalpy, pressure_Pa)
    assert catalog.quality is None
    assert catalog.phase == "gas"


def test_orc_supercritical_out_of_range_and_pinch_are_refused() -> None:
    require_coolprop()
    fluid = "R245fa"
    limits = orc_coolprop_limits(fluid)
    st = AbstractState("HEOS", fluid)
    assert limits["Tmin_K"] == float(st.Tmin())
    assert limits["Tmax_K"] == float(st.Tmax())
    assert limits["pmax_Pa"] == float(st.pmax())
    assert limits["p_critical_Pa"] == float(st.p_critical())

    design = _orc_rankine_design(fluid)
    thermal = float(design.pop("_thermal_power_W"))
    design.pop("_orc_points")
    design["power_conversion"]["components"][0]["outlet_pressure_Pa"] = limits["p_critical_Pa"]
    with pytest.raises(OrcConstraintError) as supercritical:
        solve_power_conversion(design, thermal_power_W=thermal)
    assert supercritical.value.payload["flag"] == "supercritical_orc_not_modeled"
    assert supercritical.value.payload["usable_for_final_margins"] is False

    with pytest.raises(CycleFluidOutOfRangeError) as hot:
        state_from_TP(fluid, limits["Tmax_K"] + 1.0, limits["p_critical_Pa"] * 0.2)
    assert hot.value.payload["flag"] == "out_of_validity_range"
    assert hot.value.payload["variable"] == "temperature_K"

    with pytest.raises(CycleFluidOutOfRangeError) as high_p:
        state_from_TP(fluid, limits["Tmin_K"] + 10.0, limits["pmax_Pa"] * 1.01)
    assert high_p.value.payload["flag"] == "out_of_validity_range"
    assert high_p.value.payload["variable"] == "pressure_Pa"

    design = _orc_rankine_design(fluid)
    thermal = float(design.pop("_thermal_power_W"))
    pts = design.pop("_orc_points")
    design["power_conversion"]["heat_sinks"][0]["sink_temperature_K"] = pts["t_sat_cond_K"]
    with pytest.raises(SecondLawViolationError) as pinch:
        solve_power_conversion(design, thermal_power_W=thermal)
    assert pinch.value.payload["flag"] == "pinch_point_violated"
    assert pinch.value.payload["usable_for_final_margins"] is False

    design = _orc_rankine_design(fluid)
    thermal = float(design.pop("_thermal_power_W"))
    design.pop("_orc_points")
    design["power_conversion"]["components"].insert(
        1,
        {
            "component_id": "recup1",
            "component_type": "recuperator",
            "effectiveness": _eta(0.7),
            "pinch_K": _num(5.0),
            "hot_pressure_drop_Pa": _num(0.0),
            "cold_pressure_drop_Pa": _num(0.0),
        },
    )
    with pytest.raises(OrcConstraintError) as recup:
        solve_power_conversion(design, thermal_power_W=thermal)
    assert recup.value.payload["flag"] == "orc_recuperator_not_modeled"


def test_orc_compatibility_entries_have_provenance_and_schema_validator_passes() -> None:
    require_coolprop()
    record = json.loads(COMPAT_PATH.read_text(encoding="utf-8"))
    rankine_fluids = record["cycles"]["rankine_steam"]["working_fluids"]
    assert "H2O" in rankine_fluids
    for fluid in ORC_FLUID_IDS:
        assert fluid in rankine_fluids
        assert fluid not in record["cycles"]["brayton_gas"]["working_fluids"]
        assert fluid not in record["cycles"]["combined_indirect"]["working_fluids"]
        entry = record["working_fluid_records"][fluid]
        assert entry["coolprop_fluid_name"] == fluid
        assert entry["source_citation"]
        assert entry["source_page_or_table"]
        assert entry["date_added"]
        bibtex = get_fluid_param_string(fluid, "BibTeX-EOS")
        assert bibtex == orc_eos_citation(fluid)
        assert bibtex in entry["source_citation"]
        limits = orc_coolprop_limits(fluid)
        assert entry["validity_range"]["Tmin_K"] == limits["Tmin_K"]
        assert entry["validity_range"]["Tmax_K"] == limits["Tmax_K"]
        assert entry["validity_range"]["pmax_Pa"] == limits["pmax_Pa"]
        assert entry["validity_range"]["T_critical_K"] == limits["T_critical_K"]
        assert entry["validity_range"]["p_critical_Pa"] == limits["p_critical_Pa"]
        assert entry["validity_range"]["source_citation"]
        assert entry["thermal_decomposition_limit"]["status"] == "not_provided"
        assert entry["ideal_gas_shortcut"] is False
    cached = compatibility_record()
    assert cached["working_fluid_records"]["Toluene"]["fluid_id"] == "Toluene"
    completed = subprocess.run(
        [sys.executable, str(REPO_ROOT / "data" / "schema_validator.py")],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_existing_water_rankine_and_brayton_paths_stay_green() -> None:
    require_coolprop()
    rankine = solve_power_conversion(_rankine_design(), thermal_power_W=1.5e8)
    helium = solve_power_conversion(_brayton_he_design(), thermal_power_W=2.0e8)
    sco2 = solve_power_conversion(_sco2_recuperated_design(), thermal_power_W=8.0e7)
    assert rankine["working_fluid"] == "H2O"
    assert rankine["balances"]["closed"] is True
    assert rankine["net_MWe"] == pytest.approx(47.10620416220441)
    assert helium["working_fluid"] == "He"
    assert helium["balances"]["closed"] is True
    assert sco2["working_fluid"] == "CO2"
    assert sco2["balances"]["closed"] is True
    air = select_cycle_and_fluid("brayton_gas", "Air")
    assert air["working_fluid"] == "Air"
