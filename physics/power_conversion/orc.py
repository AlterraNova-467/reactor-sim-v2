"""CoolProp real-fluid Organic Rankine Cycle properties (M5-T14).

ORC working fluids are power-cycle fluids on the Rankine path only. They are
not M4-T04 reactor coolants. States use CoolProp 8.1.0 Helmholtz EOS backends
named exactly ``R245fa``, ``Toluene``, ``Isopentane`` and ``n-Pentane``.
Ideal-gas and constant-cp shortcuts are not used.

Validity limits Tmin, Tmax, pmax, Tcrit and pcrit are read from CoolProp at
runtime. A cycle state outside the Tmin/Tmax/pmax fence is refused with a
structured error. Subcritical Rankine evaluation refuses boiler or evaporator
pressure at or above the CoolProp critical pressure. A cited thermal
decomposition limit is not available; the CoolProp Tmax fence is the only
high-temperature bound.
"""

from __future__ import annotations

import math
from functools import cache
from typing import Any

from physics.materials.thermophysical_registry import OUT_OF_VALIDITY_RANGE
from physics.power_conversion.errors import (
    CoolPropUnavailableError,
    CycleFluidOutOfRangeError,
    OrcConstraintError,
    PowerConversionError,
)

ORC_FLUID_IDS: tuple[str, ...] = ("R245fa", "Toluene", "Isopentane", "n-Pentane")
ORC_FLUID_ID_SET = frozenset(ORC_FLUID_IDS)
ORC_CORRELATION_PREFIX = "COOLPROP-ORC-HEOS"
SATURATION_BOUNDARY_RELATIVE_TOLERANCE = 1.0e-8
TWO_PHASE_QUALITY_EPS = 1.0e-12


def is_orc_identifier(fluid_id: Any) -> bool:
    if not isinstance(fluid_id, str):
        return False
    try:
        resolve_orc_fluid_id(fluid_id)
    except PowerConversionError:
        return False
    return True


def _require_coolprop() -> Any:
    try:
        from CoolProp import CoolProp as coolprop_mod
    except ImportError as exc:
        from physics.power_conversion.errors import CoolPropUnavailableError

        raise CoolPropUnavailableError(
            "CoolProp 8.1.0 is required for M4-T17 real-fluid cycle properties "
            "and is not importable. Fake steam tables and ideal-gas fallbacks "
            "are not used."
        ) from exc
    return coolprop_mod


@cache
def _orc_alias_map() -> dict[str, str]:
    """Map CoolProp names and CoolProp-reported aliases to canonical fluid IDs."""
    mapping: dict[str, str] = {fluid_id.lower(): fluid_id for fluid_id in ORC_FLUID_IDS}
    try:
        coolprop_mod = _require_coolprop()
    except CoolPropUnavailableError:
        return mapping
    for fluid_id in ORC_FLUID_IDS:
        try:
            raw_aliases = str(coolprop_mod.get_fluid_param_string(fluid_id, "aliases"))
        except (ValueError, RuntimeError):
            continue
        for alias in raw_aliases.split(","):
            key = alias.strip().lower()
            if key:
                mapping[key] = fluid_id
    return mapping


def resolve_orc_fluid_id(fluid_id: str) -> str:
    if not isinstance(fluid_id, str) or not fluid_id.strip():
        raise PowerConversionError(f"not an ORC working-fluid identifier: {fluid_id!r}")
    key = fluid_id.strip().lower()
    mapping = _orc_alias_map()
    if key not in mapping:
        raise PowerConversionError(f"not an ORC working-fluid identifier: {fluid_id!r}")
    return mapping[key]


def orc_eos_citation(fluid_id: str) -> str:
    """Return the CoolProp BibTeX-EOS key exactly as CoolProp reports it."""
    cid = resolve_orc_fluid_id(fluid_id)
    coolprop_mod = _require_coolprop()
    key = str(coolprop_mod.get_fluid_param_string(cid, "BibTeX-EOS"))
    if not key.strip():
        raise PowerConversionError(
            f"CoolProp {cid} BibTeX-EOS is empty; EOS citation cannot be confirmed"
        )
    return key


