"""MWt to MWe power-conversion cycle solver (M4-T17).

The user selects the thermodynamic cycle first, then the working fluid.
Thermal power is the calculated MWt from M4-T16 (or a caller-supplied
calculated value). User-supplied MWt overrides in the design are rejected.

Mass and first-law energy balances are checked against a documented numerical
tolerance. Net MWe is gross generator output minus pumping, compression,
auxiliary and transport-related losses already present in the shaft balance.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from physics.power_conversion.combined_cycle import solve_combined_cycle
from physics.power_conversion.components import (
    evaluate_condenser_or_cooler,
    evaluate_generator,
    evaluate_heater,
    evaluate_intermediate_heat_exchanger,
    evaluate_mixer,
    evaluate_pipe,
    evaluate_pump_or_compressor,
    evaluate_recuperator,
    evaluate_splitter,
    evaluate_turbine,
)
from physics.power_conversion.errors import (
    CycleBalanceError,
    MissingPowerConversionInputError,
    OrcConstraintError,
    PowerConversionError,
    SecondLawViolationError,
)
from physics.power_conversion.inputs import (
    require_cited_efficiency,
    require_cited_number,
    require_fields,
    unavailable_efficiency_sources,
)
from physics.power_conversion.mwt_bounds import reject_user_mwt_override
from physics.power_conversion.orc import check_orc_rankine_pressures, is_orc_identifier
from physics.power_conversion.properties import (
    CycleState,
    coolprop_available,
    require_coolprop,
    state_from_hP,
    state_from_TP,
)
from physics.power_conversion.selection import select_cycle_and_fluid, select_thermodynamic_cycle

# Numerical balance tolerance. Not a physics value.
BALANCE_RELATIVE_TOLERANCE = 1.0e-6
# Absolute mass-balance tolerance in kg/s. Not a physics value.
MASS_BALANCE_ABSOLUTE_TOLERANCE_KG_S = 1.0e-6
RESULT_FILENAME = "power_conversion_result.json"
HEAT_INPUT_TYPES = frozenset(
    {"heater", "steam_generator", "boiler", "intermediate_heat_exchanger"}
)

COMPONENT_TYPES = frozenset(
    {
        "turbine",
        "pump",
        "compressor",
        "heater",
        "steam_generator",
        "boiler",
        "pipe",
        "condenser",
        "cooler",
        "recuperator",
        "intermediate_heat_exchanger",
        "splitter",
        "mixer",
        "generator",
    }
)


def _omit_none(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _omit_none(v) for k, v in value.items() if v is not None and not str(k).startswith("_")}
    if isinstance(value, list):
        return [_omit_none(v) for v in value]
    if isinstance(value, tuple):
        return [_omit_none(v) for v in value]
    return value


def _pc_section(design: Mapping[str, Any]) -> Mapping[str, Any]:
    pc = design.get("power_conversion")
    if not isinstance(pc, Mapping):
        raise MissingPowerConversionInputError("power_conversion", ["power_conversion"])
    return pc


def _components(pc: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw = pc.get("components")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or not raw:
        raise MissingPowerConversionInputError("power_conversion", ["power_conversion.components"])
    components = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise PowerConversionError(f"components[{index}] must be an object")
        if "component_id" not in item or "component_type" not in item:
            raise MissingPowerConversionInputError(
                "power_conversion",
                [f"components[{index}].component_id", f"components[{index}].component_type"],
            )
        ctype = str(item["component_type"])
        if ctype not in COMPONENT_TYPES:
            raise PowerConversionError(f"unknown component_type {ctype!r}")
        components.append(dict(item))
    return components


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


def _starting_state(pc: Mapping[str, Any], fluid: str, mass_flow: float | None) -> CycleState:
    start = pc.get("cycle_inlet")
    if not isinstance(start, Mapping):
        raise MissingPowerConversionInputError("power_conversion", ["power_conversion.cycle_inlet"])
    require_fields(start, ("pressure_Pa",), "cycle_inlet")
    pressure = float(start["pressure_Pa"])
    if "temperature_K" in start and start["temperature_K"] is not None:
        return state_from_TP(fluid, float(start["temperature_K"]), pressure, mass_flow_kg_s=mass_flow)
    if start.get("outlet_state") == "saturated_liquid" or start.get("saturated_liquid") is True:
        from physics.power_conversion.properties import saturation_enthalpies, state_from_hP

        sat = saturation_enthalpies(fluid, pressure)
        if sat["h_f"] is None:
            raise PowerConversionError("cycle_inlet saturated-liquid enthalpy unavailable")
        return state_from_hP(fluid, float(sat["h_f"]), pressure, mass_flow_kg_s=mass_flow)
    raise MissingPowerConversionInputError(
        "cycle_inlet", ["temperature_K or saturated_liquid"]
    )


def _mass_flow_from_heater(
    pc: Mapping[str, Any],
    fluid: str,
    thermal_power_W: float,
    start: CycleState,
    components: Sequence[Mapping[str, Any]],
) -> float:
    if pc.get("mass_flow_kg_s") is not None:
        mass = float(pc["mass_flow_kg_s"])
        if mass <= 0.0:
            raise PowerConversionError("mass_flow_kg_s must be positive")
        return mass
    heater = next(
        (
            c
            for c in components
            if c["component_type"] in {"heater", "steam_generator", "boiler"}
        ),
        None,
    )
    if heater is None:
        raise MissingPowerConversionInputError(
            "mass_flow", ["mass_flow_kg_s or a heater/steam_generator/boiler component"]
        )
    if "outlet_temperature_K" not in heater or heater["outlet_temperature_K"] is None:
        raise MissingPowerConversionInputError(
            "mass_flow",
            ["power_conversion.mass_flow_kg_s or heater.outlet_temperature_K"],
        )
    # Walk compression so heater inlet enthalpy is known. Recuperators need iteration;
    # for recuperated cycles mass_flow_kg_s is required.
    if any(c["component_type"] == "recuperator" for c in components):
        raise MissingPowerConversionInputError(
            "mass_flow",
            ["power_conversion.mass_flow_kg_s (required for recuperated cycles)"],
        )
    state = start
    for component in components:
        ctype = component["component_type"]
        if ctype in {"pump", "compressor"}:
            result = evaluate_pump_or_compressor(component, state, kind=ctype)
            state = state_from_TP(
                fluid,
                float(result["outlet"]["temp_K"]),
                float(result["outlet"]["pressure_Pa"]),
                mass_flow_kg_s=1.0,
            )
            # Restore enthalpy from result
            from physics.power_conversion.properties import state_from_hP

            state = state_from_hP(
                fluid,
                float(result["outlet"]["enthalpy_J_kg"]),
                float(result["outlet"]["pressure_Pa"]),
                mass_flow_kg_s=1.0,
            )
        elif ctype == "pipe":
            result = evaluate_pipe(component, _copy_mass(state, 1.0))
            from physics.power_conversion.properties import state_from_hP

            state = state_from_hP(
                fluid,
                float(result["outlet"]["enthalpy_J_kg"]),
                float(result["outlet"]["pressure_Pa"]),
                mass_flow_kg_s=1.0,
            )
        elif ctype in {"heater", "steam_generator", "boiler"}:
            t_out = float(heater["outlet_temperature_K"])
            p_out = float(state.pressure_Pa)
            if heater.get("pressure_drop_Pa") is not None:
                drop = heater["pressure_drop_Pa"]
                p_out -= float(drop["value"] if isinstance(drop, Mapping) else drop)
            outlet = state_from_TP(fluid, t_out, p_out, mass_flow_kg_s=1.0)
            if outlet.enthalpy_J_kg is None or state.enthalpy_J_kg is None:
                raise PowerConversionError("heater enthalpy unavailable for mass-flow calculation")
            dh = float(outlet.enthalpy_J_kg) - float(state.enthalpy_J_kg)
            if dh <= 0.0:
                raise PowerConversionError("heater outlet enthalpy must exceed inlet enthalpy")
            return thermal_power_W / dh
        elif ctype in {"recuperator", "splitter", "mixer"}:
            break
    raise MissingPowerConversionInputError(
        "mass_flow", ["power_conversion.mass_flow_kg_s"]
    )


def _copy_mass(state: CycleState, mass: float) -> CycleState:
    state.mass_flow_kg_s = mass
    return state


def _tolerance(balance_relative_tolerance: float | None) -> float:
    if balance_relative_tolerance is None:
        return BALANCE_RELATIVE_TOLERANCE
    return float(balance_relative_tolerance)


def _heat_input_components(components: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [dict(c) for c in components if c["component_type"] in HEAT_INPUT_TYPES]


def _cited_heat_split_value(component: Mapping[str, Any], field: str) -> float | None:
    if field not in component or component[field] is None:
        return None
    rec = require_cited_number(
        component,
        field,
        f"heat_split:{component['component_id']}",
        minimum=0.0,
        allow_zero=False,
    )
    return float(rec["value"])


def _allocate_heat_inputs(
    components: Sequence[Mapping[str, Any]],
    thermal_power_W: float,
    tolerance: float,
) -> dict[str, float]:
    heaters = _heat_input_components(components)
    if not heaters:
        raise MissingPowerConversionInputError(
            "heat_input",
            ["heater, steam_generator, boiler or intermediate_heat_exchanger"],
        )
    if len(heaters) == 1:
        return {str(heaters[0]["component_id"]): float(thermal_power_W)}
    allocations: dict[str, float] = {}
    missing: list[str] = []
    for heater in heaters:
        cid = str(heater["component_id"])
        heat_W = _cited_heat_split_value(heater, "heat_input_W")
        fraction = _cited_heat_split_value(heater, "heat_fraction")
        if heat_W is not None and fraction is not None:
            raise PowerConversionError(
                f"heat_split:{cid}: supply heat_input_W or heat_fraction, not both"
            )
        if heat_W is not None:
            allocations[cid] = heat_W
        elif fraction is not None:
            if fraction > 1.0:
                raise PowerConversionError(
                    f"heat_split:{cid}: heat_fraction must be <= 1, got {fraction}"
                )
            allocations[cid] = fraction * float(thermal_power_W)
        else:
            missing.append(f"{cid}.heat_fraction or {cid}.heat_input_W")
    if missing:
        raise MissingPowerConversionInputError(
            "heat_split",
            missing
            + [
                (
                    "more than one heat-input component requires an explicit cited heat split "
                    "summing to thermal_power_W"
                )
            ],
        )
    total = sum(allocations.values())
    scale = max(abs(thermal_power_W), 1.0)
    if abs(total - thermal_power_W) / scale > tolerance:
        raise CycleBalanceError(
            "explicit heat split does not sum to calculated thermal_power_W within "
            f"the numerical tolerance: split_sum_W={total}, thermal_power_W={thermal_power_W}, "
            f"tolerance={tolerance}"
        )
    return allocations


def _assert_heat_input_matches_thermal_power(
    q_in_W: float, thermal_power_W: float, tolerance: float
) -> None:
    scale = max(abs(thermal_power_W), 1.0)
    if abs(q_in_W - thermal_power_W) / scale > tolerance:
        raise CycleBalanceError(
            "total heat input across heat-input components does not equal calculated "
            f"thermal_power_W within the numerical tolerance: Q_in_W={q_in_W}, "
            f"thermal_power_W={thermal_power_W}, tolerance={tolerance}"
        )


def _require_splitter_for_multiple_sinks(
    components: Sequence[Mapping[str, Any]], sinks: Sequence[Mapping[str, Any]]
) -> None:
    if len(sinks) <= 1:
        return
    if not any(c["component_type"] == "splitter" for c in components):
        raise PowerConversionError(
            "more than one heat sink requires a splitter with explicit flow or heat splits "
            "(split_fraction or mass_flow_kg_s on each heat sink)"
        )


def _relative_close(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) / max(abs(a), abs(b), 1.0) <= tolerance


def _cycle_closure(
    start: CycleState, end: CycleState, tolerance: float
) -> dict[str, Any]:
    if start.enthalpy_J_kg is None or end.enthalpy_J_kg is None:
        raise CycleBalanceError("cycle closure requires inlet and outlet enthalpy")
    if start.temp_K is None or end.temp_K is None:
        raise CycleBalanceError("cycle closure requires inlet and outlet temperature")
    p_ok = _relative_close(float(start.pressure_Pa), float(end.pressure_Pa), tolerance)
    h_ok = _relative_close(float(start.enthalpy_J_kg), float(end.enthalpy_J_kg), tolerance)
    t_ok = _relative_close(float(start.temp_K), float(end.temp_K), tolerance)
    payload = {
        "start_pressure_Pa": start.pressure_Pa,
        "end_pressure_Pa": end.pressure_Pa,
        "start_enthalpy_J_kg": start.enthalpy_J_kg,
        "end_enthalpy_J_kg": end.enthalpy_J_kg,
        "start_temperature_K": start.temp_K,
        "end_temperature_K": end.temp_K,
        "pressure_closed": p_ok,
        "enthalpy_closed": h_ok,
        "temperature_closed": t_ok,
        "closed": p_ok and h_ok and t_ok,
        "relative_tolerance": tolerance,
        "kind": "numerical_settings_not_physics_values",
    }
    if not payload["closed"]:
        raise CycleBalanceError(
            "thermodynamic cycle did not close: final outlet must match the first inlet "
            f"in P and h/T within relative tolerance {tolerance}: {payload}"
        )
    return payload


def _carnot_check(
    *,
    eta_th: float,
    results: Sequence[Mapping[str, Any]],
    sinks: Sequence[Mapping[str, Any]],
    extra_source_temperatures_K: Sequence[float] | None = None,
) -> dict[str, Any]:
    source_temps: list[float] = list(extra_source_temperatures_K or [])
    for item in results:
        for key in ("outlet", "hot_outlet", "cold_outlet", "secondary_outlet", "primary_outlet"):
            state = item.get(key)
            if isinstance(state, Mapping) and state.get("temp_K") is not None:
                source_temps.append(float(state["temp_K"]))
        inlet = item.get("inlet")
        if isinstance(inlet, Mapping) and inlet.get("temp_K") is not None:
            source_temps.append(float(inlet["temp_K"]))
    sink_temps = [float(s["sink_temperature_K"]) for s in sinks]
    if not source_temps or not sink_temps:
        raise PowerConversionError("Carnot check requires source and sink temperatures")
    t_source_max = max(source_temps)
    t_sink_min = min(sink_temps)
    if t_source_max <= 0.0 or t_sink_min <= 0.0:
        raise PowerConversionError("Carnot temperatures must be positive")
    eta_carnot = 1.0 - t_sink_min / t_source_max
    payload = {
        "T_source_max_K": t_source_max,
        "T_sink_min_K": t_sink_min,
        "eta_carnot": eta_carnot,
        "eta_th": eta_th,
        "formula": "eta_carnot = 1 - T_sink_min_K / T_source_max_K",
        "eta_th_below_carnot": eta_th < eta_carnot,
    }
    if not payload["eta_th_below_carnot"]:
        raise SecondLawViolationError(
            "thermal efficiency violates the Carnot upper bound: "
            f"eta_th={eta_th}, eta_carnot={eta_carnot}, "
            f"T_source_max_K={t_source_max}, T_sink_min_K={t_sink_min}"
        )
    return payload


def _moisture_limit_report(
    pc: Mapping[str, Any], results: Sequence[Mapping[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    flags: list[dict[str, Any]] = []
    min_quality = None
    max_moisture = None
    if pc.get("minimum_exhaust_quality") is not None:
        min_quality = require_cited_number(
            pc,
            "minimum_exhaust_quality",
            "moisture_limit",
            minimum=0.0,
            maximum=1.0,
            allow_zero=True,
        )
    if pc.get("maximum_exhaust_moisture") is not None:
        max_moisture = require_cited_number(
            pc,
            "maximum_exhaust_moisture",
            "moisture_limit",
            minimum=0.0,
            maximum=1.0,
            allow_zero=True,
        )
    turbine_exits = []
    for item in results:
        if item.get("component_type") != "turbine":
            continue
        outlet = item.get("outlet") or {}
        quality = outlet.get("quality")
        phase = outlet.get("phase")
        # Superheated or dry-fluid vapour has no two-phase quality. Do not invent
        # a water moisture value for that actual state.
        if quality is None and phase in {"gas", "supercritical", "supercritical_gas"}:
            moisture = None
        else:
            moisture = None if quality is None else 1.0 - float(quality)
        turbine_exits.append(
            {
                "component_id": item.get("component_id"),
                "quality": quality,
                "moisture": moisture,
                "phase": phase,
            }
        )
    if min_quality is None and max_moisture is None:
        return (
            {
                "status": "no_moisture_limit_supplied",
                "minimum_exhaust_quality": None,
                "maximum_exhaust_moisture": None,
                "turbine_exhaust": turbine_exits,
            },
            flags,
        )
    violated = False
    for exit_state in turbine_exits:
        quality = exit_state["quality"]
        if quality is None:
            continue
        if min_quality is not None and float(quality) < float(min_quality["value"]):
            violated = True
            flags.append(
                {
                    "flag": "out_of_validity_range",
                    "correlation": "POWER-CONVERSION-COMPONENTS",
                    "variable": "turbine_exhaust_quality",
                    "value": quality,
                    "valid_range": [min_quality["value"], 1.0],
                    "component_id": exit_state["component_id"],
                }
            )
        moisture = exit_state["moisture"]
        if (
            max_moisture is not None
            and moisture is not None
            and float(moisture) > float(max_moisture["value"])
        ):
            violated = True
            flags.append(
                {
                    "flag": "out_of_validity_range",
                    "correlation": "POWER-CONVERSION-COMPONENTS",
                    "variable": "turbine_exhaust_moisture",
                    "value": moisture,
                    "valid_range": [0.0, max_moisture["value"]],
                    "component_id": exit_state["component_id"],
                }
            )
    return (
        {
            "status": "violated" if violated else "satisfied",
            "minimum_exhaust_quality": min_quality,
            "maximum_exhaust_moisture": max_moisture,
            "turbine_exhaust": turbine_exits,
            "usable_for_final_margins": not violated,
        },
        flags,
    )


def _balance(
    *,
    q_in_W: float,
    w_in_W: float,
    q_out_W: float,
    w_out_W: float,
    losses_W: float,
    mass_residuals: Sequence[float],
    tolerance: float,
) -> dict[str, Any]:
    energy_residual = q_in_W + w_in_W - q_out_W - w_out_W - losses_W
    scale = max(abs(q_in_W) + abs(w_in_W), 1.0)
    energy_rel = abs(energy_residual) / scale
    mass_abs = max((abs(x) for x in mass_residuals), default=0.0)
    closed = energy_rel <= tolerance and mass_abs <= MASS_BALANCE_ABSOLUTE_TOLERANCE_KG_S
    payload = {
        "Q_in_W": q_in_W,
        "W_in_W": w_in_W,
        "Q_out_W": q_out_W,
        "W_out_W": w_out_W,
        "losses_W": losses_W,
        "energy_residual_W": energy_residual,
        "energy_residual_relative": energy_rel,
        "mass_residual_kg_s": mass_abs,
        "relative_tolerance": tolerance,
        "mass_absolute_tolerance_kg_s": MASS_BALANCE_ABSOLUTE_TOLERANCE_KG_S,
        "closed": closed,
        "kind": "numerical_settings_not_physics_values",
        "first_law": "Q_in + W_in = Q_out + W_out + losses",
    }
    if not closed:
        raise CycleBalanceError(
            "mass or energy balance did not close within the numerical tolerance: "
            f"energy_residual_relative={energy_rel}, mass_residual_kg_s={mass_abs}, "
            f"tolerance={tolerance}"
        )
    return payload


def solve_power_conversion(
    design: Mapping[str, Any],
    *,
    thermal_power_W: float,
    thermal_power_source: str = "calculated_mwt",
    propagated_flags: Sequence[Mapping[str, Any]] | None = None,
    balance_relative_tolerance: float | None = None,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Solve the declared cycle and return the M4-T19-ready result payload."""
    require_coolprop()
    reject_user_mwt_override(design)
    if not math.isfinite(thermal_power_W) or thermal_power_W <= 0.0:
        raise PowerConversionError("thermal_power_W must be the positive calculated thermal power")
    pc = _pc_section(design)
    selected_cycle = select_thermodynamic_cycle(pc.get("thermodynamic_cycle"))
    if selected_cycle == "combined_cycle":
        return solve_combined_cycle(
            design,
            thermal_power_W=thermal_power_W,
            thermal_power_source=thermal_power_source,
            propagated_flags=propagated_flags,
            balance_relative_tolerance=balance_relative_tolerance,
            output_path=output_path,
        )
    selection = select_cycle_and_fluid(
        pc.get("thermodynamic_cycle"),
        pc.get("working_fluid"),
        primary_fluid=pc.get("primary_fluid"),
    )
    fluid = selection["working_fluid"]
    components = _components(pc)
    if is_orc_identifier(fluid):
        if selection["thermodynamic_cycle"] != "rankine_steam":
            raise OrcConstraintError(
                f"ORC fluid {fluid!r} is accepted only on the Rankine path",
                payload={
                    "flag": "orc_rankine_path_only",
                    "fluid_id": fluid,
                    "thermodynamic_cycle": selection["thermodynamic_cycle"],
                    "usable_for_final_margins": False,
                },
            )
        start = pc.get("cycle_inlet")
        if not isinstance(start, Mapping) or start.get("pressure_Pa") is None:
            raise MissingPowerConversionInputError(
                "power_conversion", ["power_conversion.cycle_inlet"]
            )
        check_orc_rankine_pressures(
            fluid,
            cycle_inlet_pressure_Pa=float(start["pressure_Pa"]),
            components=components,
        )
    sinks = _heat_sinks(pc)
    _require_splitter_for_multiple_sinks(components, sinks)
    tolerance = _tolerance(balance_relative_tolerance)
    heat_allocation = _allocate_heat_inputs(components, thermal_power_W, tolerance)
    require_fields(pc, ("generator", "auxiliary_power_W"), "power_conversion")
    generator_in = pc["generator"]
    if not isinstance(generator_in, Mapping):
        raise MissingPowerConversionInputError("generator", ["power_conversion.generator"])
    aux = require_cited_number(
        pc, "auxiliary_power_W", "power_conversion", minimum=0.0, allow_zero=True
    )
    motor_eta = None
    has_pump_or_comp = any(c["component_type"] in {"pump", "compressor"} for c in components)
    if has_pump_or_comp:
        motor_eta = require_cited_efficiency(pc, "motor_efficiency", "power_conversion")

    start_guess = _starting_state(pc, fluid, 1.0)
    if pc.get("mass_flow_kg_s") is None and len(_heat_input_components(components)) > 1:
        raise MissingPowerConversionInputError(
            "mass_flow",
            ["power_conversion.mass_flow_kg_s (required when more than one heat-input component is declared)"],
        )
    mass_flow = _mass_flow_from_heater(pc, fluid, thermal_power_W, start_guess, components)
    if selection["recuperated"]:
        return _solve_recuperated(
            design=design,
            pc=pc,
            selection=selection,
            thermal_power_W=thermal_power_W,
            thermal_power_source=thermal_power_source,
            mass_flow=mass_flow,
            sinks=sinks,
            generator_in=generator_in,
            aux=aux,
            motor_eta=motor_eta,
            propagated_flags=propagated_flags,
            balance_relative_tolerance=balance_relative_tolerance,
            output_path=output_path,
            heat_allocation=heat_allocation,
        )
    if selection["requires_primary_fluid"]:
        return _solve_combined_indirect(
            design=design,
            pc=pc,
            selection=selection,
            thermal_power_W=thermal_power_W,
            thermal_power_source=thermal_power_source,
            components=components,
            sinks=sinks,
            generator_in=generator_in,
            aux=aux,
            motor_eta=motor_eta,
            propagated_flags=propagated_flags,
            balance_relative_tolerance=balance_relative_tolerance,
            output_path=output_path,
            heat_allocation=heat_allocation,
        )
    if any(c["component_type"] == "splitter" for c in components) or len(sinks) > 1:
        return _solve_split_sinks(
            design=design,
            pc=pc,
            selection=selection,
            thermal_power_W=thermal_power_W,
            thermal_power_source=thermal_power_source,
            components=components,
            sinks=sinks,
            generator_in=generator_in,
            aux=aux,
            motor_eta=motor_eta,
            mass_flow=mass_flow,
            propagated_flags=propagated_flags,
            balance_relative_tolerance=balance_relative_tolerance,
            output_path=output_path,
            heat_allocation=heat_allocation,
        )
    state = _starting_state(pc, fluid, mass_flow)
    start_state = state

    results: list[dict[str, Any]] = []
    q_in = 0.0
    q_out = 0.0
    w_turbine = 0.0
    w_pump_shaft = 0.0
    heat_losses = 0.0
    mass_residuals: list[float] = []
    flags: list[Any] = list(propagated_flags or [])
    usable = True
    pending_recuperator: dict[str, Any] | None = None
    recuperator_cold_in: CycleState | None = None
    branch_states: list[CycleState] = []
    sink_results: list[dict[str, Any]] = []

    sink_by_id = {s["heat_sink_id"]: s for s in sinks}

    for component in components:
        ctype = component["component_type"]
        if ctype in {"pump", "compressor"}:
            result = evaluate_pump_or_compressor(component, state, kind=ctype)
            w_pump_shaft += float(result["shaft_work_W"])
            state = _state_from_payload(result["outlet"], fluid)
        elif ctype == "turbine":
            result = evaluate_turbine(component, state)
            w_turbine += float(result["W_W"])
            state = _state_from_payload(result["outlet"], fluid)
        elif ctype in {"heater", "steam_generator", "boiler"}:
            heat = heat_allocation[str(component["component_id"])]
            result = evaluate_heater(component, state, heat)
            q_in += float(result["Q_W"])
            state = _state_from_payload(result["outlet"], fluid)
        elif ctype == "pipe":
            result = evaluate_pipe(component, state)
            heat_losses += -float(result["Q_W"])
            q_out += -float(result["Q_W"])
            state = _state_from_payload(result["outlet"], fluid)
        elif ctype in {"condenser", "cooler"}:
            sink_id = component.get("heat_sink_id")
            if sink_id is None:
                if len(sinks) != 1:
                    raise MissingPowerConversionInputError(
                        f"{ctype}:{component['component_id']}", ["heat_sink_id"]
                    )
                sink = sinks[0]
            else:
                if sink_id not in sink_by_id:
                    raise PowerConversionError(f"unknown heat_sink_id {sink_id!r}")
                sink = sink_by_id[str(sink_id)]
            inlet = state
            if branch_states:
                match = next(
                    (b for b in branch_states if True),
                    None,
                )
                # Branch assignment is by heat_sink_id on the condenser.
                assigned = None
                for branch in branch_states:
                    assigned = branch
                    break
                del match
                del assigned
            result = evaluate_condenser_or_cooler(component, inlet, sink=sink)
            q_out += -float(result["Q_W"])
            sink_results.append(
                {
                    "heat_sink_id": sink["heat_sink_id"],
                    "heat_sink_type": sink["heat_sink_type"],
                    "heat_rejection_W": -float(result["Q_W"]),
                    "sink_temperature_K": sink["sink_temperature_K"],
                    "sink_pressure_Pa": sink["sink_pressure_Pa"],
                    "component_id": component["component_id"],
                }
            )
            state = _state_from_payload(result["outlet"], fluid)
        elif ctype == "recuperator":
            recuperator_cold_in = state
            pending_recuperator = component
            result = {
                "component_id": component["component_id"],
                "component_type": "recuperator",
                "status": "cold_side_inlet_stored",
                "Q_W": 0.0,
                "W_W": 0.0,
            }
        elif ctype == "splitter":
            result = evaluate_splitter(component, state, sinks)
            mass_residuals.append(float(result["mass_balance_residual_kg_s"]))
            branch_states = [b["state"] for b in result["_branch_states"]]
        elif ctype == "mixer":
            if not branch_states:
                raise PowerConversionError("mixer requires splitter branch outlet states")
            result = evaluate_mixer(component, branch_states)
            mass_residuals.append(mass_flow - float(result["mass_flow_kg_s"]))
            state = result["_outlet_state"]
            branch_states = []
        elif ctype == "intermediate_heat_exchanger":
            raise PowerConversionError(
                "intermediate_heat_exchanger is solved on the combined_indirect path"
            )
        elif ctype == "generator":
            result = {
                "component_id": component["component_id"],
                "component_type": "generator",
                "status": "evaluated_after_shaft_balance",
                "Q_W": 0.0,
                "W_W": 0.0,
            }
        else:
            raise PowerConversionError(f"unhandled component_type {ctype!r}")

        if pending_recuperator is not None and ctype == "turbine":
            # After turbine, recuperator hot side is evaluated when the next
            # non-turbine hot-side component is reached; handled below.
            pass

        public = {k: v for k, v in result.items() if not str(k).startswith("_")}
        _check_orc_temperature_order(fluid, component, public.get("inlet"), public.get("outlet"))
        results.append(public)
        flags.extend(public.get("flags") or [])
        if public.get("usable_for_final_margins") is False:
            usable = False

        # Recuperator hot side after turbine (and optional hot-side pipe already applied).
        if (
            pending_recuperator is not None
            and recuperator_cold_in is not None
            and ctype == "turbine"
        ):
            rec = evaluate_recuperator(pending_recuperator, state, recuperator_cold_in)
            # Cold-side outlet replaces the stored cold-side compressor outlet for the heater.
            # The heater has not been reached yet if the declared order is:
            # compressor -> recuperator(cold) -> heater -> turbine -> recuperator(hot) -> cooler
            # In that order, turbine evaluation happens AFTER heater, so cold outlet must
            # already have been applied. Handle both orders below.
            results.append({k: v for k, v in rec.items() if not str(k).startswith("_")})
            state = rec["_hot_outlet_state"]
            pending_recuperator = None

    # If the declared order stored recuperator cold inlet before heater, apply cold outlet
    # by re-solving when heater inlet enthalpy does not yet include recuperation.
    # The dedicated recuperated path below covers the required sCO2 order.

    if selection["recuperated"] and any(r.get("component_type") == "recuperator" and "hot_outlet" not in r for r in results):
        return _solve_recuperated(
            design=design,
            pc=pc,
            selection=selection,
            thermal_power_W=thermal_power_W,
            thermal_power_source=thermal_power_source,
            mass_flow=mass_flow,
            sinks=sinks,
            generator_in=generator_in,
            aux=aux,
            motor_eta=motor_eta,
            propagated_flags=flags,
            balance_relative_tolerance=balance_relative_tolerance,
            output_path=output_path,
            heat_allocation=heat_allocation,
        )

    if selection["requires_primary_fluid"]:
        return _solve_combined_indirect(
            design=design,
            pc=pc,
            selection=selection,
            thermal_power_W=thermal_power_W,
            thermal_power_source=thermal_power_source,
            components=components,
            sinks=sinks,
            generator_in=generator_in,
            aux=aux,
            motor_eta=motor_eta,
            propagated_flags=flags,
            balance_relative_tolerance=balance_relative_tolerance,
            output_path=output_path,
            heat_allocation=heat_allocation,
        )

    # Multiple condensers: if splitter was used, re-solve condenser branches properly.
    if any(c["component_type"] == "splitter" for c in components):
        return _solve_split_sinks(
            design=design,
            pc=pc,
            selection=selection,
            thermal_power_W=thermal_power_W,
            thermal_power_source=thermal_power_source,
            components=components,
            sinks=sinks,
            generator_in=generator_in,
            aux=aux,
            motor_eta=motor_eta,
            mass_flow=mass_flow,
            propagated_flags=propagated_flags,
            balance_relative_tolerance=balance_relative_tolerance,
            output_path=output_path,
            heat_allocation=heat_allocation,
        )

    generator = evaluate_generator(generator_in, w_turbine)
    motor = 1.0 if motor_eta is None else float(motor_eta["value"])
    w_pump_electric = w_pump_shaft / motor if has_pump_or_comp else 0.0
    motor_loss = w_pump_electric - w_pump_shaft
    gross_MWe = float(generator["gross_electric_W"]) / 1.0e6
    net_W = float(generator["gross_electric_W"]) - w_pump_electric - float(aux["value"])
    net_MWe = net_W / 1.0e6
    thermal_MWt = thermal_power_W / 1.0e6
    eta_th = net_MWe / thermal_MWt

    w_in = w_pump_shaft
    w_out = w_turbine
    # First law on the cycle fluid: Q_in + W_pump = Q_out + W_turbine + heat_losses_already_in_Q_out
    # q_out already includes condenser rejection and pipe heat loss.
    # Shaft conversion losses are not cycle-fluid energy; they are reported separately.
    tolerance = (
        BALANCE_RELATIVE_TOLERANCE
        if balance_relative_tolerance is None
        else float(balance_relative_tolerance)
    )
    start_state = _starting_state(pc, fluid, mass_flow)
    _cycle_closure(start_state, state, tolerance)
    cycle_energy = _balance(
        q_in_W=q_in,
        w_in_W=w_in,
        q_out_W=q_out,
        w_out_W=w_out,
        losses_W=0.0,
        mass_residuals=mass_residuals or [0.0],
        tolerance=tolerance,
    )

    payload = {
        "correlation_id": "POWER-CONVERSION-COMPONENTS",
        "citation": (
            "Nuclear engineer pre-M4 sign-off item 20; Rev 5 Section 2.7; "
            "CoolProp 8.1.0 / IAPWS-IF97"
        ),
        "thermodynamic_cycle": selection["thermodynamic_cycle"],
        "working_fluid": fluid,
        "primary_fluid": selection["primary_fluid"],
        "selection_order": selection["selection_order"],
        "thermal_power_W": thermal_power_W,
        "thermal_power_MWt": thermal_MWt,
        "thermal_power_source": thermal_power_source,
        "mass_flow_kg_s": mass_flow,
        "gross_MWe": gross_MWe,
        "net_MWe": net_MWe,
        "thermal_efficiency_net": eta_th,
        "losses": {
            "generator_loss_W": generator["generator_loss_W"],
            "pump_compressor_shaft_work_W": w_pump_shaft,
            "pump_compressor_electric_work_W": w_pump_electric,
            "motor_loss_W": motor_loss,
            "auxiliary_power_W": aux["value"],
            "transport_heat_loss_W": heat_losses,
        },
        "generator": generator,
        "motor_efficiency": motor_eta,
        "auxiliary_power": aux,
        "heat_sinks": sink_results,
        "components": results,
        "state_table": _state_table(results),
        "balances": cycle_energy,
        "unavailable_efficiency_sources": unavailable_efficiency_sources(),
        "flags": flags,
        "usable_for_final_margins": usable and not flags,
        "coolprop_available": coolprop_available(),
        "computed_by": "physics.power_conversion.solver.solve_power_conversion",
        "result_filename": RESULT_FILENAME,
        "reuse": [
            "physics.thermal_hydraulics.coolant_properties.evaluate_coolant_state",
            "physics.thermal_hydraulics.coolant_properties.T_from_h",
            "physics.thermal_hydraulics.coolant_properties.saturation_properties",
            "physics.thermal_hydraulics.friction.churchill_friction_factor",
            "physics.thermal_hydraulics.friction.form_loss_pressure_drop_Pa",
            "physics.thermal_hydraulics.two_phase.friedel_two_phase_multiplier",
            "physics.power_conversion.mwt_bounds.reject_user_mwt_override",
        ],
    }
    payload = _apply_review_checks(
        payload,
        pc=pc,
        start=start_state,
        end=state,
        sinks=sinks,
        thermal_power_W=thermal_power_W,
        q_in_W=q_in,
        tolerance=tolerance,
        heat_allocation=heat_allocation,
    )
    payload = _omit_none(payload)
    if output_path is not None:
        Path(output_path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


def _apply_review_checks(
    payload: dict[str, Any],
    *,
    pc: Mapping[str, Any],
    start: CycleState,
    end: CycleState,
    sinks: Sequence[Mapping[str, Any]],
    thermal_power_W: float,
    q_in_W: float,
    tolerance: float,
    extra_source_temperatures_K: Sequence[float] | None = None,
    undelivered_reactor_heat_W: float = 0.0,
    heat_allocation: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    _assert_heat_input_matches_thermal_power(q_in_W, thermal_power_W, tolerance)
    payload["cycle_closure"] = _cycle_closure(start, end, tolerance)
    payload["carnot"] = _carnot_check(
        eta_th=float(payload["thermal_efficiency_net"]),
        results=payload["components"],
        sinks=sinks,
        extra_source_temperatures_K=extra_source_temperatures_K,
    )
    moisture, moisture_flags = _moisture_limit_report(pc, payload["components"])
    payload["moisture_limit"] = moisture
    flags = list(payload.get("flags") or [])
    flags.extend(moisture_flags)
    payload["flags"] = flags
    if moisture_flags:
        payload["usable_for_final_margins"] = False
    payload["heat_input"] = {
        "thermal_power_W": thermal_power_W,
        "Q_in_W": q_in_W,
        "allocation_W": dict(heat_allocation or {}),
        "undelivered_reactor_heat_W": undelivered_reactor_heat_W,
    }
    payload["undelivered_reactor_heat_W"] = undelivered_reactor_heat_W
    return payload


def _check_orc_temperature_order(
    fluid: str,
    component: Mapping[str, Any],
    inlet: Mapping[str, Any] | None,
    outlet: Mapping[str, Any] | None,
) -> None:
    if not is_orc_identifier(fluid):
        return
    if not isinstance(inlet, Mapping) or not isinstance(outlet, Mapping):
        return
    if inlet.get("temp_K") is None or outlet.get("temp_K") is None:
        return
    ctype = str(component.get("component_type"))
    t_in = float(inlet["temp_K"])
    t_out = float(outlet["temp_K"])
    violated = False
    expected = ""
    if ctype in {"heater", "steam_generator", "boiler"} and t_out <= t_in:
        violated = True
        expected = "heater outlet temperature must exceed inlet temperature"
    elif ctype == "turbine" and t_out >= t_in:
        violated = True
        expected = "turbine outlet temperature must be below inlet temperature"
    elif ctype in {"condenser", "cooler"} and t_out >= t_in:
        violated = True
        expected = "condenser outlet temperature must be below inlet temperature"
    if not violated:
        return
    raise OrcConstraintError(
        f"ORC Rankine temperature-order violation on {component.get('component_id')}: {expected}",
        payload={
            "flag": "temperature_order_violated",
            "component_id": component.get("component_id"),
            "component_type": ctype,
            "inlet_temperature_K": t_in,
            "outlet_temperature_K": t_out,
            "reason": expected,
            "usable_for_final_margins": False,
        },
    )


def _state_from_payload(payload: Mapping[str, Any], fluid: str) -> CycleState:
    from physics.power_conversion.properties import state_from_hP

    return state_from_hP(
        fluid,
        float(payload["enthalpy_J_kg"]),
        float(payload["pressure_Pa"]),
        mass_flow_kg_s=payload.get("mass_flow_kg_s"),
    )


def _state_table(results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in results:
        outlet = item.get("outlet") or item.get("hot_outlet") or item.get("secondary_outlet")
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


def _component_index(components: Sequence[Mapping[str, Any]], component_id: str) -> int:
    for index, component in enumerate(components):
        if str(component["component_id"]) == component_id:
            return index
    raise PowerConversionError(f"component_id {component_id!r} is not in the declared component list")


def _apply_declared_pipes(
    pipes: Sequence[Mapping[str, Any]],
    state: CycleState,
    fluid: str,
) -> tuple[CycleState, list[dict[str, Any]], float]:
    results: list[dict[str, Any]] = []
    heat_losses = 0.0
    for pipe in pipes:
        pipe_res = evaluate_pipe(pipe, state)
        results.append(pipe_res)
        heat_losses += -float(pipe_res["Q_W"])
        state = _state_from_payload(pipe_res["outlet"], fluid)
    return state, results, heat_losses


def _solve_recuperated(**kwargs: Any) -> dict[str, Any]:
    pc = kwargs["pc"]
    selection = kwargs["selection"]
    fluid = selection["working_fluid"]
    components = _components(pc)
    thermal_power_W = float(kwargs["thermal_power_W"])
    mass_flow = float(kwargs["mass_flow"])
    heat_allocation = kwargs.get("heat_allocation") or {}
    start_state = _starting_state(pc, fluid, mass_flow)
    state = start_state
    by_type: dict[str, list[dict[str, Any]]] = {}
    for component in components:
        by_type.setdefault(component["component_type"], []).append(component)
    unsupported = [
        c["component_type"]
        for c in components
        if c["component_type"]
        not in {"compressor", "recuperator", "heater", "steam_generator", "turbine", "cooler", "pipe", "generator"}
    ]
    if unsupported:
        raise PowerConversionError(
            "recuperated cycle cannot evaluate undeclared or unsupported component types: "
            + ", ".join(unsupported)
        )
    compressor = (by_type.get("compressor") or [None])[0]
    recuperator = (by_type.get("recuperator") or [None])[0]
    heater = (by_type.get("heater") or by_type.get("steam_generator") or [None])[0]
    turbine = (by_type.get("turbine") or [None])[0]
    cooler = (by_type.get("cooler") or [None])[0]
    missing = [
        name
        for name, item in (
            ("compressor", compressor),
            ("recuperator", recuperator),
            ("heater", heater),
            ("turbine", turbine),
            ("cooler", cooler),
        )
        if item is None
    ]
    if missing:
        raise MissingPowerConversionInputError("brayton_sco2_recuperated", missing)
    if (
        len(by_type.get("compressor") or []) != 1
        or len(by_type.get("recuperator") or []) != 1
        or len((by_type.get("heater") or []) + (by_type.get("steam_generator") or [])) != 1
        or len(by_type.get("turbine") or []) != 1
        or len(by_type.get("cooler") or []) != 1
    ):
        raise PowerConversionError(
            "recuperated cycle pipe placement is ambiguous unless exactly one compressor, "
            "recuperator, heater, turbine and cooler are declared"
        )
    i_comp = _component_index(components, str(compressor["component_id"]))
    i_recup = _component_index(components, str(recuperator["component_id"]))
    i_heater = _component_index(components, str(heater["component_id"]))
    i_turb = _component_index(components, str(turbine["component_id"]))
    i_cooler = _component_index(components, str(cooler["component_id"]))
    if not (i_comp < i_recup < i_heater < i_turb < i_cooler):
        raise PowerConversionError(
            "recuperated cycle requires declared order compressor -> recuperator -> heater -> "
            "turbine -> cooler; pipes may be declared between those components"
        )
    prefix_pipes = [
        c for c in components[i_comp + 1 : i_recup] if c["component_type"] == "pipe"
    ]
    cold_pipes = [
        c for c in components[i_recup + 1 : i_heater] if c["component_type"] == "pipe"
    ]
    hot_mid_pipes = [
        c for c in components[i_heater + 1 : i_turb] if c["component_type"] == "pipe"
    ]
    hot_return_pipes = [
        c for c in components[i_turb + 1 : i_cooler] if c["component_type"] == "pipe"
    ]
    trailing_pipes = [c for c in components[i_cooler + 1 :] if c["component_type"] == "pipe"]
    leading_pipes = [c for c in components[:i_comp] if c["component_type"] == "pipe"]
    declared_pipes = [c for c in components if c["component_type"] == "pipe"]
    placed = leading_pipes + prefix_pipes + cold_pipes + hot_mid_pipes + hot_return_pipes + trailing_pipes
    if len(placed) != len(declared_pipes):
        raise PowerConversionError(
            "recuperated cycle pipe placement is undeclared or ambiguous relative to "
            "compressor, recuperator, heater, turbine and cooler"
        )

    results: list[dict[str, Any]] = []
    q_out = 0.0
    heat_losses = 0.0
    flags: list[Any] = list(kwargs.get("propagated_flags") or [])
    heater_heat = float(heat_allocation.get(str(heater["component_id"]), thermal_power_W))

    state, lead_res, lead_loss = _apply_declared_pipes(leading_pipes, state, fluid)
    results.extend(lead_res)
    heat_losses += lead_loss
    q_out += lead_loss

    comp = evaluate_pump_or_compressor(compressor, state, kind="compressor")
    results.append(comp)
    state = _state_from_payload(comp["outlet"], fluid)
    w_comp = float(comp["shaft_work_W"])
    state, prefix_res, prefix_loss = _apply_declared_pipes(prefix_pipes, state, fluid)
    results.extend(prefix_res)
    heat_losses += prefix_loss
    q_out += prefix_loss
    cold_in = state

    max_iter = 48
    enthalpy_tol = 1.0e-6
    heater_res = None
    turb = None
    rec = None
    cold_pipe_results: list[dict[str, Any]] = []
    hot_mid_results: list[dict[str, Any]] = []

    def _heater_in_from_cold_out(cold_out: CycleState) -> tuple[CycleState, list[dict[str, Any]], float]:
        return _apply_declared_pipes(cold_pipes, cold_out, fluid)

    def _evaluate_at(
        heater_in_state: CycleState,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]], float]:
        heater_eval = evaluate_heater(heater, heater_in_state, heater_heat)
        hot_state = _state_from_payload(heater_eval["outlet"], fluid)
        mid_state, mid_res, mid_loss = _apply_declared_pipes(hot_mid_pipes, hot_state, fluid)
        turb_eval = evaluate_turbine(turbine, mid_state)
        rec_eval = evaluate_recuperator(
            recuperator, _state_from_payload(turb_eval["outlet"], fluid), cold_in
        )
        return heater_eval, turb_eval, rec_eval, mid_res, mid_loss

    cold_dp = float(
        recuperator["cold_pressure_drop_Pa"]["value"]
        if isinstance(recuperator["cold_pressure_drop_Pa"], Mapping)
        else recuperator["cold_pressure_drop_Pa"]
    )
    lo_cold = state_from_hP(
        fluid,
        float(cold_in.enthalpy_J_kg),
        float(cold_in.pressure_Pa) - cold_dp,
        mass_flow_kg_s=mass_flow,
    )
    lo_state, _, _ = _heater_in_from_cold_out(lo_cold)
    heater_res, turb, rec, hot_mid_results, _ = _evaluate_at(lo_state)
    matched_lo, _, _ = _heater_in_from_cold_out(rec["_cold_outlet_state"])
    lo_res = float(matched_lo.enthalpy_J_kg) - float(lo_state.enthalpy_J_kg)
    if lo_res <= 0.0:
        heater_in, cold_pipe_results, cold_loss = _heater_in_from_cold_out(rec["_cold_outlet_state"])
        heater_res, turb, rec, hot_mid_results, mid_loss = _evaluate_at(heater_in)
        heat_losses += cold_loss + mid_loss
        q_out += cold_loss + mid_loss
    else:
        if cold_in.temp_K is None:
            raise PowerConversionError("recuperator cold inlet temperature unavailable")
        hi_state = None
        heater_hi = turb_hi = rec_hi = None
        hi_res = 1.0
        hi_mid: list[dict[str, Any]] = []
        for step in range(1, 80):
            trial_T = float(cold_in.temp_K) + 5.0 * step
            trial_cold = state_from_TP(
                fluid,
                trial_T,
                float(cold_in.pressure_Pa) - cold_dp,
                mass_flow_kg_s=mass_flow,
            )
            trial, _, _ = _heater_in_from_cold_out(trial_cold)
            try:
                heater_hi, turb_hi, rec_hi, hi_mid, _ = _evaluate_at(trial)
            except PowerConversionError:
                break
            matched_hi, _, _ = _heater_in_from_cold_out(rec_hi["_cold_outlet_state"])
            hi_res = float(matched_hi.enthalpy_J_kg) - float(trial.enthalpy_J_kg)
            hi_state = trial
            if hi_res <= 0.0:
                break
        if hi_state is None or hi_res > 0.0:
            raise PowerConversionError(
                "recuperated cycle has no closed recuperator fixed point in the searched enthalpy range"
            )
        heater_res, turb, rec, hot_mid_results = heater_hi, turb_hi, rec_hi, hi_mid
        for _ in range(max_iter):
            mid_h = 0.5 * (float(lo_state.enthalpy_J_kg) + float(hi_state.enthalpy_J_kg))
            mid_state = state_from_hP(
                fluid,
                mid_h,
                float(hi_state.pressure_Pa),
                mass_flow_kg_s=mass_flow,
            )
            heater_res, turb, rec, hot_mid_results, _ = _evaluate_at(mid_state)
            matched, _, _ = _heater_in_from_cold_out(rec["_cold_outlet_state"])
            residual = float(matched.enthalpy_J_kg) - mid_h
            if abs(residual) <= enthalpy_tol * max(abs(mid_h), 1.0):
                break
            if residual > 0.0:
                lo_state = mid_state
            else:
                hi_state = mid_state
        else:
            raise PowerConversionError("recuperated cycle iteration did not converge")
        heater_in, cold_pipe_results, cold_loss = _heater_in_from_cold_out(rec["_cold_outlet_state"])
        heater_res, turb, rec, hot_mid_results, mid_loss = _evaluate_at(heater_in)
        heat_losses += cold_loss + mid_loss
        q_out += cold_loss + mid_loss

    results.extend(cold_pipe_results)
    results.append(heater_res)
    results.extend(hot_mid_results)
    results.append(turb)
    results.append({k: v for k, v in rec.items() if not str(k).startswith("_")})
    cooler_in = rec["_hot_outlet_state"]
    cooler_in, hot_res, hot_loss = _apply_declared_pipes(hot_return_pipes, cooler_in, fluid)
    results.extend(hot_res)
    heat_losses += hot_loss
    q_out += hot_loss
    sink = kwargs["sinks"][0]
    cool = evaluate_condenser_or_cooler(cooler, cooler_in, sink=sink)
    results.append(cool)
    q_out += -float(cool["Q_W"])
    end_state = _state_from_payload(cool["outlet"], fluid)
    end_state, trail_res, trail_loss = _apply_declared_pipes(trailing_pipes, end_state, fluid)
    results.extend(trail_res)
    heat_losses += trail_loss
    q_out += trail_loss
    q_in = float(heater_res["Q_W"])
    w_turbine = float(turb["W_W"])
    return _finalize(
        selection=selection,
        thermal_power_W=thermal_power_W,
        thermal_power_source=kwargs["thermal_power_source"],
        mass_flow=mass_flow,
        results=results,
        q_in=q_in,
        q_out=q_out,
        w_turbine=w_turbine,
        w_pump_shaft=w_comp,
        heat_losses=heat_losses,
        mass_residuals=[0.0],
        flags=flags,
        generator_in=kwargs["generator_in"],
        aux=kwargs["aux"],
        motor_eta=kwargs["motor_eta"],
        sinks_report=[
            {
                "heat_sink_id": sink["heat_sink_id"],
                "heat_sink_type": sink["heat_sink_type"],
                "heat_rejection_W": -float(cool["Q_W"]),
                "sink_temperature_K": sink["sink_temperature_K"],
                "sink_pressure_Pa": sink["sink_pressure_Pa"],
                "component_id": cooler["component_id"],
            }
        ],
        balance_relative_tolerance=kwargs["balance_relative_tolerance"],
        output_path=kwargs["output_path"],
        has_pump_or_comp=True,
        pc=pc,
        start_state=start_state,
        end_state=end_state,
        sinks=kwargs["sinks"],
        heat_allocation=heat_allocation,
    )


def _solve_split_sinks(**kwargs: Any) -> dict[str, Any]:
    pc = kwargs["pc"]
    selection = kwargs["selection"]
    fluid = selection["working_fluid"]
    components = kwargs["components"]
    sinks = kwargs["sinks"]
    thermal_power_W = float(kwargs["thermal_power_W"])
    mass_flow = float(kwargs["mass_flow"])
    state = _starting_state(pc, fluid, mass_flow)
    results: list[dict[str, Any]] = []
    q_in = 0.0
    q_out = 0.0
    w_turbine = 0.0
    w_pump = 0.0
    heat_losses = 0.0
    flags: list[Any] = list(kwargs.get("propagated_flags") or [])
    sink_by_id = {s["heat_sink_id"]: s for s in sinks}
    branch_outlets: list[CycleState] = []
    sink_results: list[dict[str, Any]] = []
    condensers = [c for c in components if c["component_type"] in {"condenser", "cooler"}]

    for component in components:
        ctype = component["component_type"]
        if ctype in {"pump", "compressor"}:
            result = evaluate_pump_or_compressor(component, state, kind=ctype)
            w_pump += float(result["shaft_work_W"])
            state = _state_from_payload(result["outlet"], fluid)
            results.append(result)
        elif ctype in {"heater", "steam_generator", "boiler"}:
            heat = kwargs["heat_allocation"][str(component["component_id"])]
            result = evaluate_heater(component, state, heat)
            q_in += float(result["Q_W"])
            state = _state_from_payload(result["outlet"], fluid)
            results.append(result)
        elif ctype == "pipe":
            result = evaluate_pipe(component, state)
            heat_losses += -float(result["Q_W"])
            q_out += -float(result["Q_W"])
            state = _state_from_payload(result["outlet"], fluid)
            results.append(result)
        elif ctype == "turbine":
            result = evaluate_turbine(component, state)
            w_turbine += float(result["W_W"])
            state = _state_from_payload(result["outlet"], fluid)
            results.append(result)
        elif ctype == "splitter":
            result = evaluate_splitter(component, state, sinks)
            results.append({k: v for k, v in result.items() if not str(k).startswith("_")})
            for branch in result["_branch_states"]:
                sink_id = branch["heat_sink_id"]
                condenser = next(
                    (c for c in condensers if c.get("heat_sink_id") == sink_id),
                    None,
                )
                if condenser is None:
                    raise MissingPowerConversionInputError(
                        "splitter", [f"condenser/cooler for heat_sink_id={sink_id}"]
                    )
                cres = evaluate_condenser_or_cooler(
                    condenser, branch["state"], sink=sink_by_id[sink_id]
                )
                results.append(cres)
                q_out += -float(cres["Q_W"])
                branch_outlets.append(_state_from_payload(cres["outlet"], fluid))
                sink_results.append(
                    {
                        "heat_sink_id": sink_id,
                        "heat_sink_type": sink_by_id[sink_id]["heat_sink_type"],
                        "heat_rejection_W": -float(cres["Q_W"]),
                        "sink_temperature_K": sink_by_id[sink_id]["sink_temperature_K"],
                        "sink_pressure_Pa": sink_by_id[sink_id]["sink_pressure_Pa"],
                        "split_fraction": branch["split_fraction"],
                        "component_id": condenser["component_id"],
                    }
                )
        elif ctype in {"condenser", "cooler"}:
            continue
        elif ctype == "mixer":
            result = evaluate_mixer(component, branch_outlets)
            results.append({k: v for k, v in result.items() if not str(k).startswith("_")})
            state = result["_outlet_state"]
        elif ctype == "generator":
            continue
        else:
            raise PowerConversionError(f"split-sink path cannot evaluate {ctype!r}")

    mass_residual = mass_flow - float(state.mass_flow_kg_s or 0.0)
    return _finalize(
        selection=selection,
        thermal_power_W=thermal_power_W,
        thermal_power_source=kwargs["thermal_power_source"],
        mass_flow=mass_flow,
        results=results,
        q_in=q_in,
        q_out=q_out,
        w_turbine=w_turbine,
        w_pump_shaft=w_pump,
        heat_losses=heat_losses,
        mass_residuals=[mass_residual],
        flags=flags,
        generator_in=kwargs["generator_in"],
        aux=kwargs["aux"],
        motor_eta=kwargs["motor_eta"],
        sinks_report=sink_results,
        balance_relative_tolerance=kwargs["balance_relative_tolerance"],
        output_path=kwargs["output_path"],
        has_pump_or_comp=True,
        pc=pc,
        start_state=_starting_state(pc, fluid, mass_flow),
        end_state=state,
        sinks=sinks,
        heat_allocation=kwargs.get("heat_allocation"),
    )


def _solve_combined_indirect(**kwargs: Any) -> dict[str, Any]:
    pc = kwargs["pc"]
    selection = kwargs["selection"]
    primary = selection["primary_fluid"]
    secondary = selection["working_fluid"]
    if primary is None:
        raise MissingPowerConversionInputError("combined_indirect", ["primary_fluid"])
    components = kwargs["components"]
    ihx = next((c for c in components if c["component_type"] == "intermediate_heat_exchanger"), None)
    if ihx is None:
        raise MissingPowerConversionInputError(
            "combined_indirect", ["intermediate_heat_exchanger component"]
        )
    extra_heaters = [
        c
        for c in components
        if c["component_type"] in {"heater", "steam_generator", "boiler", "reheater"}
        and c.get("loop", "secondary") != "primary"
    ]
    if extra_heaters:
        ids = ", ".join(str(c["component_id"]) for c in extra_heaters)
        raise PowerConversionError(
            "combined_indirect path does not support a secondary reheater or additional "
            f"heater ({ids}); heat input is the intermediate heat exchanger only"
        )
    primary_inlet = pc.get("primary_inlet")
    if not isinstance(primary_inlet, Mapping):
        raise MissingPowerConversionInputError("combined_indirect", ["primary_inlet"])
    require_fields(
        primary_inlet,
        ("temperature_K", "pressure_Pa", "mass_flow_kg_s"),
        "primary_inlet",
    )
    primary_state = state_from_TP(
        primary,
        float(primary_inlet["temperature_K"]),
        float(primary_inlet["pressure_Pa"]),
        mass_flow_kg_s=float(primary_inlet["mass_flow_kg_s"]),
    )
    # Secondary loop uses the Rankine/Brayton path after IHX replaces the heater.
    secondary_components = [
        c
        for c in components
        if c["component_type"] not in {"intermediate_heat_exchanger"}
        and c.get("loop", "secondary") != "primary"
    ]
    mass_flow = pc.get("mass_flow_kg_s")
    if mass_flow is None:
        raise MissingPowerConversionInputError(
            "combined_indirect", ["power_conversion.mass_flow_kg_s"]
        )
    mass_flow = float(mass_flow)
    state = _starting_state(pc, secondary, mass_flow)
    results: list[dict[str, Any]] = []
    q_in = 0.0
    q_out = 0.0
    w_turbine = 0.0
    w_pump = 0.0
    heat_losses = 0.0
    sink_results: list[dict[str, Any]] = []
    sinks = kwargs["sinks"]
    sink_by_id = {s["heat_sink_id"]: s for s in sinks}

    for component in secondary_components:
        ctype = component["component_type"]
        if ctype in {"pump", "compressor"}:
            result = evaluate_pump_or_compressor(component, state, kind=ctype)
            w_pump += float(result["shaft_work_W"])
            state = _state_from_payload(result["outlet"], secondary)
            results.append(result)
        elif ctype == "intermediate_heat_exchanger" or ctype in {"heater", "steam_generator", "boiler"}:
            continue
        elif ctype == "pipe":
            result = evaluate_pipe(component, state)
            heat_losses += -float(result["Q_W"])
            q_out += -float(result["Q_W"])
            state = _state_from_payload(result["outlet"], secondary)
            results.append(result)
        elif ctype == "turbine":
            # IHX must precede the turbine.
            ihx_heat = kwargs.get("heat_allocation", {}).get(
                str(ihx["component_id"]), float(kwargs["thermal_power_W"])
            )
            ihx_res = evaluate_intermediate_heat_exchanger(
                ihx, primary_state, state, float(ihx_heat)
            )
            results.append({k: v for k, v in ihx_res.items() if not str(k).startswith("_")})
            q_in += float(ihx_res["Q_W"])
            state = ihx_res["_secondary_outlet_state"]
            result = evaluate_turbine(component, state)
            w_turbine += float(result["W_W"])
            state = _state_from_payload(result["outlet"], secondary)
            results.append(result)
        elif ctype in {"condenser", "cooler"}:
            sink = sink_by_id[str(component.get("heat_sink_id") or sinks[0]["heat_sink_id"])]
            result = evaluate_condenser_or_cooler(component, state, sink=sink)
            q_out += -float(result["Q_W"])
            state = _state_from_payload(result["outlet"], secondary)
            results.append(result)
            sink_results.append(
                {
                    "heat_sink_id": sink["heat_sink_id"],
                    "heat_sink_type": sink["heat_sink_type"],
                    "heat_rejection_W": -float(result["Q_W"]),
                    "sink_temperature_K": sink["sink_temperature_K"],
                    "sink_pressure_Pa": sink["sink_pressure_Pa"],
                    "component_id": component["component_id"],
                }
            )
        elif ctype == "generator":
            continue
        else:
            raise PowerConversionError(f"combined_indirect path cannot evaluate {ctype!r}")

    if q_in <= 0.0:
        # IHX if turbine was not declared after pump
        ihx_heat = kwargs.get("heat_allocation", {}).get(
            str(ihx["component_id"]), float(kwargs["thermal_power_W"])
        )
        ihx_res = evaluate_intermediate_heat_exchanger(
            ihx, primary_state, state, float(ihx_heat)
        )
        results.append({k: v for k, v in ihx_res.items() if not str(k).startswith("_")})
        q_in += float(ihx_res["Q_W"])

    return _finalize(
        selection=selection,
        thermal_power_W=float(kwargs["thermal_power_W"]),
        thermal_power_source=kwargs["thermal_power_source"],
        mass_flow=mass_flow,
        results=results,
        q_in=q_in,
        q_out=q_out,
        w_turbine=w_turbine,
        w_pump_shaft=w_pump,
        heat_losses=heat_losses,
        mass_residuals=[0.0],
        flags=list(kwargs.get("propagated_flags") or []),
        generator_in=kwargs["generator_in"],
        aux=kwargs["aux"],
        motor_eta=kwargs["motor_eta"],
        sinks_report=sink_results,
        balance_relative_tolerance=kwargs["balance_relative_tolerance"],
        output_path=kwargs["output_path"],
        has_pump_or_comp=True,
        pc=pc,
        start_state=_starting_state(pc, secondary, mass_flow),
        end_state=state,
        sinks=sinks,
        heat_allocation=kwargs.get("heat_allocation"),
        extra_source_temperatures_K=[float(primary_inlet["temperature_K"])],
        undelivered_reactor_heat_W=float(kwargs["thermal_power_W"]) - q_in,
    )


def _finalize(**kwargs: Any) -> dict[str, Any]:
    selection = kwargs["selection"]
    thermal_power_W = float(kwargs["thermal_power_W"])
    w_turbine = float(kwargs["w_turbine"])
    w_pump_shaft = float(kwargs["w_pump_shaft"])
    generator = evaluate_generator(kwargs["generator_in"], w_turbine)
    motor_eta = kwargs["motor_eta"]
    has_pump = kwargs["has_pump_or_comp"]
    motor = 1.0 if motor_eta is None else float(motor_eta["value"])
    w_pump_electric = w_pump_shaft / motor if has_pump else 0.0
    motor_loss = w_pump_electric - w_pump_shaft
    aux = kwargs["aux"]
    gross_MWe = float(generator["gross_electric_W"]) / 1.0e6
    net_W = float(generator["gross_electric_W"]) - w_pump_electric - float(aux["value"])
    net_MWe = net_W / 1.0e6
    thermal_MWt = thermal_power_W / 1.0e6
    tolerance = (
        BALANCE_RELATIVE_TOLERANCE
        if kwargs["balance_relative_tolerance"] is None
        else float(kwargs["balance_relative_tolerance"])
    )
    flags = list(kwargs["flags"])
    for item in kwargs["results"]:
        flags.extend(item.get("flags") or [])
    usable = not flags
    _cycle_closure(kwargs["start_state"], kwargs["end_state"], tolerance)
    cycle_energy = _balance(
        q_in_W=float(kwargs["q_in"]),
        w_in_W=w_pump_shaft,
        q_out_W=float(kwargs["q_out"]),
        w_out_W=w_turbine,
        losses_W=0.0,
        mass_residuals=kwargs["mass_residuals"] or [0.0],
        tolerance=tolerance,
    )
    payload = {
        "correlation_id": "POWER-CONVERSION-COMPONENTS",
        "citation": (
            "Nuclear engineer pre-M4 sign-off item 20; Rev 5 Section 2.7; "
            "CoolProp 8.1.0 / IAPWS-IF97"
        ),
        "thermodynamic_cycle": selection["thermodynamic_cycle"],
        "working_fluid": selection["working_fluid"],
        "primary_fluid": selection["primary_fluid"],
        "selection_order": selection["selection_order"],
        "thermal_power_W": thermal_power_W,
        "thermal_power_MWt": thermal_MWt,
        "thermal_power_source": kwargs["thermal_power_source"],
        "mass_flow_kg_s": kwargs["mass_flow"],
        "gross_MWe": gross_MWe,
        "net_MWe": net_MWe,
        "thermal_efficiency_net": net_MWe / thermal_MWt,
        "losses": {
            "generator_loss_W": generator["generator_loss_W"],
            "pump_compressor_shaft_work_W": w_pump_shaft,
            "pump_compressor_electric_work_W": w_pump_electric,
            "motor_loss_W": motor_loss,
            "auxiliary_power_W": aux["value"],
            "transport_heat_loss_W": kwargs["heat_losses"],
        },
        "generator": generator,
        "motor_efficiency": motor_eta,
        "auxiliary_power": aux,
        "heat_sinks": kwargs["sinks_report"],
        "components": kwargs["results"],
        "state_table": _state_table(kwargs["results"]),
        "balances": cycle_energy,
        "unavailable_efficiency_sources": unavailable_efficiency_sources(),
        "flags": flags,
        "usable_for_final_margins": usable,
        "coolprop_available": coolprop_available(),
        "computed_by": "physics.power_conversion.solver.solve_power_conversion",
        "result_filename": RESULT_FILENAME,
        "reuse": [
            "physics.thermal_hydraulics.coolant_properties.evaluate_coolant_state",
            "physics.thermal_hydraulics.coolant_properties.T_from_h",
            "physics.thermal_hydraulics.coolant_properties.saturation_properties",
            "physics.thermal_hydraulics.friction.churchill_friction_factor",
            "physics.thermal_hydraulics.friction.form_loss_pressure_drop_Pa",
            "physics.thermal_hydraulics.two_phase.friedel_two_phase_multiplier",
            "physics.power_conversion.mwt_bounds.reject_user_mwt_override",
        ],
    }
    payload = _apply_review_checks(
        payload,
        pc=kwargs["pc"],
        start=kwargs["start_state"],
        end=kwargs["end_state"],
        sinks=kwargs["sinks"],
        thermal_power_W=thermal_power_W,
        q_in_W=float(kwargs["q_in"]),
        tolerance=tolerance,
        extra_source_temperatures_K=kwargs.get("extra_source_temperatures_K"),
        undelivered_reactor_heat_W=float(kwargs.get("undelivered_reactor_heat_W") or 0.0),
        heat_allocation=kwargs.get("heat_allocation"),
    )
    payload = _omit_none(payload)
    if kwargs["output_path"] is not None:
        Path(kwargs["output_path"]).write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    return payload
