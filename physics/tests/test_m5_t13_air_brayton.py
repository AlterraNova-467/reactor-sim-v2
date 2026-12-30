"""M5-T13 tests: CoolProp real-fluid Air as a gas Brayton working fluid."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from CoolProp.CoolProp import AbstractState, PropsSI, get_fluid_param_string

from physics.power_conversion.air_properties import air_coolprop_limits, air_eos_citation
from physics.power_conversion.errors import (
    CycleFluidOutOfRangeError,
    CycleSelectionError,
    IncompatibleCycleFluidError,
)
from physics.power_conversion.properties import require_coolprop, state_from_TP
from physics.power_conversion.selection import (
    compatibility_record,
    select_cycle_and_fluid,
    select_working_fluid,
)
from physics.power_conversion.solver import BALANCE_RELATIVE_TOLERANCE, solve_power_conversion

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPAT_PATH = REPO_ROOT / "data" / "power_conversion" / "cycle_fluid_compatibility.json"

# Fixture efficiencies are explicit test inputs, not production defaults.
_FIX = "M5-T13 verification fixture explicit input"


def _eta(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def _num(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def _brayton_air_design(**overrides: Any) -> dict[str, Any]:
    design = {
        "power_conversion": {
            "thermodynamic_cycle": "brayton_gas",
            "working_fluid": "air",
            "mass_flow_kg_s": 50.0,
            "cycle_inlet": {"pressure_Pa": 5.0e5, "temperature_K": 320.0},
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
                    "outlet_pressure_Pa": 2.0e6,
                },
                {
                    "component_id": "heater1",
                    "component_type": "heater",
                    "pressure_drop_Pa": _num(2.0e4),
                    "outlet_temperature_K": 1100.0,
                },
                {
                    "component_id": "turbine1",
                    "component_type": "turbine",
                    "isentropic_efficiency": _eta(0.90),
                    "outlet_pressure_Pa": 5.2e5,
                },
                {
                    "component_id": "cooler1",
                    "component_type": "cooler",
                    "heat_sink_id": "precooler",
                    "pressure_drop_Pa": _num(2.0e4),
                    "pinch_K": _num(5.0),
                    "outlet_state": "temperature",
                    "outlet_temperature_K": 320.0,
                },
            ],
        }
    }
    design["power_conversion"].update(overrides)
    return design


def test_air_is_accepted_for_gas_brayton_and_rejected_elsewhere() -> None:
    selected = select_cycle_and_fluid("brayton_gas", "air")
    assert selected["working_fluid"] == "Air"
    assert select_working_fluid("brayton_gas", "Air") == "Air"
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("rankine_steam", "air")
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("combined_indirect", "air", primary_fluid="He")
    with pytest.raises(IncompatibleCycleFluidError):
        select_cycle_and_fluid("brayton_sco2_simple", "air")
    with pytest.raises(CycleSelectionError):
        select_cycle_and_fluid("orc", "air")
    with pytest.raises(CycleSelectionError):
        select_cycle_and_fluid("organic_rankine", "air")


def test_closed_air_brayton_uses_coolprop_air_and_closes_energy_balance() -> None:
    require_coolprop()
    result = solve_power_conversion(_brayton_air_design(), thermal_power_W=8.0e7)
    assert result["thermodynamic_cycle"] == "brayton_gas"
    assert result["working_fluid"] == "Air"
    assert result["balances"]["closed"] is True
    assert result["balances"]["energy_residual_relative"] <= BALANCE_RELATIVE_TOLERANCE
    q_in = float(result["balances"]["Q_in_W"])
    q_out = float(result["balances"]["Q_out_W"])
    w_in = float(result["balances"]["W_in_W"])
    w_out = float(result["balances"]["W_out_W"])
    net_shaft_W = w_out - w_in
    assert net_shaft_W == pytest.approx(q_in - q_out, rel=BALANCE_RELATIVE_TOLERANCE)
    backends = {
        row.get("backend")
        for component in result["components"]
        for key in ("inlet", "outlet")
        for row in [component.get(key)]
        if isinstance(row, dict)
    }
    assert backends == {"Air"}
    for component in result["components"]:
        for key in ("inlet", "outlet"):
            state = component.get(key)
            if not isinstance(state, dict):
                continue
            temp_K = float(state["temp_K"])
            pressure_Pa = float(state["pressure_Pa"])
            h_direct = float(PropsSI("H", "T", temp_K, "P", pressure_Pa, "Air"))
            assert float(state["enthalpy_J_kg"]) == pytest.approx(h_direct, rel=1.0e-8)
            catalog = state_from_TP("Air", temp_K, pressure_Pa)
            assert catalog.enthalpy_J_kg == pytest.approx(h_direct, rel=1.0e-8)
            assert catalog.backend == "Air"


def test_air_out_of_range_and_condensation_states_are_refused() -> None:
    require_coolprop()
    limits = air_coolprop_limits()
    st = AbstractState("HEOS", "Air")
    assert limits["Tmin_K"] == float(st.Tmin())
    assert limits["Tmax_K"] == float(st.Tmax())
    assert limits["pmax_Pa"] == float(st.pmax())

    with pytest.raises(CycleFluidOutOfRangeError) as hot:
        state_from_TP("Air", limits["Tmax_K"] + 1.0, 5.0e5)
    assert hot.value.payload["flag"] == "out_of_validity_range"
    assert hot.value.payload["variable"] == "temperature_K"
    assert hot.value.payload["usable_for_final_margins"] is False

    with pytest.raises(CycleFluidOutOfRangeError) as high_p:
        state_from_TP("Air", 320.0, limits["pmax_Pa"] * 1.01)
    assert high_p.value.payload["flag"] == "out_of_validity_range"
    assert high_p.value.payload["variable"] == "pressure_Pa"

    dew_K = float(PropsSI("T", "P", 101325.0, "Q", 1.0, "Air"))
    with pytest.raises(CycleFluidOutOfRangeError) as cold:
        state_from_TP("Air", dew_K - 1.0, 101325.0)
    assert cold.value.payload["flag"] == "below_condensation_boundary"
    assert cold.value.payload["usable_for_final_margins"] is False

    design = _brayton_air_design()
    design["power_conversion"]["cycle_inlet"] = {
        "pressure_Pa": 101325.0,
        "temperature_K": dew_K - 1.0,
    }
    with pytest.raises(CycleFluidOutOfRangeError):
        solve_power_conversion(design, thermal_power_W=8.0e7)

    design = _brayton_air_design()
    del design["power_conversion"]["mass_flow_kg_s"]
    design["power_conversion"]["components"][1]["outlet_temperature_K"] = limits["Tmax_K"] + 10.0
    with pytest.raises(CycleFluidOutOfRangeError):
        solve_power_conversion(design, thermal_power_W=8.0e7)

    design = _brayton_air_design()
    design["power_conversion"]["components"][0]["outlet_pressure_Pa"] = limits["pmax_Pa"] * 1.01
    with pytest.raises(CycleFluidOutOfRangeError):
        solve_power_conversion(design, thermal_power_W=8.0e7)


def test_air_compatibility_entry_has_provenance_and_schema_validator_passes() -> None:
    require_coolprop()
    record = json.loads(COMPAT_PATH.read_text(encoding="utf-8"))
    air = record["working_fluid_records"]["Air"]
    assert "Air" in record["cycles"]["brayton_gas"]["working_fluids"]
    assert "Air" not in record["cycles"]["rankine_steam"]["working_fluids"]
    assert "Air" not in record["cycles"]["combined_indirect"]["working_fluids"]
    assert air["source_citation"]
    assert air["source_page_or_table"]
    assert air["date_added"]
    bibtex = get_fluid_param_string("Air", "BibTeX-EOS")
    assert bibtex == "Lemmon-JPCRD-2000"
    assert bibtex == air_eos_citation()
    assert bibtex in air["source_citation"]
    limits = air_coolprop_limits()
    assert air["validity_range"]["Tmin_K"] == limits["Tmin_K"]
    assert air["validity_range"]["Tmax_K"] == limits["Tmax_K"]
    assert air["validity_range"]["pmax_Pa"] == limits["pmax_Pa"]
    assert air["validity_range"]["source_citation"]
    cached = compatibility_record()
    assert cached["working_fluid_records"]["Air"]["fluid_id"] == "Air"
    completed = subprocess.run(
        [sys.executable, str(REPO_ROOT / "data" / "schema_validator.py")],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