@cache
def orc_coolprop_limits(fluid_id: str) -> dict[str, float]:
    """CoolProp Tmin, Tmax, pmax and critical-point values for one ORC fluid."""
    from CoolProp.CoolProp import AbstractState

    cid = resolve_orc_fluid_id(fluid_id)
    _require_coolprop()
    state = AbstractState("HEOS", cid)
    return {
        "Tmin_K": float(state.Tmin()),
        "Tmax_K": float(state.Tmax()),
        "pmax_Pa": float(state.pmax()),
        "T_critical_K": float(state.T_critical()),
        "p_critical_Pa": float(state.p_critical()),
        "T_triple_K": float(state.Ttriple()),
    }


def _flag(
    fluid_id: str,
    *,
    variable: str,
    value: float,
    valid_range: tuple[float, float] | str,
    reason: str,
    flag: str = OUT_OF_VALIDITY_RANGE,
) -> dict[str, Any]:
    cid = resolve_orc_fluid_id(fluid_id)
    limits = orc_coolprop_limits(cid)
    return {
        "flag": flag,
        "correlation": f"{ORC_CORRELATION_PREFIX}-{cid}",
        "variable": variable,
        "value": float(value),
        "valid_range": list(valid_range) if isinstance(valid_range, tuple) else valid_range,
        "fluid_id": cid,
        "coolprop_fluid_name": cid,
        "coolprop_limits": {
            "Tmin_K": limits["Tmin_K"],
            "Tmax_K": limits["Tmax_K"],
            "pmax_Pa": limits["pmax_Pa"],
            "T_critical_K": limits["T_critical_K"],
            "p_critical_Pa": limits["p_critical_Pa"],
        },
        "reason": reason,
        "usable_for_final_margins": False,
        "citation": orc_eos_citation(cid),
        "thermal_decomposition_limit": "not_provided",
    }


def _refuse_range(flag: dict[str, Any], message: str) -> None:
    raise CycleFluidOutOfRangeError(message, payload=flag)


def _refuse_orc(flag: dict[str, Any], message: str) -> None:
    raise OrcConstraintError(message, payload=flag)


def require_orc_tp_in_range(fluid_id: str, temp_K: float, pressure_Pa: float) -> dict[str, float]:
    """Fail closed when (T, P) leaves the CoolProp Tmin/Tmax/pmax fence."""
    cid = resolve_orc_fluid_id(fluid_id)
    if not (math.isfinite(temp_K) and math.isfinite(pressure_Pa)):
        raise PowerConversionError(f"{cid} temp_K and pressure_Pa must be finite")
    if temp_K <= 0.0:
        raise PowerConversionError(f"{cid} temp_K must be positive, got {temp_K}")
    if pressure_Pa <= 0.0:
        raise PowerConversionError(f"{cid} pressure_Pa must be positive, got {pressure_Pa}")
    limits = orc_coolprop_limits(cid)
    if temp_K < limits["Tmin_K"] or temp_K > limits["Tmax_K"]:
        flag = _flag(
            cid,
            variable="temperature_K",
            value=temp_K,
            valid_range=(limits["Tmin_K"], limits["Tmax_K"]),
            reason=f"{cid} temperature is outside the CoolProp Tmin/Tmax fence",
        )
        _refuse_range(
            flag,
            f"{cid} state is outside the CoolProp validity range: "
            f"temperature_K={temp_K}, valid_range=({limits['Tmin_K']}, {limits['Tmax_K']})",
        )
    if pressure_Pa > limits["pmax_Pa"]:
        flag = _flag(
            cid,
            variable="pressure_Pa",
            value=pressure_Pa,
            valid_range=f"P <= {limits['pmax_Pa']} Pa (CoolProp pmax)",
            reason=f"{cid} pressure is above the CoolProp pmax fence",
        )
        _refuse_range(
            flag,
            f"{cid} state is outside the CoolProp validity range: "
            f"pressure_Pa={pressure_Pa}, pmax_Pa={limits['pmax_Pa']}",
        )
    return limits


def require_orc_subcritical_pressure(
    fluid_id: str,
    pressure_Pa: float,
    *,
    location: str,
) -> dict[str, float]:
    """Refuse boiler or evaporator pressure at or above CoolProp pcrit."""
    cid = resolve_orc_fluid_id(fluid_id)
    limits = orc_coolprop_limits(cid)
    if not math.isfinite(pressure_Pa) or pressure_Pa <= 0.0:
        raise PowerConversionError(f"{cid} {location} pressure_Pa must be positive and finite")
    if pressure_Pa >= limits["p_critical_Pa"]:
        flag = _flag(
            cid,
            variable="pressure_Pa",
            value=pressure_Pa,
            valid_range=f"P < {limits['p_critical_Pa']} Pa (CoolProp pcrit)",
            reason=(
                f"{location} pressure is at or above the CoolProp critical pressure; "
                "supercritical ORC is not modeled in M5-T14"
            ),
            flag="supercritical_orc_not_modeled",
        )
        flag["location"] = location
        flag["p_critical_Pa"] = limits["p_critical_Pa"]
        _refuse_orc(
            flag,
            f"{cid} {location} pressure {pressure_Pa} Pa is at or above CoolProp "
            f"critical pressure {limits['p_critical_Pa']} Pa; supercritical ORC is not modeled",
        )
    return limits


