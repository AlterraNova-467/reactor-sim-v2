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
    PowerConversionError,
)
from physics.power_conversion.inputs import (
    require_cited_efficiency,
    require_cited_number,
    require_fields,
    unavailable_efficiency_sources,
)
from physics.power_conversion.mwt_bounds import reject_user_mwt_override
from physics.power_conversion.properties import (
    CycleState,
    coolprop_available,
    require_coolprop,
    state_from_hP,
    state_from_TP,
)
from physics.power_conversion.selection import select_cycle_and_fluid

# Numerical balance tolerance. Not a physics value.
BALANCE_RELATIVE_TOLERANCE = 1.0e-6
RESULT_FILENAME = "power_conversion_result.json"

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
    closed = energy_rel <= tolerance and mass_abs <= tolerance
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
    selection = select_cycle_and_fluid(
        pc.get("thermodynamic_cycle"),
        pc.get("working_fluid"),
        primary_fluid=pc.get("primary_fluid"),
    )
    fluid = selection["working_fluid"]
    components = _components(pc)
    sinks = _heat_sinks(pc)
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
        )
    state = _starting_state(pc, fluid, mass_flow)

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
            heat = thermal_power_W
            if selection["requires_primary_fluid"]:
                # Combined/indirect: heater Q is applied after IHX if present.
                heat = thermal_power_W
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
    payload = _omit_none(payload)
    if output_path is not None:
        Path(output_path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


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


def _solve_recuperated(**kwargs: Any) -> dict[str, Any]:
    pc = kwargs["pc"]
    selection = kwargs["selection"]
    fluid = selection["working_fluid"]
    components = _components(pc)
    thermal_power_W = float(kwargs["thermal_power_W"])
    mass_flow = float(kwargs["mass_flow"])
    state = _starting_state(pc, fluid, mass_flow)
    by_type: dict[str, list[dict[str, Any]]] = {}
    for component in components:
        by_type.setdefault(component["component_type"], []).append(component)
    compressor = (by_type.get("compressor") or [None])[0]
    recuperator = (by_type.get("recuperator") or [None])[0]
    heater = (by_type.get("heater") or by_type.get("steam_generator") or [None])[0]
    turbine = (by_type.get("turbine") or [None])[0]
    cooler = (by_type.get("cooler") or by_type.get("condenser") or [None])[0]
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
    pipes = by_type.get("pipe") or []
    results: list[dict[str, Any]] = []
    q_out = 0.0
    heat_losses = 0.0
    w_comp = 0.0
    flags: list[Any] = list(kwargs.get("propagated_flags") or [])

    comp = evaluate_pump_or_compressor(compressor, state, kind="compressor")
    results.append(comp)
    cold_in = _state_from_payload(comp["outlet"], fluid)
    w_comp = float(comp["shaft_work_W"])

    # Heater and turbine first-pass without recuperation is not used.
    # Recuperator needs turbine outlet. Iterate the closed recuperated loop.
    # Bisection on recuperator cold-outlet enthalpy. Numerical settings, not physics values.
    max_iter = 48
    enthalpy_tol = 1.0e-6
    heater_res = None
    turb = None
    rec = None

    def _evaluate_at(heater_in_state: CycleState) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        heater_eval = evaluate_heater(heater, heater_in_state, thermal_power_W)
        turb_eval = evaluate_turbine(
            turbine, _state_from_payload(heater_eval["outlet"], fluid)
        )
        rec_eval = evaluate_recuperator(
            recuperator, _state_from_payload(turb_eval["outlet"], fluid), cold_in
        )
        return heater_eval, turb_eval, rec_eval

    cold_dp = float(
        recuperator["cold_pressure_drop_Pa"]["value"]
        if isinstance(recuperator["cold_pressure_drop_Pa"], Mapping)
        else recuperator["cold_pressure_drop_Pa"]
    )
    lo_state = state_from_hP(
        fluid,
        float(cold_in.enthalpy_J_kg),
        float(cold_in.pressure_Pa) - cold_dp,
        mass_flow_kg_s=mass_flow,
    )
    heater_res, turb, rec = _evaluate_at(lo_state)
    lo_res = float(rec["_cold_outlet_state"].enthalpy_J_kg) - float(lo_state.enthalpy_J_kg)
    if lo_res <= 0.0:
        heater_in = rec["_cold_outlet_state"]
        heater_res, turb, rec = _evaluate_at(heater_in)
    else:
        if cold_in.temp_K is None:
            raise PowerConversionError("recuperator cold inlet temperature unavailable")
        hi_state = None
        heater_hi = turb_hi = rec_hi = None
        hi_res = 1.0
        # Raise heater-inlet temperature until the recuperator residual changes sign.
        for step in range(1, 80):
            trial_T = float(cold_in.temp_K) + 5.0 * step
            trial = state_from_TP(
                fluid,
                trial_T,
                float(cold_in.pressure_Pa) - cold_dp,
                mass_flow_kg_s=mass_flow,
            )
            try:
                heater_hi, turb_hi, rec_hi = _evaluate_at(trial)
            except PowerConversionError:
                break
            hi_res = float(rec_hi["_cold_outlet_state"].enthalpy_J_kg) - float(trial.enthalpy_J_kg)
            hi_state = trial
            if hi_res <= 0.0:
                break
        if hi_state is None or hi_res > 0.0:
            raise PowerConversionError(
                "recuperated cycle has no closed recuperator fixed point in the searched enthalpy range"
            )
        heater_res, turb, rec = heater_hi, turb_hi, rec_hi
        for _ in range(max_iter):
            mid_h = 0.5 * (float(lo_state.enthalpy_J_kg) + float(hi_state.enthalpy_J_kg))
            mid_state = state_from_hP(
                fluid,
                mid_h,
                float(hi_state.pressure_Pa),
                mass_flow_kg_s=mass_flow,
            )
            heater_res, turb, rec = _evaluate_at(mid_state)
            residual = float(rec["_cold_outlet_state"].enthalpy_J_kg) - mid_h
            if abs(residual) <= enthalpy_tol * max(abs(mid_h), 1.0):
                break
            if residual > 0.0:
                lo_state = mid_state
            else:
                hi_state = mid_state
        else:
            raise PowerConversionError("recuperated cycle iteration did not converge")
        # Final consistent evaluation at the recuperator cold outlet.
        heater_res, turb, rec = _evaluate_at(rec["_cold_outlet_state"])

    results.extend([heater_res, turb, {k: v for k, v in rec.items() if not str(k).startswith("_")}])
    cooler_in = rec["_hot_outlet_state"]
    for pipe in pipes:
        pipe_res = evaluate_pipe(pipe, cooler_in)
        results.append(pipe_res)
        heat_losses += -float(pipe_res["Q_W"])
        q_out += -float(pipe_res["Q_W"])
        cooler_in = _state_from_payload(pipe_res["outlet"], fluid)
    sink = kwargs["sinks"][0]
    cool = evaluate_condenser_or_cooler(cooler, cooler_in, sink=sink)
    results.append(cool)
    q_out += -float(cool["Q_W"])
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
            result = evaluate_heater(component, state, thermal_power_W)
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
            ihx_res = evaluate_intermediate_heat_exchanger(
                ihx, primary_state, state, float(kwargs["thermal_power_W"])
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
        ihx_res = evaluate_intermediate_heat_exchanger(
            ihx, primary_state, state, float(kwargs["thermal_power_W"])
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
    payload = _omit_none(payload)
    if kwargs["output_path"] is not None:
        Path(kwargs["output_path"]).write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    return payload
