"""Power-conversion component models (M4-T17).

Approved relations (POWER-CONVERSION-COMPONENTS):
- Turbine: h_out = h_in - eta_t * (h_in - h_out,s)
- Pump/compressor: h_out = h_in + (h_out,s - h_in) / eta_p
- Recuperator effectiveness with pinch check T_hot(x) >= T_cold(x) + dT_pinch
- Condenser/cooler energy balance
- Piping Darcy-Weisbach pressure drop (F3 Churchill + F8 Idelchik) and heat loss U*A*dT_lm
- Two-phase H2O pipe friction reuses M4-T08 Friedel

Every efficiency, effectiveness, pinch, U, roughness and form-loss K is an
explicit cited input or a value computed from an approved correlation. Missing
values raise MissingPowerConversionInputError.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from physics.power_conversion.errors import (
    HeatCapacityLimitError,
    MissingPowerConversionInputError,
    PowerConversionError,
    SecondLawViolationError,
)
from physics.power_conversion.inputs import (
    require_cited_efficiency,
    require_cited_number,
    require_positive,
)
from physics.power_conversion.orc import is_orc_identifier
from physics.power_conversion.properties import (
    CycleState,
    isentropic_enthalpy_J_kg,
    saturation_enthalpies,
    state_from_hP,
    state_from_TP,
)
from physics.thermal_hydraulics.friction import (
    churchill_friction_factor,
    form_loss_pressure_drop_Pa,
    friction_pressure_drop_Pa,
)
from physics.thermal_hydraulics.two_phase import friedel_two_phase_multiplier

# Numerical discretisation for the recuperator pinch traverse. Not a physics value.
RECUPERATOR_PINCH_SEGMENTS = 32
PIPE_HEAT_LOSS_MAX_ITERATIONS = 40
PIPE_HEAT_LOSS_RELATIVE_TOLERANCE = 1.0e-8


def _copy_state(state: CycleState, **changes: Any) -> CycleState:
    payload = {
        "fluid_id": state.fluid_id,
        "pressure_Pa": state.pressure_Pa,
        "temp_K": state.temp_K,
        "enthalpy_J_kg": state.enthalpy_J_kg,
        "entropy_J_kgK": state.entropy_J_kgK,
        "density_kg_m3": state.density_kg_m3,
        "viscosity_Pa_s": state.viscosity_Pa_s,
        "quality": state.quality,
        "phase": state.phase,
        "mass_flow_kg_s": state.mass_flow_kg_s,
        "backend": state.backend,
        "flags": list(state.flags),
        "notes": list(state.notes),
        "usable_for_final_margins": state.usable_for_final_margins,
        "out_of_validity_range": state.out_of_validity_range,
    }
    payload.update(changes)
    return CycleState(**payload)


def _require_inlet(state: CycleState, calculation: str) -> None:
    missing: list[str] = []
    if state.enthalpy_J_kg is None:
        missing.append("inlet.enthalpy_J_kg")
    if state.entropy_J_kgK is None:
        missing.append("inlet.entropy_J_kgK")
    if state.mass_flow_kg_s is None:
        missing.append("inlet.mass_flow_kg_s")
    if missing:
        raise MissingPowerConversionInputError(calculation, missing)


def _component_result(
    *,
    component_id: str,
    component_type: str,
    inlet: CycleState,
    outlet: CycleState,
    heat_W: float,
    work_W: float,
    pressure_drop_Pa: float,
    extras: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    flags = list(inlet.flags) + list(outlet.flags)
    usable = inlet.usable_for_final_margins and outlet.usable_for_final_margins and not flags
    result = {
        "component_id": component_id,
        "component_type": component_type,
        "inlet": inlet.as_dict(),
        "outlet": outlet.as_dict(),
        "mass_flow_kg_s": outlet.mass_flow_kg_s,
        "Q_W": heat_W,
        "W_W": work_W,
        "pressure_drop_Pa": pressure_drop_Pa,
        "dP_Pa": pressure_drop_Pa,
        "flags": flags,
        "usable_for_final_margins": usable,
        "out_of_validity_range": bool(flags)
        or inlet.out_of_validity_range
        or outlet.out_of_validity_range,
    }
    if extras:
        result.update(dict(extras))
    return result


def evaluate_turbine(component: Mapping[str, Any], inlet: CycleState) -> dict[str, Any]:
    cid = str(component.get("component_id") or "turbine")
    calc = f"turbine:{cid}"
    _require_inlet(inlet, calc)
    eta = require_cited_efficiency(component, "isentropic_efficiency", calc)
    p_out = require_positive(component, "outlet_pressure_Pa", calc)
    h_in = float(inlet.enthalpy_J_kg)
    s_in = float(inlet.entropy_J_kgK)
    h_out_s, backend = isentropic_enthalpy_J_kg(inlet.fluid_id, s_in, p_out)
    if h_out_s >= h_in:
        raise PowerConversionError(
            f"{calc}: isentropic turbine outlet enthalpy is not below the inlet enthalpy"
        )
    h_out = h_in - eta["value"] * (h_in - h_out_s)
    outlet = state_from_hP(
        inlet.fluid_id, h_out, p_out, mass_flow_kg_s=inlet.mass_flow_kg_s
    )
    work_W = float(inlet.mass_flow_kg_s) * (h_in - h_out)
    return _component_result(
        component_id=cid,
        component_type="turbine",
        inlet=inlet,
        outlet=outlet,
        heat_W=0.0,
        work_W=work_W,
        pressure_drop_Pa=float(inlet.pressure_Pa) - p_out,
        extras={
            "isentropic_efficiency": eta,
            "h_out_s_J_kg": h_out_s,
            "isentropic_backend": backend,
            "formula": "h_out = h_in - eta_t * (h_in - h_out,s)",
            "citation": "POWER-CONVERSION-COMPONENTS; Nuclear engineer item 20",
        },
    )


def evaluate_pump_or_compressor(
    component: Mapping[str, Any], inlet: CycleState, *, kind: str
) -> dict[str, Any]:
    cid = str(component.get("component_id") or kind)
    calc = f"{kind}:{cid}"
    _require_inlet(inlet, calc)
    eta = require_cited_efficiency(component, "isentropic_efficiency", calc)
    p_out = require_positive(component, "outlet_pressure_Pa", calc)
    if p_out <= float(inlet.pressure_Pa):
        raise PowerConversionError(f"{calc}: outlet_pressure_Pa must exceed inlet pressure")
    h_in = float(inlet.enthalpy_J_kg)
    s_in = float(inlet.entropy_J_kgK)
    h_out_s, backend = isentropic_enthalpy_J_kg(inlet.fluid_id, s_in, p_out)
    if h_out_s <= h_in:
        raise PowerConversionError(
            f"{calc}: isentropic {kind} outlet enthalpy is not above the inlet enthalpy"
        )
    h_out = h_in + (h_out_s - h_in) / eta["value"]
    outlet = state_from_hP(
        inlet.fluid_id, h_out, p_out, mass_flow_kg_s=inlet.mass_flow_kg_s
    )
    work_W = float(inlet.mass_flow_kg_s) * (h_out - h_in)
    return _component_result(
        component_id=cid,
        component_type=kind,
        inlet=inlet,
        outlet=outlet,
        heat_W=0.0,
        work_W=-work_W,
        pressure_drop_Pa=float(inlet.pressure_Pa) - p_out,
        extras={
            "isentropic_efficiency": eta,
            "h_out_s_J_kg": h_out_s,
            "isentropic_backend": backend,
            "shaft_work_W": work_W,
            "formula": "h_out = h_in + (h_out,s - h_in) / eta_p",
            "citation": "POWER-CONVERSION-COMPONENTS; Nuclear engineer item 20",
        },
    )


def evaluate_heater(component: Mapping[str, Any], inlet: CycleState, heat_W: float) -> dict[str, Any]:
    cid = str(component.get("component_id") or "heater")
    calc = f"heater:{cid}"
    if inlet.enthalpy_J_kg is None or inlet.mass_flow_kg_s is None:
        raise MissingPowerConversionInputError(calc, ["inlet.enthalpy_J_kg", "inlet.mass_flow_kg_s"])
    if heat_W <= 0.0:
        raise PowerConversionError(f"{calc}: heat input must be positive")
    dP = 0.0
    pipe_drop = None
    if "pressure_drop_Pa" in component and component["pressure_drop_Pa"] is not None:
        dP = require_cited_number(
            component, "pressure_drop_Pa", calc, minimum=0.0, allow_zero=True
        )["value"]
    elif component.get("pressure_drop_model") == "pipe":
        pipe_drop = _pipe_pressure_drop(component, inlet, calc)
        dP = float(pipe_drop["pressure_drop_Pa"])
    else:
        raise MissingPowerConversionInputError(
            calc, ["pressure_drop_Pa (or pressure_drop_model=pipe with pipe geometry)"]
        )
    p_out = float(inlet.pressure_Pa) - dP
    if p_out <= 0.0:
        raise PowerConversionError(f"{calc}: heater outlet pressure is not positive")
    h_out = float(inlet.enthalpy_J_kg) + heat_W / float(inlet.mass_flow_kg_s)
    outlet = state_from_hP(
        inlet.fluid_id, h_out, p_out, mass_flow_kg_s=inlet.mass_flow_kg_s
    )
    return _component_result(
        component_id=cid,
        component_type=str(component.get("component_type") or "heater"),
        inlet=inlet,
        outlet=outlet,
        heat_W=heat_W,
        work_W=0.0,
        pressure_drop_Pa=dP,
        extras={
            "energy_balance": "h_out = h_in + Q / m",
            **({"pipe_pressure_drop": pipe_drop} if pipe_drop is not None else {}),
        },
    )


def _lmtd(dt1: float, dt2: float) -> float:
    if dt1 <= 0.0 or dt2 <= 0.0:
        raise SecondLawViolationError(
            f"pipe heat-loss LMTD requires positive terminal temperature differences, got {dt1}, {dt2}"
        )
    if abs(dt1 - dt2) <= 0.0:
        return dt1
    return (dt1 - dt2) / math.log(dt1 / dt2)


def _pipe_geometry(component: Mapping[str, Any], calc: str) -> dict[str, float]:
    missing = [
        name
        for name in ("length_m", "hydraulic_diameter_m", "flow_area_m2")
        if name not in component or component[name] is None
    ]
    if missing:
        raise MissingPowerConversionInputError(calc, missing)
    length = float(component["length_m"])
    d_h = float(component["hydraulic_diameter_m"])
    area = float(component["flow_area_m2"])
    if length <= 0.0 or d_h <= 0.0 or area <= 0.0:
        raise PowerConversionError(f"{calc}: pipe length, diameter and area must be positive")
    if "relative_roughness" in component and component["relative_roughness"] is not None:
        rr = float(component["relative_roughness"])
    elif "surface_roughness_m" in component and component["surface_roughness_m"] is not None:
        rr = float(component["surface_roughness_m"]) / d_h
    else:
        raise MissingPowerConversionInputError(
            calc, ["relative_roughness (or surface_roughness_m)"]
        )
    if rr < 0.0:
        raise PowerConversionError(f"{calc}: relative roughness must be >= 0")
    return {
        "length_m": length,
        "hydraulic_diameter_m": d_h,
        "flow_area_m2": area,
        "relative_roughness": rr,
    }


def _pipe_pressure_drop(component: Mapping[str, Any], inlet: CycleState, calc: str) -> dict[str, Any]:
    geom = _pipe_geometry(component, calc)
    if inlet.mass_flow_kg_s is None:
        raise MissingPowerConversionInputError(calc, ["inlet.mass_flow_kg_s"])
    mass_flux = float(inlet.mass_flow_kg_s) / geom["flow_area_m2"]
    two_phase = inlet.quality is not None and 0.0 < float(inlet.quality) < 1.0
    flags: list[Any] = []
    notes: list[str] = []
    if two_phase:
        if inlet.fluid_id != "H2O":
            raise PowerConversionError(
                f"{calc}: two-phase pipe pressure drop is implemented only for H2O using M4-T08 Friedel"
            )
        sat = saturation_enthalpies("H2O", inlet.pressure_Pa)
        friedel = friedel_two_phase_multiplier(
            quality=float(inlet.quality),
            mass_flux_kg_m2_s=mass_flux,
            hydraulic_diameter_m=geom["hydraulic_diameter_m"],
            rho_f=float(sat["rho_f"]),
            rho_g=float(sat["rho_g"]),
            mu_f=float(sat["mu_f"]),
            mu_g=float(sat["mu_g"]),
            sigma=float(sat["sigma"]),
            geometry="pipe",
            relative_roughness=geom["relative_roughness"],
        )
        if friedel.dp_dz_tp_Pa_m is None:
            raise PowerConversionError(f"{calc}: Friedel two-phase pressure drop unavailable")
        dP_fric = float(friedel.dp_dz_tp_Pa_m) * geom["length_m"]
        flags.extend(f.as_dict() if hasattr(f, "as_dict") else f for f in friedel.flags)
        notes.extend(friedel.notes)
        rho = inlet.density_kg_m3
        friction_model = "TP-FRIEDEL-1979"
        f_darcy = None
    else:
        if inlet.density_kg_m3 is None or inlet.viscosity_Pa_s is None:
            raise PowerConversionError(f"{calc}: single-phase pipe friction requires rho and mu")
        rho = float(inlet.density_kg_m3)
        reynolds = mass_flux * geom["hydraulic_diameter_m"] / float(inlet.viscosity_Pa_s)
        friction = churchill_friction_factor(reynolds, geom["relative_roughness"])
        dP_fric = friction_pressure_drop_Pa(
            friction.friction_factor,
            geom["length_m"],
            geom["hydraulic_diameter_m"],
            mass_flux,
            rho,
        )
        flags.extend(f.as_dict() for f in friction.flags)
        notes.extend(friction.notes)
        friction_model = friction.correlation_id
        f_darcy = friction.friction_factor
    if "form_loss_coefficients" not in component:
        raise MissingPowerConversionInputError(calc, ["form_loss_coefficients"])
    losses = component["form_loss_coefficients"]
    if not isinstance(losses, Sequence) or isinstance(losses, (str, bytes)):
        raise PowerConversionError(f"{calc}: form_loss_coefficients must be a list")
    if rho is None:
        raise PowerConversionError(f"{calc}: form-loss pressure drop requires density")
    form = form_loss_pressure_drop_Pa(mass_flux, float(rho), losses=list(losses))
    notes.extend(form.notes)
    dP = dP_fric + form.pressure_drop_Pa
    return {
        "pressure_drop_Pa": dP,
        "friction_pressure_drop_Pa": dP_fric,
        "form_pressure_drop_Pa": form.pressure_drop_Pa,
        "friction_model": friction_model,
        "darcy_friction_factor": f_darcy,
        "reynolds_or_mass_flux": mass_flux,
        "flags": flags,
        "notes": notes,
        "geometry": geom,
    }


def evaluate_pipe(component: Mapping[str, Any], inlet: CycleState) -> dict[str, Any]:
    cid = str(component.get("component_id") or "pipe")
    calc = f"pipe:{cid}"
    if inlet.enthalpy_J_kg is None or inlet.mass_flow_kg_s is None:
        raise MissingPowerConversionInputError(calc, ["inlet.enthalpy_J_kg", "inlet.mass_flow_kg_s"])
    drop = _pipe_pressure_drop(component, inlet, calc)
    p_out = float(inlet.pressure_Pa) - float(drop["pressure_drop_Pa"])
    if p_out <= 0.0:
        raise PowerConversionError(f"{calc}: pipe outlet pressure is not positive")
    heat_loss_W = 0.0
    heat_model = component.get("heat_loss_model")
    if heat_model is None:
        raise MissingPowerConversionInputError(calc, ["heat_loss_model"])
    h_out = float(inlet.enthalpy_J_kg)
    extras_heat: dict[str, Any] = {"heat_loss_model": heat_model}
    if heat_model == "adiabatic":
        citation = component.get("heat_loss_citation") or component.get("citation")
        tag = component.get("provenance_tag")
        if not citation and tag != "Unverified/Extrapolated":
            raise MissingPowerConversionInputError(
                calc, ["heat_loss_citation (or provenance_tag=Unverified/Extrapolated)"]
            )
        extras_heat["heat_loss_citation"] = citation
        extras_heat["unverified"] = not citation
    elif heat_model == "U_A_LMTD":
        u_value = require_cited_number(
            component, "overall_U_W_m2_K", calc, minimum=0.0, allow_zero=True
        )
        area = require_positive(component, "heat_transfer_area_m2", calc)
        t_amb = require_positive(component, "ambient_temperature_K", calc)
        if inlet.temp_K is None:
            raise PowerConversionError(f"{calc}: pipe heat loss requires inlet temperature")
        t_in = float(inlet.temp_K)
        # Iterate T_out from Q = U A LMTD and h_out = h_in - Q/m.
        t_out = t_in
        q_loss = 0.0
        for _ in range(PIPE_HEAT_LOSS_MAX_ITERATIONS):
            dt1 = t_in - t_amb
            dt2 = t_out - t_amb
            q_new = u_value["value"] * area * _lmtd(dt1, dt2)
            h_new = float(inlet.enthalpy_J_kg) - q_new / float(inlet.mass_flow_kg_s)
            trial = state_from_hP(inlet.fluid_id, h_new, p_out, mass_flow_kg_s=inlet.mass_flow_kg_s)
            if trial.temp_K is None:
                raise PowerConversionError(f"{calc}: pipe outlet temperature unavailable")
            if abs(q_new - q_loss) <= PIPE_HEAT_LOSS_RELATIVE_TOLERANCE * max(abs(q_new), 1.0):
                q_loss = q_new
                t_out = float(trial.temp_K)
                h_out = h_new
                break
            q_loss = q_new
            t_out = float(trial.temp_K)
            h_out = h_new
        else:
            raise PowerConversionError(f"{calc}: pipe heat-loss iteration did not converge")
        heat_loss_W = q_loss
        extras_heat.update(
            {
                "overall_U": u_value,
                "heat_transfer_area_m2": area,
                "ambient_temperature_K": t_amb,
                "formula": "Q_loss = U * A * dT_lm",
            }
        )
    else:
        raise PowerConversionError(
            f"{calc}: heat_loss_model must be 'adiabatic' or 'U_A_LMTD', got {heat_model!r}"
        )
    outlet = state_from_hP(
        inlet.fluid_id, h_out, p_out, mass_flow_kg_s=inlet.mass_flow_kg_s
    )
    outlet.flags.extend(drop["flags"])
    outlet.notes.extend(drop["notes"])
    if drop["flags"]:
        outlet.usable_for_final_margins = False
        outlet.out_of_validity_range = True
    return _component_result(
        component_id=cid,
        component_type="pipe",
        inlet=inlet,
        outlet=outlet,
        heat_W=-heat_loss_W,
        work_W=0.0,
        pressure_drop_Pa=float(drop["pressure_drop_Pa"]),
        extras={
            **drop,
            **extras_heat,
            "heat_loss_W": heat_loss_W,
            "citation": "Darcy-Weisbach with F3-CHURCHILL-1977 and F8-IDELCHIK-1994-FORM-LOSSES",
        },
    )


def evaluate_condenser_or_cooler(
    component: Mapping[str, Any], inlet: CycleState, *, sink: Mapping[str, Any]
) -> dict[str, Any]:
    cid = str(component.get("component_id") or "condenser")
    kind = str(component.get("component_type") or "condenser")
    calc = f"{kind}:{cid}"
    if inlet.enthalpy_J_kg is None or inlet.mass_flow_kg_s is None:
        raise MissingPowerConversionInputError(calc, ["inlet.enthalpy_J_kg", "inlet.mass_flow_kg_s"])
    sink_t = require_positive(sink, "sink_temperature_K", calc)
    sink_p = require_positive(sink, "sink_pressure_Pa", calc)
    pinch = require_cited_number(component, "pinch_K", calc, minimum=0.0, allow_zero=False)
    dP = 0.0
    if "pressure_drop_Pa" not in component or component["pressure_drop_Pa"] is None:
        raise MissingPowerConversionInputError(calc, ["pressure_drop_Pa"])
    dP = require_cited_number(component, "pressure_drop_Pa", calc, minimum=0.0)["value"]
    p_out = float(inlet.pressure_Pa) - dP
    if p_out <= 0.0:
        raise PowerConversionError(f"{calc}: outlet pressure is not positive")
    outlet_mode = component.get("outlet_state")
    if outlet_mode is None:
        raise MissingPowerConversionInputError(calc, ["outlet_state"])
    if outlet_mode == "saturated_liquid":
        if inlet.fluid_id not in {"H2O", "D2O"} and not is_orc_identifier(inlet.fluid_id):
            raise PowerConversionError(
                f"{calc}: saturated_liquid outlet applies to H2O, D2O or an ORC Rankine fluid"
            )
        sat = saturation_enthalpies(inlet.fluid_id, p_out)
        if sat["h_f"] is None or sat["T_sat"] is None:
            raise PowerConversionError(f"{calc}: saturation properties unavailable")
        h_out = float(sat["h_f"])
        t_out = float(sat["T_sat"])
    elif outlet_mode == "subcooled_liquid":
        sub = require_cited_number(component, "subcooling_K", calc, minimum=0.0, allow_zero=False)
        sat = saturation_enthalpies(inlet.fluid_id, p_out)
        if sat["T_sat"] is None:
            raise PowerConversionError(f"{calc}: saturation temperature unavailable")
        t_out = float(sat["T_sat"]) - sub["value"]
        outlet_tp = state_from_TP(
            inlet.fluid_id, t_out, p_out, mass_flow_kg_s=inlet.mass_flow_kg_s
        )
        if outlet_tp.enthalpy_J_kg is None:
            raise PowerConversionError(f"{calc}: subcooled outlet enthalpy unavailable")
        h_out = float(outlet_tp.enthalpy_J_kg)
    elif outlet_mode == "temperature":
        t_out = require_positive(component, "outlet_temperature_K", calc)
        outlet_tp = state_from_TP(
            inlet.fluid_id, t_out, p_out, mass_flow_kg_s=inlet.mass_flow_kg_s
        )
        if outlet_tp.enthalpy_J_kg is None:
            raise PowerConversionError(f"{calc}: cooler outlet enthalpy unavailable")
        h_out = float(outlet_tp.enthalpy_J_kg)
    else:
        raise PowerConversionError(
            f"{calc}: outlet_state must be saturated_liquid, subcooled_liquid or temperature"
        )
    if h_out >= float(inlet.enthalpy_J_kg):
        raise PowerConversionError(f"{calc}: heat rejection requires outlet enthalpy below inlet")
    outlet = state_from_hP(
        inlet.fluid_id, h_out, p_out, mass_flow_kg_s=inlet.mass_flow_kg_s
    )
    if outlet.temp_K is None:
        raise PowerConversionError(f"{calc}: outlet temperature unavailable")
    approach = float(outlet.temp_K) - sink_t
    if approach < pinch["value"]:
        payload = None
        if is_orc_identifier(inlet.fluid_id):
            payload = {
                "flag": "pinch_point_violated",
                "correlation": "POWER-CONVERSION-COMPONENTS",
                "variable": "approach_K",
                "value": approach,
                "valid_range": [pinch["value"], None],
                "component_id": cid,
                "outlet_temperature_K": float(outlet.temp_K),
                "sink_temperature_K": sink_t,
                "pinch_K": pinch["value"],
                "usable_for_final_margins": False,
            }
        raise SecondLawViolationError(
            f"{calc}: outlet temperature {outlet.temp_K} K is closer than pinch "
            f"{pinch['value']} K to sink temperature {sink_t} K",
            payload=payload,
        )
    heat_rejected = float(inlet.mass_flow_kg_s) * (float(inlet.enthalpy_J_kg) - h_out)
    if "heat_rejection_W" in sink and sink["heat_rejection_W"] is not None:
        declared = float(sink["heat_rejection_W"])
        extras_split = {"declared_heat_rejection_W": declared}
    else:
        extras_split = {}
    return _component_result(
        component_id=cid,
        component_type=kind,
        inlet=inlet,
        outlet=outlet,
        heat_W=-heat_rejected,
        work_W=0.0,
        pressure_drop_Pa=dP,
        extras={
            "heat_sink_id": sink.get("heat_sink_id"),
            "sink_temperature_K": sink_t,
            "sink_pressure_Pa": sink_p,
            "pinch_K": pinch,
            "approach_K": approach,
            "outlet_state": outlet_mode,
            "energy_balance": "Q_reject = m * (h_in - h_out)",
            **extras_split,
        },
    )


def _enthalpy_at_T(fluid_id: str, temp_K: float, pressure_Pa: float) -> float:
    state = state_from_TP(fluid_id, temp_K, pressure_Pa)
    if state.enthalpy_J_kg is None:
        raise PowerConversionError(
            f"enthalpy unavailable for {fluid_id} at T={temp_K} K, P={pressure_Pa} Pa"
        )
    return float(state.enthalpy_J_kg)


def evaluate_recuperator(
    component: Mapping[str, Any],
    hot_in: CycleState,
    cold_in: CycleState,
) -> dict[str, Any]:
    cid = str(component.get("component_id") or "recuperator")
    calc = f"recuperator:{cid}"
    if hot_in.fluid_id != cold_in.fluid_id:
        raise PowerConversionError(f"{calc}: recuperator streams must use the same working fluid")
    if hot_in.enthalpy_J_kg is None or cold_in.enthalpy_J_kg is None:
        raise MissingPowerConversionInputError(calc, ["hot_in.enthalpy_J_kg", "cold_in.enthalpy_J_kg"])
    if hot_in.mass_flow_kg_s is None or cold_in.mass_flow_kg_s is None:
        raise MissingPowerConversionInputError(calc, ["hot_in.mass_flow_kg_s", "cold_in.mass_flow_kg_s"])
    if hot_in.temp_K is None or cold_in.temp_K is None:
        raise PowerConversionError(f"{calc}: recuperator inlet temperatures unavailable")
    eps = require_cited_efficiency(component, "effectiveness", calc)
    pinch = require_cited_number(component, "pinch_K", calc, minimum=0.0, allow_zero=False)
    dP_hot = require_cited_number(component, "hot_pressure_drop_Pa", calc, minimum=0.0)["value"]
    dP_cold = require_cited_number(component, "cold_pressure_drop_Pa", calc, minimum=0.0)["value"]
    t_hot_in = float(hot_in.temp_K)
    t_cold_in = float(cold_in.temp_K)
    if t_hot_in <= t_cold_in + pinch["value"]:
        raise SecondLawViolationError(
            f"{calc}: hot inlet is not above cold inlet by the required pinch"
        )
    # Real-fluid Q_max: cold stream cannot leave above T_hot_in - pinch; hot stream
    # cannot leave below T_cold_in + pinch.
    p_hot_out = float(hot_in.pressure_Pa) - dP_hot
    p_cold_out = float(cold_in.pressure_Pa) - dP_cold
    h_cold_max = _enthalpy_at_T(cold_in.fluid_id, t_hot_in - pinch["value"], p_cold_out)
    h_hot_min = _enthalpy_at_T(hot_in.fluid_id, t_cold_in + pinch["value"], p_hot_out)
    q_max_cold = float(cold_in.mass_flow_kg_s) * (h_cold_max - float(cold_in.enthalpy_J_kg))
    q_max_hot = float(hot_in.mass_flow_kg_s) * (float(hot_in.enthalpy_J_kg) - h_hot_min)
    q_max = min(q_max_cold, q_max_hot)
    if q_max <= 0.0:
        raise SecondLawViolationError(f"{calc}: recuperator Q_max is not positive")
    q = eps["value"] * q_max
    h_hot_out = float(hot_in.enthalpy_J_kg) - q / float(hot_in.mass_flow_kg_s)
    h_cold_out = float(cold_in.enthalpy_J_kg) + q / float(cold_in.mass_flow_kg_s)
    hot_out = state_from_hP(
        hot_in.fluid_id, h_hot_out, p_hot_out, mass_flow_kg_s=hot_in.mass_flow_kg_s
    )
    cold_out = state_from_hP(
        cold_in.fluid_id, h_cold_out, p_cold_out, mass_flow_kg_s=cold_in.mass_flow_kg_s
    )
    pinch_profile = []
    min_delta = None
    n = RECUPERATOR_PINCH_SEGMENTS
    for i in range(n + 1):
        frac = i / n
        h_h = float(hot_in.enthalpy_J_kg) - frac * q / float(hot_in.mass_flow_kg_s)
        # Counterflow: cold outlet at hot inlet end.
        h_c = h_cold_out - frac * q / float(cold_in.mass_flow_kg_s)
        st_h = state_from_hP(hot_in.fluid_id, h_h, float(hot_in.pressure_Pa))
        st_c = state_from_hP(cold_in.fluid_id, h_c, float(cold_in.pressure_Pa))
        if st_h.temp_K is None or st_c.temp_K is None:
            raise PowerConversionError(f"{calc}: pinch traverse temperature unavailable")
        delta = float(st_h.temp_K) - float(st_c.temp_K)
        pinch_profile.append(
            {"fraction": frac, "T_hot_K": st_h.temp_K, "T_cold_K": st_c.temp_K, "delta_T_K": delta}
        )
        min_delta = delta if min_delta is None else min(min_delta, delta)
        if delta < 0.0:
            raise SecondLawViolationError(
                f"{calc}: temperature cross at fraction {frac}: T_hot={st_h.temp_K} K, T_cold={st_c.temp_K} K"
            )
    pinch_ok = min_delta is not None and min_delta + 0.0 >= pinch["value"]
    flags = list(hot_in.flags) + list(cold_in.flags) + list(hot_out.flags) + list(cold_out.flags)
    if not pinch_ok:
        flags.append(
            {
                "flag": "pinch_point_violated",
                "correlation": "POWER-CONVERSION-COMPONENTS",
                "variable": "min_delta_T_K",
                "value": min_delta,
                "valid_range": [pinch["value"], None],
            }
        )
    return {
        "component_id": cid,
        "component_type": "recuperator",
        "hot_inlet": hot_in.as_dict(),
        "hot_outlet": hot_out.as_dict(),
        "cold_inlet": cold_in.as_dict(),
        "cold_outlet": cold_out.as_dict(),
        "outlet": cold_out.as_dict(),
        "Q_W": q,
        "W_W": 0.0,
        "effectiveness": eps,
        "pinch_K": pinch,
        "Q_max_W": q_max,
        "min_delta_T_K": min_delta,
        "pinch_satisfied": pinch_ok,
        "pinch_profile": pinch_profile,
        "hot_pressure_drop_Pa": dP_hot,
        "cold_pressure_drop_Pa": dP_cold,
        "pressure_drop_Pa": dP_hot,
        "mass_flow_kg_s": hot_in.mass_flow_kg_s,
        "flags": flags,
        "usable_for_final_margins": pinch_ok and not flags,
        "formula": "Q = effectiveness * Q_max; T_hot(x) >= T_cold(x) + dT_pinch",
        "Q_max_basis": "pinch-limited end temperatures: cold outlet <= T_hot_in - pinch; hot outlet >= T_cold_in + pinch",
        "citation": "POWER-CONVERSION-COMPONENTS; Nuclear engineer item 20",
        "numerical_settings": {
            "pinch_segments": RECUPERATOR_PINCH_SEGMENTS,
            "kind": "numerical_settings_not_physics_values",
        },
        "_hot_outlet_state": hot_out,
        "_cold_outlet_state": cold_out,
    }


def evaluate_intermediate_heat_exchanger(
    component: Mapping[str, Any],
    primary_in: CycleState,
    secondary_in: CycleState,
    heat_W: float,
) -> dict[str, Any]:
    """Primary-to-secondary heat transfer with required effectiveness and pinch."""
    cid = str(component.get("component_id") or "ihx")
    calc = f"ihx:{cid}"
    eps = require_cited_efficiency(component, "effectiveness", calc)
    pinch = require_cited_number(component, "pinch_K", calc, minimum=0.0, allow_zero=False)
    dP_p = require_cited_number(component, "primary_pressure_drop_Pa", calc, minimum=0.0)["value"]
    dP_s = require_cited_number(component, "secondary_pressure_drop_Pa", calc, minimum=0.0)["value"]
    if primary_in.enthalpy_J_kg is None or secondary_in.enthalpy_J_kg is None:
        raise MissingPowerConversionInputError(calc, ["inlet enthalpies"])
    if primary_in.mass_flow_kg_s is None or secondary_in.mass_flow_kg_s is None:
        raise MissingPowerConversionInputError(calc, ["mass flows"])
    if primary_in.temp_K is None or secondary_in.temp_K is None:
        raise PowerConversionError(f"{calc}: IHX inlet temperatures unavailable")
    q_available = heat_W
    # Effectiveness limits the transferable heat using real-fluid Q_max on both streams.
    p_p_out = float(primary_in.pressure_Pa) - dP_p
    p_s_out = float(secondary_in.pressure_Pa) - dP_s
    t_primary_min = float(secondary_in.temp_K) + pinch["value"]
    t_secondary_max = float(primary_in.temp_K) - pinch["value"]
    try:
        h_p_min = _enthalpy_at_T(primary_in.fluid_id, t_primary_min, p_p_out)
        h_s_max = _enthalpy_at_T(secondary_in.fluid_id, t_secondary_max, p_s_out)
    except PowerConversionError as exc:
        raise HeatCapacityLimitError(
            f"{calc}: pinch-limited heat-capacity state is not evaluable "
            f"(primary T_min={t_primary_min} K, secondary T_max={t_secondary_max} K): {exc}"
        ) from exc
    q_max_primary = float(primary_in.mass_flow_kg_s) * (
        float(primary_in.enthalpy_J_kg) - h_p_min
    )
    q_max_secondary = float(secondary_in.mass_flow_kg_s) * (
        h_s_max - float(secondary_in.enthalpy_J_kg)
    )
    q_max = min(q_max_primary, q_max_secondary)
    q_capacity = eps["value"] * q_max if q_max > 0.0 else 0.0
    undelivered = max(q_available - q_capacity, 0.0)
    if q_capacity <= 0.0:
        raise HeatCapacityLimitError(
            f"{calc}: transferable heat capacity is not positive "
            f"(Q_max_primary={q_max_primary} W, Q_max_secondary={q_max_secondary} W, "
            f"primary_mass_flow={primary_in.mass_flow_kg_s} kg/s)"
        )
    if q_available > q_capacity:
        raise HeatCapacityLimitError(
            f"{calc}: requested heat {q_available} W exceeds transferable capacity "
            f"{q_capacity} W (Q_max_primary={q_max_primary} W from "
            f"m_primary * (h_primary_in - h_primary_pinch), "
            f"Q_max_secondary={q_max_secondary} W, effectiveness={eps['value']}); "
            f"undelivered_reactor_heat_W={undelivered}"
        )
    q = q_available
    h_p_out = float(primary_in.enthalpy_J_kg) - q / float(primary_in.mass_flow_kg_s)
    h_s_out = float(secondary_in.enthalpy_J_kg) + q / float(secondary_in.mass_flow_kg_s)
    try:
        primary_out = state_from_hP(
            primary_in.fluid_id, h_p_out, p_p_out, mass_flow_kg_s=primary_in.mass_flow_kg_s
        )
        secondary_out = state_from_hP(
            secondary_in.fluid_id, h_s_out, p_s_out, mass_flow_kg_s=secondary_in.mass_flow_kg_s
        )
    except PowerConversionError as exc:
        raise HeatCapacityLimitError(
            f"{calc}: outlet state flash failed after applying Q={q} W; "
            f"primary heat-capacity limit Q_max_primary={q_max_primary} W: {exc}"
        ) from exc
    if primary_out.temp_K is None or secondary_out.temp_K is None:
        raise PowerConversionError(f"{calc}: IHX outlet temperatures unavailable")
    # Counterflow pinch: primary in vs secondary out, primary out vs secondary in.
    # Internal two-phase boiling pinch is deferred; this check is endpoint-only.
    d1 = float(primary_in.temp_K) - float(secondary_out.temp_K)
    d2 = float(primary_out.temp_K) - float(secondary_in.temp_K)
    min_delta = min(d1, d2)
    if min_delta < 0.0:
        raise SecondLawViolationError(f"{calc}: IHX temperature cross")
    pinch_ok = min_delta >= pinch["value"]
    flags = (
        list(primary_in.flags)
        + list(secondary_in.flags)
        + list(primary_out.flags)
        + list(secondary_out.flags)
    )
    if not pinch_ok:
        flags.append(
            {
                "flag": "pinch_point_violated",
                "correlation": "POWER-CONVERSION-COMPONENTS",
                "variable": "min_delta_T_K",
                "value": min_delta,
                "valid_range": [pinch["value"], None],
            }
        )
    boiling = secondary_out.phase in {"two_phase", "saturated_vapour", "saturated_liquid"} or (
        secondary_out.quality is not None
    )
    pinch_check = {
        "kind": "endpoint_only",
        "internal_two_phase_boiling_pinch": "deferred",
        "endpoints": [
            "primary_inlet_vs_secondary_outlet",
            "primary_outlet_vs_secondary_inlet",
        ],
    }
    if boiling:
        pinch_check["boiling_steam_generator_pinch"] = "endpoint_only"
    return {
        "component_id": cid,
        "component_type": "intermediate_heat_exchanger",
        "primary_inlet": primary_in.as_dict(),
        "primary_outlet": primary_out.as_dict(),
        "secondary_inlet": secondary_in.as_dict(),
        "secondary_outlet": secondary_out.as_dict(),
        "Q_W": q,
        "Q_max_W": q_max,
        "Q_max_primary_W": q_max_primary,
        "Q_max_secondary_W": q_max_secondary,
        "requested_heat_W": q_available,
        "undelivered_reactor_heat_W": 0.0,
        "W_W": 0.0,
        "effectiveness": eps,
        "pinch_K": pinch,
        "min_delta_T_K": min_delta,
        "pinch_satisfied": pinch_ok,
        "pinch_check": pinch_check,
        "pressure_drop_Pa": dP_s,
        "mass_flow_kg_s": secondary_in.mass_flow_kg_s,
        "flags": flags,
        "usable_for_final_margins": pinch_ok and not flags,
        "_primary_outlet_state": primary_out,
        "_secondary_outlet_state": secondary_out,
    }


def evaluate_generator(component: Mapping[str, Any], shaft_work_W: float) -> dict[str, Any]:
    calc = "generator"
    eta = require_cited_efficiency(component, "efficiency", calc)
    if shaft_work_W < 0.0:
        raise PowerConversionError("generator shaft work must be non-negative")
    electric = eta["value"] * shaft_work_W
    loss = shaft_work_W - electric
    return {
        "component_id": str(component.get("component_id") or "generator"),
        "component_type": "generator",
        "efficiency": eta,
        "shaft_work_W": shaft_work_W,
        "gross_electric_W": electric,
        "generator_loss_W": loss,
        "Q_W": 0.0,
        "W_W": electric,
        "usable_for_final_margins": not eta["unverified"],
        "citation": eta["citation"],
    }


def evaluate_splitter(
    component: Mapping[str, Any], inlet: CycleState, sinks: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    calc = f"splitter:{component.get('component_id') or 'splitter'}"
    if inlet.mass_flow_kg_s is None:
        raise MissingPowerConversionInputError(calc, ["inlet.mass_flow_kg_s"])
    fractions: list[tuple[str, float, dict[str, Any]]] = []
    missing: list[str] = []
    for sink in sinks:
        sid = str(sink.get("heat_sink_id"))
        if "split_fraction" in sink and sink["split_fraction"] is not None:
            rec = require_cited_number(
                sink, "split_fraction", calc, minimum=0.0, maximum=1.0, allow_zero=False
            )
            fractions.append((sid, rec["value"], rec))
        elif "mass_flow_kg_s" in sink and sink["mass_flow_kg_s"] is not None:
            m = float(sink["mass_flow_kg_s"])
            fractions.append((sid, m / float(inlet.mass_flow_kg_s), {"value": m}))
        else:
            missing.append(f"heat_sinks[{sid}].split_fraction or mass_flow_kg_s")
    if missing:
        raise MissingPowerConversionInputError(calc, missing)
    total = sum(item[1] for item in fractions)
    if abs(total - 1.0) > 1.0e-9:
        raise PowerConversionError(
            f"{calc}: heat-sink split fractions must sum to 1, got {total}"
        )
    branches = []
    for sid, frac, rec in fractions:
        branch = _copy_state(inlet, mass_flow_kg_s=float(inlet.mass_flow_kg_s) * frac)
        branches.append({"heat_sink_id": sid, "split_fraction": frac, "state": branch, "record": rec})
    mass_out = sum(float(b["state"].mass_flow_kg_s) for b in branches)
    return {
        "component_id": str(component.get("component_id") or "splitter"),
        "component_type": "splitter",
        "inlet": inlet.as_dict(),
        "branches": [
            {
                "heat_sink_id": b["heat_sink_id"],
                "split_fraction": b["split_fraction"],
                "state": b["state"].as_dict(),
            }
            for b in branches
        ],
        "mass_balance_residual_kg_s": float(inlet.mass_flow_kg_s) - mass_out,
        "Q_W": 0.0,
        "W_W": 0.0,
        "_branch_states": branches,
    }


def evaluate_mixer(component: Mapping[str, Any], inlets: Sequence[CycleState]) -> dict[str, Any]:
    calc = f"mixer:{component.get('component_id') or 'mixer'}"
    if not inlets:
        raise MissingPowerConversionInputError(calc, ["mixer inlets"])
    mass = 0.0
    energy = 0.0
    pressure = None
    fluid = inlets[0].fluid_id
    flags: list[Any] = []
    for state in inlets:
        if state.mass_flow_kg_s is None or state.enthalpy_J_kg is None:
            raise MissingPowerConversionInputError(calc, ["inlet mass flow and enthalpy"])
        if state.fluid_id != fluid:
            raise PowerConversionError(f"{calc}: mixer fluids must match")
        mass += float(state.mass_flow_kg_s)
        energy += float(state.mass_flow_kg_s) * float(state.enthalpy_J_kg)
        flags.extend(state.flags)
        if pressure is None:
            pressure = float(state.pressure_Pa)
        elif abs(float(state.pressure_Pa) - pressure) > 1.0:
            raise PowerConversionError(
                f"{calc}: mixer inlet pressures must match within 1 Pa, got {pressure} and {state.pressure_Pa}"
            )
    h_out = energy / mass
    outlet = state_from_hP(fluid, h_out, float(pressure), mass_flow_kg_s=mass)
    outlet.flags.extend(flags)
    return {
        "component_id": str(component.get("component_id") or "mixer"),
        "component_type": "mixer",
        "outlet": outlet.as_dict(),
        "mass_flow_kg_s": mass,
        "Q_W": 0.0,
        "W_W": 0.0,
        "flags": flags,
        "_outlet_state": outlet,
        "energy_balance": "m_out h_out = sum m_i h_i",
    }
