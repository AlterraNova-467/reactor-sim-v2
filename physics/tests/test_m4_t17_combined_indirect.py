"""M4-T17 combined/indirect cycle smoke test."""

from __future__ import annotations

from typing import Any

from physics.power_conversion.properties import require_coolprop
from physics.power_conversion.solver import solve_power_conversion

_FIX = "M4-T17 verification fixture explicit input"


def _eta(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def _num(value: float) -> dict[str, Any]:
    return {"value": value, "citation": _FIX}


def test_combined_indirect_helium_to_steam() -> None:
    require_coolprop()
    design = {
        "power_conversion": {
            "thermodynamic_cycle": "combined_indirect",
            "working_fluid": "H2O",
            "primary_fluid": "He",
            "mass_flow_kg_s": 40.0,
            "cycle_inlet": {"pressure_Pa": 1.0e4, "saturated_liquid": True},
            "primary_inlet": {
                "temperature_K": 1073.15,
                "pressure_Pa": 7.0e6,
                "mass_flow_kg_s": 80.0,
            },
            "motor_efficiency": _eta(0.96),
            "auxiliary_power_W": _num(1.0e5),
            "generator": {"component_id": "gen1", "efficiency": _eta(0.985)},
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
                    "component_id": "ihx1",
                    "component_type": "intermediate_heat_exchanger",
                    "effectiveness": _eta(0.90),
                    "pinch_K": _num(10.0),
                    "primary_pressure_drop_Pa": _num(5.0e4),
                    "secondary_pressure_drop_Pa": _num(1.5e5),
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
    result = solve_power_conversion(design, thermal_power_W=1.2e8)
    assert result["thermodynamic_cycle"] == "combined_indirect"
    assert result["primary_fluid"] == "He"
    assert result["working_fluid"] == "H2O"
    assert result["balances"]["closed"] is True
    assert result["net_MWe"] > 0.0