def _orc_props(fluid_id: str, out: str, n1: str, v1: float, n2: str, v2: float) -> float:
    cid = resolve_orc_fluid_id(fluid_id)
    coolprop_mod = _require_coolprop()
    try:
        value = float(coolprop_mod.PropsSI(out, n1, v1, n2, v2, cid))
    except (ValueError, RuntimeError) as exc:
        message = str(exc).splitlines()[0][:240]
        lowered = message.lower()
        if "tmin" in lowered or "tmax" in lowered or "pmax" in lowered or "range" in lowered:
            flag = _flag(
                cid,
                variable=f"{n1},{n2}",
                value=float(v1),
                valid_range="CoolProp Tmin/Tmax/pmax fence",
                reason=message,
            )
            _refuse_range(
                flag,
                f"{cid} state is outside the CoolProp validity range: {message}",
            )
        raise PowerConversionError(
            f"CoolProp {cid} could not evaluate {out}({n1}={v1}, {n2}={v2}): {message}"
        ) from exc
    if not math.isfinite(value):
        raise PowerConversionError(
            f"CoolProp {cid} returned a non-finite {out} at {n1}={v1}, {n2}={v2}"
        )
    return value


def _orc_phase_tp(fluid_id: str, temp_K: float, pressure_Pa: float) -> str | None:
    from CoolProp.CoolProp import PhaseSI

    cid = resolve_orc_fluid_id(fluid_id)
    _require_coolprop()
    try:
        phase = str(PhaseSI("T", float(temp_K), "P", float(pressure_Pa), cid))
    except (ValueError, RuntimeError):
        return None
    if phase.startswith("unknown"):
        return None
    if phase == "twophase":
        return "two_phase"
    return phase


def _enthalpy_near(value: float, target: float) -> bool:
    return abs(value - target) <= SATURATION_BOUNDARY_RELATIVE_TOLERANCE * max(abs(target), 1.0)


def orc_quality_from_h(fluid_id: str, enthalpy_J_kg: float, pressure_Pa: float) -> float | None:
    """Two-phase quality from CoolProp saturation enthalpies. Superheat returns None."""
    cid = resolve_orc_fluid_id(fluid_id)
    limits = orc_coolprop_limits(cid)
    if pressure_Pa >= limits["p_critical_Pa"]:
        return None
    sat = orc_saturation_enthalpies(cid, pressure_Pa)
    hf = sat["h_f"]
    hg = sat["h_g"]
    if hf is None or hg is None or float(hg) <= float(hf):
        return None
    if _enthalpy_near(enthalpy_J_kg, float(hf)):
        return 0.0
    if _enthalpy_near(enthalpy_J_kg, float(hg)):
        return 1.0
    if enthalpy_J_kg < float(hf) or enthalpy_J_kg > float(hg):
        return None
    return (float(enthalpy_J_kg) - float(hf)) / (float(hg) - float(hf))


