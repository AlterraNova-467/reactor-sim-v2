"""True combined cycle: Brayton topping, HRSG, Rankine bottoming (M5-T15).

Reactor heat enters the Brayton topping loop only. The Rankine bottoming loop
is driven only by heat recovered from the topping turbine exhaust in a
counterflow heat-recovery steam generator (HRSG). This path is distinct from
``combined_indirect``.

HRSG states use CoolProp real-fluid properties on both streams. Ideal-gas and
constant-cp shortcuts are not used. Pinch-point temperature difference and
economizer approach temperature are required cited inputs. No default pinch
or approach is supplied.

The HRSG is discretized into economizer, evaporator and superheater zones.
The minimum gas-to-fluid temperature difference is checked along the whole
profile. A pinch violation, a temperature crossover, or exhaust colder than
the bottoming inlet fails closed with a structured error.

The topping loop solved here is the existing closed Brayton component set
(compressor, heater, turbine, cooler) with the HRSG inserted after the
turbine. Combined Cycle results are pending Nuclear engineer milestone
review and are not usable for final margins.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from physics.power_conversion.components import (
    evaluate_condenser_or_cooler,
    evaluate_generator,
    evaluate_heater,
    evaluate_pump_or_compressor,
    evaluate_turbine,
)
from physics.power_conversion.errors import (
    CycleBalanceError,
    CycleFluidOutOfRangeError,
    MissingPowerConversionInputError,
    PowerConversionError,
    SecondLawViolationError,
)
from physics.power_conversion.inputs import (
    require_cited_efficiency,
    require_cited_number,
    require_fields,
    unavailable_efficiency_sources,
)
from physics.power_conversion.orc import (
    check_orc_rankine_pressures,
    is_orc_identifier,
)
from physics.power_conversion.properties import (
    coolprop_available,
    require_coolprop,
    saturation_enthalpies,
    state_from_hP,
    state_from_TP,
)
from physics.power_conversion.selection import select_combined_cycle_fluids

# Numerical HRSG pinch traverse. Not a physics value. Matches the recuperator
# discretisation count already documented for M4-T17.
HRSG_PINCH_SEGMENTS = 32
# Numerical balance tolerance. Not a physics value.
BALANCE_RELATIVE_TOLERANCE = 1.0e-6
RESULT_FILENAME = "power_conversion_result.json"
PENDING_REVIEW_FLAG = "pending_nuclear_engineer_milestone_review"
HRSG_ZONES_SUBCRITICAL = ("economizer", "evaporator", "superheater")


def _payload_number(raw: Any, field: str, calculation: str) -> float:
    if isinstance(raw, Mapping):
        if "value" not in raw or raw["value"] is None:
            raise MissingPowerConversionInputError(calculation, [f"{field}.value"])
        raw = raw["value"]
    if not isinstance(raw, (int, float)) or isinstance(raw, bool) or not math.isfinite(float(raw)):
        raise PowerConversionError(f"{calculation}: {field} must be a finite number, got {raw!r}")
    return float(raw)


def _require_mapping(payload: Any, calculation: str, field: str) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping):
        raise MissingPowerConversionInputError(calculation, [field])
    return payload


def _components(loop: Mapping[str, Any], field: str) -> list[dict[str, Any]]:
    raw = loop.get("components")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or not raw:
        raise MissingPowerConversionInputError(field, [f"{field}.components"])
    components: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise PowerConversionError(f"{field}.components[{index}] must be an object")
        if "component_id" not in item or "component_type" not in item:
            raise MissingPowerConversionInputError(
                field,
                [f"{field}.components[{index}].component_id", f"{field}.components[{index}].component_type"],
            )
        components.append(dict(item))
    return components


def _one_component(components: Sequence[Mapping[str, Any]], component_type: str, loop: str) -> dict[str, Any]:
    matches = [dict(c) for c in components if c["component_type"] == component_type]
    if not matches:
        raise MissingPowerConversionInputError(loop, [f"{loop}.{component_type}"])
    if len(matches) != 1:
        raise PowerConversionError(f"{loop} requires exactly one {component_type}")
    return matches[0]


def _starting_state(loop: Mapping[str, Any], fluid: str, mass_flow: float, field: str) -> Any:
    start = loop.get("cycle_inlet")
    if not isinstance(start, Mapping):
        raise MissingPowerConversionInputError(field, [f"{field}.cycle_inlet"])
    require_fields(start, ("pressure_Pa",), f"{field}.cycle_inlet")
    pressure = float(start["pressure_Pa"])
    if "temperature_K" in start and start["temperature_K"] is not None:
        return _checked_state_from_TP(fluid, float(start["temperature_K"]), pressure, mass_flow)
    if start.get("outlet_state") == "saturated_liquid" or start.get("saturated_liquid") is True:
        sat = saturation_enthalpies(fluid, pressure)
        if sat["h_f"] is None:
            raise PowerConversionError(f"{field}: saturated-liquid enthalpy unavailable")
        return _checked_state_from_hP(fluid, float(sat["h_f"]), pressure, mass_flow)
    raise MissingPowerConversionInputError(f"{field}.cycle_inlet", ["temperature_K or saturated_liquid"])


def _checked_state_from_TP(fluid: str, temp_K: float, pressure_Pa: float, mass_flow: float | None) -> Any:
    state = state_from_TP(fluid, temp_K, pressure_Pa, mass_flow_kg_s=mass_flow)
    _refuse_unusable_state(state, fluid, temp_K, pressure_Pa)
    return state


def _checked_state_from_hP(fluid: str, enthalpy: float, pressure_Pa: float, mass_flow: float | None) -> Any:
    state = state_from_hP(fluid, enthalpy, pressure_Pa, mass_flow_kg_s=mass_flow)
    if state.temp_K is None:
        raise PowerConversionError(f"{fluid} temperature unavailable at h={enthalpy}, P={pressure_Pa}")
    _refuse_unusable_state(state, fluid, float(state.temp_K), pressure_Pa)
    return state


def _refuse_unusable_state(state: Any, fluid: str, temp_K: float, pressure_Pa: float) -> None:
    if state.enthalpy_J_kg is None:
        raise CycleFluidOutOfRangeError(
            f"{fluid} enthalpy unavailable at T={temp_K} K, P={pressure_Pa} Pa",
            payload={
                "flag": "out_of_validity_range",
                "fluid_id": fluid,
                "variable": "enthalpy_J_kg",
                "temperature_K": temp_K,
                "pressure_Pa": pressure_Pa,
                "usable_for_final_margins": False,
            },
        )
    if state.out_of_validity_range or state.usable_for_final_margins is False:
        raise CycleFluidOutOfRangeError(
            f"{fluid} state is outside the implemented validity fence at T={temp_K} K, P={pressure_Pa} Pa",
            payload={
                "flag": "out_of_validity_range",
                "fluid_id": fluid,
                "temperature_K": temp_K,
                "pressure_Pa": pressure_Pa,
                "flags": list(state.flags),
                "usable_for_final_margins": False,
            },
        )


def _state_from_payload(payload: Mapping[str, Any], fluid: str) -> Any:
    return _checked_state_from_hP(
        fluid,
        float(payload["enthalpy_J_kg"]),
        float(payload["pressure_Pa"]),
        payload.get("mass_flow_kg_s"),
    )


def _sink_by_id(sinks: Sequence[Mapping[str, Any]], sink_id: Any, fallback: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if sink_id is None:
        if fallback is None:
            raise MissingPowerConversionInputError("heat_sinks", ["heat_sink_id"])
        return fallback
    for sink in sinks:
        if sink["heat_sink_id"] == sink_id:
            return sink
    raise PowerConversionError(f"unknown heat_sink_id {sink_id!r}")


def _heat_sinks(pc: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw = pc.get("heat_sinks")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or not raw:
        raise MissingPowerConversionInputError("power_conversion", ["power_conversion.heat_sinks"])
    sinks = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise PowerConversionError(f"heat_sinks[{index}] must be an object")
        missing = [
            name
            for name in ("heat_sink_id", "heat_sink_type", "sink_temperature_K", "sink_pressure_Pa")
            if name not in item or item[name] is None
        ]
        if missing:
            raise MissingPowerConversionInputError(
                "heat_sinks", [f"heat_sinks[{index}].{name}" for name in missing]
            )
        sinks.append(dict(item))
    return sinks


def _topping_mass_flow(
    topping: Mapping[str, Any],
    fluid: str,
    thermal_power_W: float,
    start: Any,
    compressor: Mapping[str, Any],
    heater: Mapping[str, Any],
) -> float:
    if topping.get("mass_flow_kg_s") is not None:
        mass = float(topping["mass_flow_kg_s"])
        if mass <= 0.0:
            raise PowerConversionError("topping.mass_flow_kg_s must be positive")
        return mass
    if heater.get("outlet_temperature_K") is None:
        raise MissingPowerConversionInputError(
            "combined_cycle.topping",
            ["topping.mass_flow_kg_s or topping heater.outlet_temperature_K"],
        )
    trial = _checked_state_from_TP(fluid, float(start.temp_K), float(start.pressure_Pa), 1.0)
    compressed = evaluate_pump_or_compressor(compressor, trial, kind="compressor")
    heater_in = _state_from_payload(compressed["outlet"], fluid)
    t_out = float(heater["outlet_temperature_K"])
    p_out = float(heater_in.pressure_Pa)
    if heater.get("pressure_drop_Pa") is not None:
        p_out -= _payload_number(heater["pressure_drop_Pa"], "pressure_drop_Pa", "topping.heater")
    outlet = _checked_state_from_TP(fluid, t_out, p_out, 1.0)
    dh = float(outlet.enthalpy_J_kg) - float(heater_in.enthalpy_J_kg)
    if dh <= 0.0:
        raise PowerConversionError("topping heater outlet enthalpy must exceed inlet enthalpy")
    return thermal_power_W / dh


def _require_hrsg_inputs(hrsg: Mapping[str, Any]) -> dict[str, Any]:
    pinch = require_cited_number(hrsg, "pinch_K", "hrsg", minimum=0.0, allow_zero=False)
    approach = require_cited_number(hrsg, "approach_K", "hrsg", minimum=0.0, allow_zero=True)
    gas_dp = require_cited_number(hrsg, "gas_pressure_drop_Pa", "hrsg", minimum=0.0, allow_zero=True)
    fluid_dp = require_cited_number(hrsg, "fluid_pressure_drop_Pa", "hrsg", minimum=0.0, allow_zero=True)
    if hrsg.get("steam_outlet_temperature_K") is None:
        raise MissingPowerConversionInputError("hrsg", ["steam_outlet_temperature_K"])
    steam_t = _payload_number(hrsg["steam_outlet_temperature_K"], "steam_outlet_temperature_K", "hrsg")
    if steam_t <= 0.0:
        raise PowerConversionError("hrsg: steam_outlet_temperature_K must be positive")
    return {
        "pinch": pinch,
        "approach": approach,
        "gas_pressure_drop_Pa": gas_dp,
        "fluid_pressure_drop_Pa": fluid_dp,
        "steam_outlet_temperature_K": steam_t,
    }


def _local_pressure(p_in: float, drop: float, fraction: float) -> float:
    pressure = p_in - fraction * drop
    if pressure <= 0.0:
        raise PowerConversionError("HRSG local pressure is not positive")
    return pressure


def _zone_profile(
    *,
    zone: str,
    gas_fluid: str,
    liquid_fluid: str,
    gas_h_hot: float,
    gas_h_cold: float,
    fluid_h_cold: float,
    fluid_h_hot: float,
    gas_p_in: float,
    gas_drop: float,
    fluid_p_in: float,
    fluid_drop: float,
    heat_fraction_start: float,
    heat_fraction_end: float,
    gas_mass: float,
    fluid_mass: float,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    n = HRSG_PINCH_SEGMENTS
    for i in range(n + 1):
        local = i / n
        frac = heat_fraction_start + local * (heat_fraction_end - heat_fraction_start)
        # Counterflow: gas hot end is the fluid hot end.
        h_g = gas_h_hot - local * (gas_h_hot - gas_h_cold)
        h_f = fluid_h_hot - local * (fluid_h_hot - fluid_h_cold)
        p_g = _local_pressure(gas_p_in, gas_drop, frac)
        p_f = _local_pressure(fluid_p_in, fluid_drop, 1.0 - frac)
        st_g = _checked_state_from_hP(gas_fluid, h_g, p_g, gas_mass)
        st_f = _checked_state_from_hP(liquid_fluid, h_f, p_f, fluid_mass)
        if st_g.temp_K is None or st_f.temp_K is None:
            raise PowerConversionError(f"HRSG {zone} traverse temperature unavailable")
        delta = float(st_g.temp_K) - float(st_f.temp_K)
        rows.append(
            {
                "zone": zone,
                "fraction": frac,
                "T_gas_K": float(st_g.temp_K),
                "T_fluid_K": float(st_f.temp_K),
                "delta_T_K": delta,
                "h_gas_J_kg": h_g,
                "h_fluid_J_kg": h_f,
                "p_gas_Pa": p_g,
                "p_fluid_Pa": p_f,
            }
        )
    return rows


def evaluate_hrsg(
    hrsg: Mapping[str, Any],
    gas_in: Any,
    fluid_in: Any,
) -> dict[str, Any]:
    """Counterflow HRSG with required pinch and approach. CoolProp on both sides."""
    calc = "hrsg"
    inputs = _require_hrsg_inputs(hrsg)
    pinch_K = float(inputs["pinch"]["value"])
    approach_K = float(inputs["approach"]["value"])
    gas_drop = float(inputs["gas_pressure_drop_Pa"]["value"])
    fluid_drop = float(inputs["fluid_pressure_drop_Pa"]["value"])
    steam_t = float(inputs["steam_outlet_temperature_K"])
    if gas_in.enthalpy_J_kg is None or fluid_in.enthalpy_J_kg is None:
        raise MissingPowerConversionInputError(calc, ["inlet enthalpies"])
    if gas_in.mass_flow_kg_s is None:
        raise MissingPowerConversionInputError(calc, ["gas_in.mass_flow_kg_s"])
    if gas_in.temp_K is None or fluid_in.temp_K is None:
        raise PowerConversionError("HRSG inlet temperatures unavailable")
    gas_fluid = gas_in.fluid_id
    liquid_fluid = fluid_in.fluid_id
    p_gas_in = float(gas_in.pressure_Pa)
    p_fluid_in = float(fluid_in.pressure_Pa)
    p_gas_out = p_gas_in - gas_drop
    p_fluid_out = p_fluid_in - fluid_drop
    if p_gas_out <= 0.0 or p_fluid_out <= 0.0:
        raise PowerConversionError("HRSG outlet pressure is not positive")
    if is_orc_identifier(liquid_fluid):
        check_orc_rankine_pressures(
            liquid_fluid,
            cycle_inlet_pressure_Pa=p_fluid_out,
            components=[],
        )
    sat = saturation_enthalpies(liquid_fluid, p_fluid_out)
    if sat["T_sat"] is None or sat["h_f"] is None or sat["h_g"] is None:
        raise PowerConversionError("HRSG saturation properties unavailable")
    t_sat = float(sat["T_sat"])
    t_dew = float(sat.get("T_dew_K") or sat["T_sat"])
    h_g = float(sat["h_g"])
    t_econ_out = t_sat - approach_K
    if t_econ_out <= float(fluid_in.temp_K):
        raise SecondLawViolationError(
            "HRSG economizer approach leaves no economizer temperature rise",
            payload={
                "flag": "approach_infeasible",
                "approach_K": approach_K,
                "T_sat_K": t_sat,
                "T_economizer_outlet_K": t_econ_out,
                "T_fluid_inlet_K": float(fluid_in.temp_K),
                "usable_for_final_margins": False,
            },
        )
    if steam_t <= t_dew:
        raise PowerConversionError(
            "HRSG steam_outlet_temperature_K must exceed the dew-point temperature "
            f"({steam_t} K <= {t_dew} K)"
        )
    econ_out = _checked_state_from_TP(liquid_fluid, t_econ_out, p_fluid_out, None)
    steam_out = _checked_state_from_TP(liquid_fluid, steam_t, p_fluid_out, None)
    if float(steam_out.enthalpy_J_kg) <= h_g:
        raise PowerConversionError("HRSG superheater outlet enthalpy must exceed saturated-vapour enthalpy")
    t_gas_pinch = t_sat + pinch_K
    if float(gas_in.temp_K) <= steam_t:
        raise SecondLawViolationError(
            "HRSG gas inlet is not hotter than the bottoming steam outlet",
            payload={
                "flag": "temperature_crossover",
                "T_gas_in_K": float(gas_in.temp_K),
                "T_steam_out_K": steam_t,
                "usable_for_final_margins": False,
            },
        )
    if float(gas_in.temp_K) < steam_t + pinch_K:
        raise SecondLawViolationError(
            "HRSG hot-end temperature difference is below the required pinch",
            payload={
                "flag": "pinch_point_violated",
                "variable": "hot_end_delta_T_K",
                "value": float(gas_in.temp_K) - steam_t,
                "valid_range": [pinch_K, None],
                "usable_for_final_margins": False,
            },
        )
    gas_pinch = _checked_state_from_TP(gas_fluid, t_gas_pinch, p_gas_out, gas_in.mass_flow_kg_s)
    q_hot_available = float(gas_in.mass_flow_kg_s) * (
        float(gas_in.enthalpy_J_kg) - float(gas_pinch.enthalpy_J_kg)
    )
    dh_hot = float(steam_out.enthalpy_J_kg) - float(econ_out.enthalpy_J_kg)
    if q_hot_available <= 0.0 or dh_hot <= 0.0:
        raise SecondLawViolationError(
            "HRSG evaporator and superheater duty is not positive",
            payload={
                "flag": "hrsg_duty_not_positive",
                "usable_for_final_margins": False,
            },
        )
    fluid_mass = q_hot_available / dh_hot
    q_econ = fluid_mass * (float(econ_out.enthalpy_J_kg) - float(fluid_in.enthalpy_J_kg))
    if q_econ <= 0.0:
        raise PowerConversionError("HRSG economizer duty is not positive")
    h_gas_out = float(gas_pinch.enthalpy_J_kg) - q_econ / float(gas_in.mass_flow_kg_s)
    gas_out = _checked_state_from_hP(gas_fluid, h_gas_out, p_gas_out, gas_in.mass_flow_kg_s)
    fluid_out = _checked_state_from_hP(
        liquid_fluid, float(steam_out.enthalpy_J_kg), p_fluid_out, fluid_mass
    )
    econ_out = _checked_state_from_hP(
        liquid_fluid, float(econ_out.enthalpy_J_kg), p_fluid_out, fluid_mass
    )
    if float(gas_out.temp_K) <= float(fluid_in.temp_K):
        raise SecondLawViolationError(
            "HRSG exhaust is colder than the bottoming inlet",
            payload={
                "flag": "exhaust_colder_than_bottoming_inlet",
                "T_gas_out_K": float(gas_out.temp_K),
                "T_fluid_in_K": float(fluid_in.temp_K),
                "usable_for_final_margins": False,
            },
        )
    q_total = float(gas_in.mass_flow_kg_s) * (float(gas_in.enthalpy_J_kg) - float(gas_out.enthalpy_J_kg))
    q_fluid = fluid_mass * (float(fluid_out.enthalpy_J_kg) - float(fluid_in.enthalpy_J_kg))
    q_superheat = fluid_mass * (float(fluid_out.enthalpy_J_kg) - h_g)
    q_evap = fluid_mass * (h_g - float(econ_out.enthalpy_J_kg))
    # Gas enthalpies at zone boundaries from the fluid-side duties, counterflow.
    h_gas_after_superheat = float(gas_in.enthalpy_J_kg) - q_superheat / float(gas_in.mass_flow_kg_s)
    h_gas_after_evaporator = h_gas_after_superheat - q_evap / float(gas_in.mass_flow_kg_s)
    q_sh_frac = q_superheat / q_total
    q_ev_frac = q_evap / q_total
    profile: list[dict[str, Any]] = []
    profile.extend(
        _zone_profile(
            zone="superheater",
            gas_fluid=gas_fluid,
            liquid_fluid=liquid_fluid,
            gas_h_hot=float(gas_in.enthalpy_J_kg),
            gas_h_cold=h_gas_after_superheat,
            fluid_h_cold=h_g,
            fluid_h_hot=float(fluid_out.enthalpy_J_kg),
            gas_p_in=p_gas_in,
            gas_drop=gas_drop,
            fluid_p_in=p_fluid_in,
            fluid_drop=fluid_drop,
            heat_fraction_start=0.0,
            heat_fraction_end=q_sh_frac,
            gas_mass=float(gas_in.mass_flow_kg_s),
            fluid_mass=fluid_mass,
        )
    )
    profile.extend(
        _zone_profile(
            zone="evaporator",
            gas_fluid=gas_fluid,
            liquid_fluid=liquid_fluid,
            gas_h_hot=h_gas_after_superheat,
            gas_h_cold=h_gas_after_evaporator,
            fluid_h_cold=float(econ_out.enthalpy_J_kg),
            fluid_h_hot=h_g,
            gas_p_in=p_gas_in,
            gas_drop=gas_drop,
            fluid_p_in=p_fluid_in,
            fluid_drop=fluid_drop,
            heat_fraction_start=q_sh_frac,
            heat_fraction_end=q_sh_frac + q_ev_frac,
            gas_mass=float(gas_in.mass_flow_kg_s),
            fluid_mass=fluid_mass,
        )
    )
    profile.extend(
        _zone_profile(
            zone="economizer",
            gas_fluid=gas_fluid,
            liquid_fluid=liquid_fluid,
            gas_h_hot=h_gas_after_evaporator,
            gas_h_cold=float(gas_out.enthalpy_J_kg),
            fluid_h_cold=float(fluid_in.enthalpy_J_kg),
            fluid_h_hot=float(econ_out.enthalpy_J_kg),
            gas_p_in=p_gas_in,
            gas_drop=gas_drop,
            fluid_p_in=p_fluid_in,
            fluid_drop=fluid_drop,
            heat_fraction_start=q_sh_frac + q_ev_frac,
            heat_fraction_end=1.0,
            gas_mass=float(gas_in.mass_flow_kg_s),
            fluid_mass=fluid_mass,
        )
    )
    min_delta = min(row["delta_T_K"] for row in profile)
    min_row = min(profile, key=lambda row: row["delta_T_K"])
    if min_delta < 0.0:
        raise SecondLawViolationError(
            "HRSG temperature crossover along the discretized profile",
            payload={
                "flag": "temperature_crossover",
                "min_delta_T_K": min_delta,
                "zone": min_row["zone"],
                "T_gas_K": min_row["T_gas_K"],
                "T_fluid_K": min_row["T_fluid_K"],
                "usable_for_final_margins": False,
            },
        )
    if min_delta < pinch_K:
        raise SecondLawViolationError(
            "HRSG pinch-point temperature difference is below the required pinch",
            payload={
                "flag": "pinch_point_violated",
                "variable": "min_delta_T_K",
                "value": min_delta,
                "valid_range": [pinch_K, None],
                "zone": min_row["zone"],
                "pinch_K": pinch_K,
                "usable_for_final_margins": False,
            },
        )
    scale = max(abs(q_total), 1.0)
    if abs(q_total - q_fluid) / scale > BALANCE_RELATIVE_TOLERANCE:
        raise CycleBalanceError(
            "HRSG gas-side duty does not equal fluid-side duty within the numerical tolerance: "
            f"Q_gas_W={q_total}, Q_fluid_W={q_fluid}"
        )
    return {
        "component_id": str(hrsg.get("component_id") or "hrsg1"),
        "component_type": "hrsg",
        "gas_inlet": gas_in.as_dict(),
        "gas_outlet": gas_out.as_dict(),
        "fluid_inlet": fluid_in.as_dict(),
        "fluid_outlet": fluid_out.as_dict(),
        "economizer_outlet": econ_out.as_dict(),
        "inlet": gas_in.as_dict(),
        "outlet": gas_out.as_dict(),
        "Q_W": q_total,
        "W_W": 0.0,
        "gas_mass_flow_kg_s": float(gas_in.mass_flow_kg_s),
        "fluid_mass_flow_kg_s": fluid_mass,
        "mass_flow_kg_s": float(gas_in.mass_flow_kg_s),
        "pinch_K": inputs["pinch"],
        "approach_K": inputs["approach"],
        "steam_outlet_temperature_K": steam_t,
        "T_sat_K": t_sat,
        "T_dew_K": t_dew,
        "T_economizer_outlet_K": t_econ_out,
        "T_gas_pinch_target_K": t_gas_pinch,
        "stack_temperature_K": float(gas_out.temp_K),
        "min_delta_T_K": min_delta,
        "pinch_satisfied": True,
        "pinch_profile": profile,
        "zones": list(HRSG_ZONES_SUBCRITICAL),
        "gas_pressure_drop_Pa": gas_drop,
        "fluid_pressure_drop_Pa": fluid_drop,
        "pressure_drop_Pa": gas_drop,
        "energy_balance": (
            "Q_hrsg = m_gas * (h_gas_in - h_gas_out) = m_fluid * (h_fluid_out - h_fluid_in)"
        ),
        "approach_definition": (
            "economizer approach: T_sat at HRSG fluid outlet pressure minus "
            "economizer-outlet fluid temperature"
        ),
        "pinch_definition": (
            "minimum gas-to-fluid temperature difference along the discretized "
            "economizer, evaporator and superheater profile"
        ),
        "citation": (
            "CoolProp 8.1.0 real-fluid properties; counterflow energy balance; "
            "HRSG pinch and approach handbook citation: verify upstream"
        ),
        "numerical_settings": {
            "pinch_segments": HRSG_PINCH_SEGMENTS,
            "kind": "numerical_settings_not_physics_values",
        },
        "flags": [],
        "usable_for_final_margins": False,
        "_gas_outlet_state": gas_out,
        "_fluid_outlet_state": fluid_out,
    }


def _relative_close(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) / max(abs(a), abs(b), 1.0) <= tolerance


def _loop_closure(start: Any, end: Any, tolerance: float, loop: str) -> dict[str, Any]:
    if start.enthalpy_J_kg is None or end.enthalpy_J_kg is None:
        raise CycleBalanceError(f"{loop} cycle closure requires inlet and outlet enthalpy")
    if start.temp_K is None or end.temp_K is None:
        raise CycleBalanceError(f"{loop} cycle closure requires inlet and outlet temperature")
    payload = {
        "loop": loop,
        "start_pressure_Pa": start.pressure_Pa,
        "end_pressure_Pa": end.pressure_Pa,
        "start_enthalpy_J_kg": start.enthalpy_J_kg,
        "end_enthalpy_J_kg": end.enthalpy_J_kg,
        "start_temperature_K": start.temp_K,
        "end_temperature_K": end.temp_K,
        "pressure_closed": _relative_close(float(start.pressure_Pa), float(end.pressure_Pa), tolerance),
        "enthalpy_closed": _relative_close(float(start.enthalpy_J_kg), float(end.enthalpy_J_kg), tolerance),
        "temperature_closed": _relative_close(float(start.temp_K), float(end.temp_K), tolerance),
        "relative_tolerance": tolerance,
        "kind": "numerical_settings_not_physics_values",
    }
    payload["closed"] = (
        payload["pressure_closed"] and payload["enthalpy_closed"] and payload["temperature_closed"]
    )
    if not payload["closed"]:
        raise CycleBalanceError(f"{loop} thermodynamic cycle did not close: {payload}")
    return payload


def solve_combined_cycle(
    design: Mapping[str, Any],
    *,
    thermal_power_W: float,
    thermal_power_source: str = "calculated_mwt",
    propagated_flags: Sequence[Mapping[str, Any]] | None = None,
    balance_relative_tolerance: float | None = None,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Solve the Brayton-topping / HRSG / Rankine-bottoming combined cycle."""
    require_coolprop()
    pc = design.get("power_conversion")
    if not isinstance(pc, Mapping):
        raise MissingPowerConversionInputError("power_conversion", ["power_conversion"])
    selection = select_combined_cycle_fluids(
        pc.get("thermodynamic_cycle"),
        pc.get("topping_fluid"),
        pc.get("bottoming_fluid"),
    )
    topping_fluid = selection["topping_fluid"]
    bottoming_fluid = selection["bottoming_fluid"]
    topping = _require_mapping(pc.get("topping"), "combined_cycle", "power_conversion.topping")
    bottoming = _require_mapping(pc.get("bottoming"), "combined_cycle", "power_conversion.bottoming")
    hrsg_in = _require_mapping(pc.get("hrsg"), "combined_cycle", "power_conversion.hrsg")
    topping_components = _components(topping, "topping")
    bottoming_components = _components(bottoming, "bottoming")
    compressor = _one_component(topping_components, "compressor", "topping")
    heater = _one_component(topping_components, "heater", "topping")
    topping_turbine = _one_component(topping_components, "turbine", "topping")
    cooler = _one_component(topping_components, "cooler", "topping")
    pump = _one_component(bottoming_components, "pump", "bottoming")
    bottoming_turbine = _one_component(bottoming_components, "turbine", "bottoming")
    condenser = _one_component(bottoming_components, "condenser", "bottoming")
    unsupported_top = [
        c["component_type"]
        for c in topping_components
        if c["component_type"] not in {"compressor", "heater", "turbine", "cooler"}
    ]
    unsupported_bot = [
        c["component_type"]
        for c in bottoming_components
        if c["component_type"] not in {"pump", "turbine", "condenser"}
    ]
    if unsupported_top or unsupported_bot:
        raise PowerConversionError(
            "combined_cycle supports topping compressor/heater/turbine/cooler and "
            "bottoming pump/turbine/condenser only; HRSG is declared on power_conversion.hrsg"
        )
    sinks = _heat_sinks(pc)
    require_fields(pc, ("generator", "auxiliary_power_W", "motor_efficiency"), "power_conversion")
    generator_in = pc["generator"]
    if not isinstance(generator_in, Mapping):
        raise MissingPowerConversionInputError("generator", ["power_conversion.generator"])
    aux = require_cited_number(pc, "auxiliary_power_W", "power_conversion", minimum=0.0, allow_zero=True)
    motor_eta = require_cited_efficiency(pc, "motor_efficiency", "power_conversion")
    tolerance = (
        BALANCE_RELATIVE_TOLERANCE
        if balance_relative_tolerance is None
        else float(balance_relative_tolerance)
    )

    topping_start_guess = _starting_state(topping, topping_fluid, 1.0, "topping")
    topping_mass = _topping_mass_flow(
        topping, topping_fluid, thermal_power_W, topping_start_guess, compressor, heater
    )
    topping_start = _starting_state(topping, topping_fluid, topping_mass, "topping")
    compressed = evaluate_pump_or_compressor(compressor, topping_start, kind="compressor")
    heater_in = _state_from_payload(compressed["outlet"], topping_fluid)
    heater_res = evaluate_heater(heater, heater_in, thermal_power_W)
    turbine_in = _state_from_payload(heater_res["outlet"], topping_fluid)
    topping_turb = evaluate_turbine(topping_turbine, turbine_in)
    gas_in = _state_from_payload(topping_turb["outlet"], topping_fluid)

    bottoming_start_guess = _starting_state(bottoming, bottoming_fluid, 1.0, "bottoming")
    pumped_guess = evaluate_pump_or_compressor(pump, bottoming_start_guess, kind="pump")
    fluid_in_guess = _state_from_payload(pumped_guess["outlet"], bottoming_fluid)
    hrsg = evaluate_hrsg(hrsg_in, gas_in, fluid_in_guess)
    bottoming_mass = float(hrsg["fluid_mass_flow_kg_s"])
    bottoming_start = _starting_state(bottoming, bottoming_fluid, bottoming_mass, "bottoming")
    pumped = evaluate_pump_or_compressor(pump, bottoming_start, kind="pump")
    fluid_in = _state_from_payload(pumped["outlet"], bottoming_fluid)
    hrsg = evaluate_hrsg(hrsg_in, gas_in, fluid_in)
    bottoming_mass = float(hrsg["fluid_mass_flow_kg_s"])
    if abs(bottoming_mass - float(fluid_in.mass_flow_kg_s or 0.0)) / max(bottoming_mass, 1.0) > tolerance:
        bottoming_start = _starting_state(bottoming, bottoming_fluid, bottoming_mass, "bottoming")
        pumped = evaluate_pump_or_compressor(pump, bottoming_start, kind="pump")
        fluid_in = _state_from_payload(pumped["outlet"], bottoming_fluid)
        hrsg = evaluate_hrsg(hrsg_in, gas_in, fluid_in)

    gas_out = hrsg["_gas_outlet_state"]
    cooler_sink = _sink_by_id(sinks, cooler.get("heat_sink_id"), sinks[0] if len(sinks) == 1 else None)
    cool = evaluate_condenser_or_cooler(cooler, gas_out, sink=cooler_sink)
    topping_end = _state_from_payload(cool["outlet"], topping_fluid)

    steam = hrsg["_fluid_outlet_state"]
    bottoming_turb = evaluate_turbine(bottoming_turbine, steam)
    condenser_in = _state_from_payload(bottoming_turb["outlet"], bottoming_fluid)
    condenser_sink = _sink_by_id(
        sinks,
        condenser.get("heat_sink_id"),
        sinks[0] if len(sinks) == 1 else None,
    )
    cond = evaluate_condenser_or_cooler(condenser, condenser_in, sink=condenser_sink)
    bottoming_end = _state_from_payload(cond["outlet"], bottoming_fluid)

    topping_closure = _loop_closure(topping_start, topping_end, tolerance, "topping")
    bottoming_closure = _loop_closure(bottoming_start, bottoming_end, tolerance, "bottoming")

    w_top_turb = float(topping_turb["W_W"])
    w_top_comp = float(compressed["shaft_work_W"])
    w_bot_turb = float(bottoming_turb["W_W"])
    w_bot_pump = float(pumped["shaft_work_W"])
    topping_net_W = w_top_turb - w_top_comp
    bottoming_net_W = w_bot_turb - w_bot_pump
    combined_net_W = topping_net_W + bottoming_net_W
    q_hrsg = float(hrsg["Q_W"])
    q_cooler = -float(cool["Q_W"])
    q_condenser = -float(cond["Q_W"])
    q_stack = 0.0
    rejected_W = q_cooler + q_stack + q_condenser
    energy_residual = thermal_power_W - combined_net_W - rejected_W
    scale = max(abs(thermal_power_W), 1.0)
    energy_rel = abs(energy_residual) / scale
    topping_residual = thermal_power_W - topping_net_W - q_hrsg - q_cooler
    bottoming_residual = q_hrsg - bottoming_net_W - q_condenser
    topping_rel = abs(topping_residual) / scale
    bottoming_rel = abs(bottoming_residual) / max(abs(q_hrsg), 1.0)
    closed = (
        energy_rel <= tolerance
        and topping_rel <= tolerance
        and bottoming_rel <= tolerance
    )
    balances = {
        "Q_in_W": thermal_power_W,
        "W_in_W": w_top_comp + w_bot_pump,
        "Q_out_W": rejected_W,
        "W_out_W": w_top_turb + w_bot_turb,
        "losses_W": 0.0,
        "energy_residual_W": energy_residual,
        "energy_residual_relative": energy_rel,
        "mass_residual_kg_s": 0.0,
        "relative_tolerance": tolerance,
        "closed": closed,
        "kind": "numerical_settings_not_physics_values",
        "first_law": (
            "reactor_heat = combined_net_work + topping_cooler + stack + bottoming_condenser"
        ),
        "combined_cycle": {
            "topping_net_work_W": topping_net_W,
            "bottoming_net_work_W": bottoming_net_W,
            "combined_net_work_W": combined_net_W,
            "hrsg_duty_W": q_hrsg,
            "stack_temperature_K": float(hrsg["stack_temperature_K"]),
            "stack_heat_rejection_W": q_stack,
            "topping_cooler_heat_rejection_W": q_cooler,
            "bottoming_condenser_heat_rejection_W": q_condenser,
            "rejected_heat_W": rejected_W,
            "overall_thermal_efficiency": combined_net_W / thermal_power_W,
            "topping_thermal_efficiency": topping_net_W / thermal_power_W,
            "bottoming_thermal_efficiency": bottoming_net_W / q_hrsg,
            "topping_energy_residual_W": topping_residual,
            "bottoming_energy_residual_W": bottoming_residual,
            "topping_energy_residual_relative": topping_rel,
            "bottoming_energy_residual_relative": bottoming_rel,
            "topping_fluid": topping_fluid,
            "bottoming_fluid": bottoming_fluid,
            "topping_mass_flow_kg_s": topping_mass,
            "bottoming_mass_flow_kg_s": bottoming_mass,
        },
    }
    if not closed:
        raise CycleBalanceError(
            "combined-cycle energy balance did not close within the numerical tolerance: "
            f"overall_relative={energy_rel}, topping_relative={topping_rel}, "
            f"bottoming_relative={bottoming_rel}, tolerance={tolerance}"
        )

    generator = evaluate_generator(generator_in, w_top_turb + w_bot_turb)
    motor = float(motor_eta["value"])
    w_pump_shaft = w_top_comp + w_bot_pump
    w_pump_electric = w_pump_shaft / motor
    motor_loss = w_pump_electric - w_pump_shaft
    gross_MWe = float(generator["gross_electric_W"]) / 1.0e6
    net_W = float(generator["gross_electric_W"]) - w_pump_electric - float(aux["value"])
    net_MWe = net_W / 1.0e6
    thermal_MWt = thermal_power_W / 1.0e6
    eta_th = net_MWe / thermal_MWt

    hrsg_public = {k: v for k, v in hrsg.items() if not str(k).startswith("_")}
    results = [
        compressed,
        heater_res,
        topping_turb,
        hrsg_public,
        cool,
        pumped,
        bottoming_turb,
        cond,
    ]
    sink_results = [
        {
            "heat_sink_id": cooler_sink["heat_sink_id"],
            "heat_sink_type": cooler_sink["heat_sink_type"],
            "heat_rejection_W": q_cooler,
            "sink_temperature_K": cooler_sink["sink_temperature_K"],
            "sink_pressure_Pa": cooler_sink["sink_pressure_Pa"],
            "component_id": cooler["component_id"],
            "loop": "topping",
        },
        {
            "heat_sink_id": condenser_sink["heat_sink_id"],
            "heat_sink_type": condenser_sink["heat_sink_type"],
            "heat_rejection_W": q_condenser,
            "sink_temperature_K": condenser_sink["sink_temperature_K"],
            "sink_pressure_Pa": condenser_sink["sink_pressure_Pa"],
            "component_id": condenser["component_id"],
            "loop": "bottoming",
        },
    ]
    review_flag = {
        "flag": PENDING_REVIEW_FLAG,
        "reason": (
            "Combined Cycle HRSG pinch/approach method is pending Nuclear engineer "
            "milestone review"
        ),
        "usable_for_final_margins": False,
        "accuracy_tier": "screening",
        "verified_reason": (
            "Combined Cycle results are pending Nuclear engineer milestone review"
        ),
    }
    flags: list[Any] = list(propagated_flags or [])
    flags.append(review_flag)
    source_temps = [
        float(heater_res["outlet"]["temp_K"]),
        float(gas_in.temp_K),
        float(steam.temp_K),
    ]
    sink_temps = [float(s["sink_temperature_K"]) for s in sinks]
    t_source_max = max(source_temps)
    t_sink_min = min(sink_temps)
    eta_carnot = 1.0 - t_sink_min / t_source_max
    overall_eta = combined_net_W / thermal_power_W
    if overall_eta >= eta_carnot:
        raise SecondLawViolationError(
            "combined-cycle thermal efficiency violates the Carnot upper bound: "
            f"eta_th={overall_eta}, eta_carnot={eta_carnot}"
        )

    payload = {
        "correlation_id": "POWER-CONVERSION-COMPONENTS",
        "citation": (
            "Nuclear engineer pre-M4 sign-off item 20; Rev 5 Section 2.7; "
            "CoolProp 8.1.0 / IAPWS-IF97; Combined Cycle HRSG pending Nuclear "
            "engineer milestone review"
        ),
        "thermodynamic_cycle": "combined_cycle",
        "working_fluid": topping_fluid,
        "primary_fluid": None,
        "selection_order": selection["selection_order"],
        "thermal_power_W": thermal_power_W,
        "thermal_power_MWt": thermal_MWt,
        "thermal_power_source": thermal_power_source,
        "mass_flow_kg_s": topping_mass,
        "gross_MWe": gross_MWe,
        "net_MWe": net_MWe,
        "thermal_efficiency_net": eta_th,
        "losses": {
            "generator_loss_W": generator["generator_loss_W"],
            "pump_compressor_shaft_work_W": w_pump_shaft,
            "pump_compressor_electric_work_W": w_pump_electric,
            "motor_loss_W": motor_loss,
            "auxiliary_power_W": aux["value"],
            "transport_heat_loss_W": 0.0,
        },
        "generator": generator,
        "motor_efficiency": motor_eta,
        "auxiliary_power": aux,
        "heat_sinks": sink_results,
        "components": results,
        "state_table": _state_table(results),
        "balances": balances,
        "cycle_closure": {
            "closed": topping_closure["closed"] and bottoming_closure["closed"],
            "topping": topping_closure,
            "bottoming": bottoming_closure,
        },
        "carnot": {
            "T_source_max_K": t_source_max,
            "T_sink_min_K": t_sink_min,
            "eta_carnot": eta_carnot,
            "eta_th": overall_eta,
            "formula": "eta_carnot = 1 - T_sink_min_K / T_source_max_K",
            "eta_th_below_carnot": overall_eta < eta_carnot,
        },
        "moisture_limit": {
            "status": "no_moisture_limit_supplied",
            "minimum_exhaust_quality": None,
            "maximum_exhaust_moisture": None,
            "turbine_exhaust": [
                {
                    "component_id": topping_turb.get("component_id"),
                    "quality": (topping_turb.get("outlet") or {}).get("quality"),
                    "phase": (topping_turb.get("outlet") or {}).get("phase"),
                    "loop": "topping",
                },
                {
                    "component_id": bottoming_turb.get("component_id"),
                    "quality": (bottoming_turb.get("outlet") or {}).get("quality"),
                    "phase": (bottoming_turb.get("outlet") or {}).get("phase"),
                    "loop": "bottoming",
                },
            ],
        },
        "heat_input": {
            "thermal_power_W": thermal_power_W,
            "Q_in_W": thermal_power_W,
            "allocation_W": {str(heater["component_id"]): thermal_power_W},
            "undelivered_reactor_heat_W": 0.0,
            "reactor_heat_destination": "brayton_topping_heater_only",
        },
        "undelivered_reactor_heat_W": 0.0,
        "unavailable_efficiency_sources": unavailable_efficiency_sources(),
        "flags": flags,
        "usable_for_final_margins": False,
        "coolprop_available": coolprop_available(),
        "computed_by": "physics.power_conversion.combined_cycle.solve_combined_cycle",
        "result_filename": RESULT_FILENAME,
        "reuse": [
            "physics.power_conversion.components.evaluate_pump_or_compressor",
            "physics.power_conversion.components.evaluate_heater",
            "physics.power_conversion.components.evaluate_turbine",
            "physics.power_conversion.components.evaluate_condenser_or_cooler",
            "physics.power_conversion.properties.state_from_TP",
            "physics.power_conversion.properties.state_from_hP",
            "physics.power_conversion.properties.resolve_cycle_fluid_id",
        ],
    }
    payload = _omit_none(payload)
    if output_path is not None:
        Path(output_path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


def _omit_none(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _omit_none(v) for k, v in value.items() if v is not None and not str(k).startswith("_")}
    if isinstance(value, list):
        return [_omit_none(v) for v in value]
    if isinstance(value, tuple):
        return [_omit_none(v) for v in value]
    return value


def _state_table(results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in results:
        outlet = item.get("outlet") or item.get("gas_outlet") or item.get("fluid_outlet")
        if not isinstance(outlet, Mapping):
            continue
        rows.append(
            {
                "component_id": item.get("component_id"),
                "component_type": item.get("component_type"),
                "P_Pa": outlet.get("pressure_Pa"),
                "T_K": outlet.get("temp_K"),
                "h_J_kg": outlet.get("enthalpy_J_kg"),
                "s_J_kgK": outlet.get("entropy_J_kgK"),
                "mass_flow_kg_s": item.get("mass_flow_kg_s") or outlet.get("mass_flow_kg_s"),
                "Q_W": item.get("Q_W"),
                "W_W": item.get("W_W"),
                "dP_Pa": item.get("dP_Pa") or item.get("pressure_drop_Pa"),
            }
        )
    return rows