def orc_state_from_TP(
    fluid_id: str,
    temp_K: float,
    pressure_Pa: float,
    *,
    mass_flow_kg_s: float | None = None,
) -> dict[str, Any]:
    cid = resolve_orc_fluid_id(fluid_id)
    require_orc_tp_in_range(cid, float(temp_K), float(pressure_Pa))
    phase = _orc_phase_tp(cid, float(temp_K), float(pressure_Pa))
    notes = [
        f"CoolProp {cid} Helmholtz EOS",
        f"BibTeX-EOS {orc_eos_citation(cid)}",
        "thermal_decomposition_limit not_provided; CoolProp Tmax is the high-temperature fence",
    ]
    quality = None
    viscosity = None
    if phase == "two_phase":
        notes.append("two-phase (T, P) state: quality is not defined")
        enthalpy = None
        entropy = None
        density = None
        usable = False
        out_of_range = False
        flags: list[dict[str, Any]] = []
    else:
        enthalpy = _orc_props(cid, "H", "T", float(temp_K), "P", float(pressure_Pa))
        entropy = _orc_props(cid, "S", "T", float(temp_K), "P", float(pressure_Pa))
        density = _orc_props(cid, "D", "T", float(temp_K), "P", float(pressure_Pa))
        try:
            viscosity = _orc_props(cid, "V", "T", float(temp_K), "P", float(pressure_Pa))
        except PowerConversionError as exc:
            notes.append(str(exc))
        usable = True
        out_of_range = False
        flags = []
    return {
        "fluid_id": cid,
        "pressure_Pa": float(pressure_Pa),
        "temp_K": float(temp_K),
        "enthalpy_J_kg": enthalpy,
        "entropy_J_kgK": entropy,
        "density_kg_m3": density,
        "viscosity_Pa_s": viscosity,
        "quality": quality,
        "phase": phase,
        "mass_flow_kg_s": mass_flow_kg_s,
        "backend": cid,
        "flags": flags,
        "notes": notes,
        "usable_for_final_margins": usable,
        "out_of_validity_range": out_of_range,
    }


def orc_state_from_hP(
    fluid_id: str,
    enthalpy_J_kg: float,
    pressure_Pa: float,
    *,
    mass_flow_kg_s: float | None = None,
) -> dict[str, Any]:
    cid = resolve_orc_fluid_id(fluid_id)
    if not math.isfinite(enthalpy_J_kg):
        raise PowerConversionError(f"{cid} enthalpy_J_kg must be finite")
    if not math.isfinite(pressure_Pa) or pressure_Pa <= 0.0:
        raise PowerConversionError(f"{cid} pressure_Pa must be positive and finite, got {pressure_Pa}")
    limits = orc_coolprop_limits(cid)
    if pressure_Pa > limits["pmax_Pa"]:
        require_orc_tp_in_range(cid, limits["Tmin_K"], pressure_Pa)
    temp_K = _orc_props(cid, "T", "H", float(enthalpy_J_kg), "P", float(pressure_Pa))
    require_orc_tp_in_range(cid, temp_K, float(pressure_Pa))
    quality = orc_quality_from_h(cid, float(enthalpy_J_kg), float(pressure_Pa))
    entropy = _orc_props(cid, "S", "H", float(enthalpy_J_kg), "P", float(pressure_Pa))
    density = _orc_props(cid, "D", "H", float(enthalpy_J_kg), "P", float(pressure_Pa))
    notes = [
        f"CoolProp {cid} Helmholtz EOS",
        f"BibTeX-EOS {orc_eos_citation(cid)}",
        "thermal_decomposition_limit not_provided; CoolProp Tmax is the high-temperature fence",
    ]
    viscosity = None
    phase: str | None
    if quality is None:
        phase = _orc_phase_tp(cid, temp_K, float(pressure_Pa))
        try:
            viscosity = _orc_props(cid, "V", "H", float(enthalpy_J_kg), "P", float(pressure_Pa))
        except PowerConversionError as exc:
            notes.append(str(exc))
        if phase == "gas":
            notes.append(
                "superheated vapour: turbine-exit quality is undefined; moisture is not inferred"
            )
    elif quality == 0.0:
        phase = "saturated_liquid"
        viscosity = _orc_props(cid, "V", "P", float(pressure_Pa), "Q", 0.0)
        notes.append("saturated-liquid (h, P) boundary state from CoolProp saturation properties")
    elif quality == 1.0:
        phase = "saturated_vapour"
        viscosity = _orc_props(cid, "V", "P", float(pressure_Pa), "Q", 1.0)
        notes.append("saturated-vapour (h, P) boundary state from CoolProp saturation properties")
    else:
        phase = "two_phase"
        notes.append(
            "two-phase (h, P) quality is defined from CoolProp saturation enthalpies; "
            "a single mixture viscosity is not stored"
        )
    if quality is not None and TWO_PHASE_QUALITY_EPS < quality < 1.0 - TWO_PHASE_QUALITY_EPS:
        phase = "two_phase"
    return {
        "fluid_id": cid,
        "pressure_Pa": float(pressure_Pa),
        "temp_K": temp_K,
        "enthalpy_J_kg": float(enthalpy_J_kg),
        "entropy_J_kgK": entropy,
        "density_kg_m3": density,
        "viscosity_Pa_s": viscosity,
        "quality": quality,
        "phase": phase,
        "mass_flow_kg_s": mass_flow_kg_s,
        "backend": cid,
        "flags": [],
        "notes": notes,
        "usable_for_final_margins": True,
        "out_of_validity_range": False,
    }


def orc_isentropic_enthalpy_J_kg(
    fluid_id: str, entropy_J_kgK: float, pressure_Pa: float
) -> tuple[float, str]:
    cid = resolve_orc_fluid_id(fluid_id)
    limits = orc_coolprop_limits(cid)
    if pressure_Pa > limits["pmax_Pa"]:
        require_orc_tp_in_range(cid, limits["Tmin_K"], pressure_Pa)
    enthalpy = _orc_props(cid, "H", "S", float(entropy_J_kgK), "P", float(pressure_Pa))
    orc_state_from_hP(cid, enthalpy, float(pressure_Pa))
    return enthalpy, cid


def orc_saturation_enthalpies(fluid_id: str, pressure_Pa: float) -> dict[str, Any]:
    """Saturated-liquid and saturated-vapour enthalpies from CoolProp."""
    cid = resolve_orc_fluid_id(fluid_id)
    limits = orc_coolprop_limits(cid)
    if pressure_Pa <= 0.0 or pressure_Pa >= limits["p_critical_Pa"]:
        raise PowerConversionError(
            f"{cid} saturation properties require 0 < P < CoolProp critical pressure"
        )
    t_sat = _orc_props(cid, "T", "P", float(pressure_Pa), "Q", 0.0)
    require_orc_tp_in_range(cid, t_sat, float(pressure_Pa))
    h_f = _orc_props(cid, "H", "P", float(pressure_Pa), "Q", 0.0)
    h_g = _orc_props(cid, "H", "P", float(pressure_Pa), "Q", 1.0)
    return {
        "T_sat": t_sat,
        "T_bubble_K": t_sat,
        "T_dew_K": _orc_props(cid, "T", "P", float(pressure_Pa), "Q", 1.0),
        "h_f": h_f,
        "h_g": h_g,
        "h_fg": h_g - h_f,
        "rho_f": _orc_props(cid, "D", "P", float(pressure_Pa), "Q", 0.0),
        "rho_g": _orc_props(cid, "D", "P", float(pressure_Pa), "Q", 1.0),
        "mu_f": _orc_props(cid, "V", "P", float(pressure_Pa), "Q", 0.0),
        "mu_g": _orc_props(cid, "V", "P", float(pressure_Pa), "Q", 1.0),
        "sigma": None,
        "flags": [],
        "usable_for_final_margins": True,
        "backend": cid,
    }


def refuse_orc_recuperator(fluid_id: str) -> None:
    cid = resolve_orc_fluid_id(fluid_id)
    flag = {
        "flag": "orc_recuperator_not_modeled",
        "fluid_id": cid,
        "reason": (
            "M5-T14 leaves the optional ORC recuperator out because the Rankine "
            "component order pump -> boiler -> turbine -> condenser does not fit "
            "the existing recuperated Brayton solver path"
        ),
        "usable_for_final_margins": False,
    }
    _refuse_orc(
        flag,
        f"{cid} Rankine recuperator is not modeled in M5-T14",
    )


def check_orc_rankine_pressures(
    fluid_id: str,
    *,
    cycle_inlet_pressure_Pa: float,
    components: list[dict[str, Any]],
) -> None:
    """Refuse ORC Rankine boiler/evaporator pressures at or above pcrit."""
    cid = resolve_orc_fluid_id(fluid_id)
    require_orc_subcritical_pressure(
        cid, float(cycle_inlet_pressure_Pa), location="cycle_inlet"
    )
    if any(c.get("component_type") == "recuperator" for c in components):
        refuse_orc_recuperator(cid)
    for component in components:
        ctype = str(component.get("component_type"))
        cid_comp = str(component.get("component_id") or ctype)
        if ctype in {"pump", "compressor"} and component.get("outlet_pressure_Pa") is not None:
            require_orc_subcritical_pressure(
                cid,
                float(component["outlet_pressure_Pa"]),
                location=f"{ctype}:{cid_comp}.outlet_pressure_Pa",
            )
        if ctype == "turbine" and component.get("outlet_pressure_Pa") is not None:
            require_orc_subcritical_pressure(
                cid,
                float(component["outlet_pressure_Pa"]),
                location=f"turbine:{cid_comp}.outlet_pressure_Pa",
            )
