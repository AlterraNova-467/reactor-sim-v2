"""CoolProp real-fluid Air properties for the gas Brayton path (M5-T13).

Air is a power-cycle working fluid, not an M4-T04 reactor coolant. States are
evaluated with CoolProp 8.1.0 fluid name ``Air`` (pseudo-pure Helmholtz EOS).
Ideal-gas and constant-cp shortcuts are not used.

Validity limits Tmin, Tmax and pmax are read from CoolProp at runtime. A cycle
state outside that range, or at or below the CoolProp condensation / two-phase
boundary, is refused with a structured error.
"""

from __future__ import annotations

import math
from functools import cache
from typing import Any

from physics.materials.thermophysical_registry import OUT_OF_VALIDITY_RANGE
from physics.power_conversion.errors import CycleFluidOutOfRangeError, PowerConversionError

AIR_FLUID_ID = "Air"
AIR_BACKEND = "Air"
AIR_ALIASES = frozenset({"air", "r729"})
AIR_CORRELATION_ID = "COOLPROP-AIR-PSEUDO-PURE-HEOS"
CONDENSED_PHASES = frozenset(
    {"liquid", "twophase", "two_phase", "supercritical_liquid"}
)
GAS_PHASES = frozenset({"gas", "supercritical", "supercritical_gas", "supercritical_fluid"})


def is_air_identifier(fluid_id: Any) -> bool:
    if not isinstance(fluid_id, str):
        return False
    key = fluid_id.strip().lower()
    return key == AIR_FLUID_ID.lower() or key in AIR_ALIASES


def resolve_air_fluid_id(fluid_id: str) -> str:
    if not is_air_identifier(fluid_id):
        raise PowerConversionError(f"not an air working-fluid identifier: {fluid_id!r}")
    return AIR_FLUID_ID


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


def air_eos_citation() -> str:
    """Return the CoolProp BibTeX-EOS key exactly as CoolProp reports it."""
    coolprop_mod = _require_coolprop()
    key = str(coolprop_mod.get_fluid_param_string(AIR_BACKEND, "BibTeX-EOS"))
    if not key.strip():
        raise PowerConversionError(
            "CoolProp Air BibTeX-EOS is empty; air EOS citation cannot be confirmed"
        )
    return key


@cache
def air_coolprop_limits() -> dict[str, float]:
    """CoolProp Air Tmin, Tmax and pmax, plus critical and triple-point values."""
    from CoolProp.CoolProp import AbstractState

    _require_coolprop()
    state = AbstractState("HEOS", AIR_BACKEND)
    return {
        "Tmin_K": float(state.Tmin()),
        "Tmax_K": float(state.Tmax()),
        "pmax_Pa": float(state.pmax()),
        "T_critical_K": float(state.T_critical()),
        "p_critical_Pa": float(state.p_critical()),
        "T_triple_K": float(state.Ttriple()),
    }


def _flag(
    *,
    variable: str,
    value: float,
    valid_range: tuple[float, float] | str,
    reason: str,
) -> dict[str, Any]:
    limits = air_coolprop_limits()
    return {
        "flag": OUT_OF_VALIDITY_RANGE,
        "correlation": AIR_CORRELATION_ID,
        "variable": variable,
        "value": float(value),
        "valid_range": list(valid_range) if isinstance(valid_range, tuple) else valid_range,
        "fluid_id": AIR_FLUID_ID,
        "coolprop_fluid_name": AIR_BACKEND,
        "coolprop_limits": {
            "Tmin_K": limits["Tmin_K"],
            "Tmax_K": limits["Tmax_K"],
            "pmax_Pa": limits["pmax_Pa"],
        },
        "reason": reason,
        "usable_for_final_margins": False,
        "citation": air_eos_citation(),
    }


def _refuse(flag: dict[str, Any], message: str) -> None:
    raise CycleFluidOutOfRangeError(message, payload=flag)


def require_air_tp_in_range(temp_K: float, pressure_Pa: float) -> dict[str, float]:
    """Fail closed when (T, P) leaves the CoolProp Air Tmin/Tmax/pmax fence."""
    if not (math.isfinite(temp_K) and math.isfinite(pressure_Pa)):
        raise PowerConversionError("Air temp_K and pressure_Pa must be finite")
    if temp_K <= 0.0:
        raise PowerConversionError(f"Air temp_K must be positive, got {temp_K}")
    if pressure_Pa <= 0.0:
        raise PowerConversionError(f"Air pressure_Pa must be positive, got {pressure_Pa}")
    limits = air_coolprop_limits()
    if temp_K < limits["Tmin_K"] or temp_K > limits["Tmax_K"]:
        flag = _flag(
            variable="temperature_K",
            value=temp_K,
            valid_range=(limits["Tmin_K"], limits["Tmax_K"]),
            reason="Air temperature is outside the CoolProp Tmin/Tmax fence",
        )
        _refuse(
            flag,
            "Air state is outside the CoolProp validity range: "
            f"temperature_K={temp_K}, valid_range=({limits['Tmin_K']}, {limits['Tmax_K']})",
        )
    if pressure_Pa > limits["pmax_Pa"]:
        flag = _flag(
            variable="pressure_Pa",
            value=pressure_Pa,
            valid_range=f"P <= {limits['pmax_Pa']} Pa (CoolProp pmax)",
            reason="Air pressure is above the CoolProp pmax fence",
        )
        _refuse(
            flag,
            "Air state is outside the CoolProp validity range: "
            f"pressure_Pa={pressure_Pa}, pmax_Pa={limits['pmax_Pa']}",
        )
    return limits


def _air_props(out: str, n1: str, v1: float, n2: str, v2: float) -> float:
    coolprop_mod = _require_coolprop()
    try:
        value = float(coolprop_mod.PropsSI(out, n1, v1, n2, v2, AIR_BACKEND))
    except (ValueError, RuntimeError) as exc:
        message = str(exc).splitlines()[0][:240]
        lowered = message.lower()
        if "two-phase" in lowered or "twophase" in lowered or "tmelt" in lowered:
            flag = _flag(
                variable=f"{n1},{n2}",
                value=float(v1),
                valid_range="single-phase gas or supercritical Air above the condensation boundary",
                reason=message,
            )
            flag["flag"] = "below_condensation_boundary"
            _refuse(
                flag,
                "Air state is at or below the CoolProp two-phase/condensation boundary: "
                + message,
            )
        raise PowerConversionError(
            f"CoolProp Air could not evaluate {out}({n1}={v1}, {n2}={v2}): {message}"
        ) from exc
    if not math.isfinite(value):
        raise PowerConversionError(
            f"CoolProp Air returned a non-finite {out} at {n1}={v1}, {n2}={v2}"
        )
    return value


def _air_phase(temp_K: float, pressure_Pa: float) -> str | None:
    from CoolProp.CoolProp import PhaseSI

    _require_coolprop()
    try:
        phase = str(PhaseSI("T", float(temp_K), "P", float(pressure_Pa), AIR_BACKEND))
    except (ValueError, RuntimeError) as exc:
        message = str(exc).splitlines()[0][:240]
        lowered = message.lower()
        if "two-phase" in lowered or "twophase" in lowered or "tmelt" in lowered:
            flag = _flag(
                variable="temperature_K",
                value=temp_K,
                valid_range="single-phase gas or supercritical Air above the condensation boundary",
                reason=message,
            )
            flag["flag"] = "below_condensation_boundary"
            flag["pressure_Pa"] = float(pressure_Pa)
            _refuse(
                flag,
                "Air state is at or below the CoolProp two-phase/condensation boundary: "
                + message,
            )
        return None
    if phase.startswith("unknown"):
        lowered = phase.lower()
        if "two-phase" in lowered or "twophase" in lowered or "tmelt" in lowered:
            flag = _flag(
                variable="temperature_K",
                value=temp_K,
                valid_range="single-phase gas or supercritical Air above the condensation boundary",
                reason=phase,
            )
            flag["flag"] = "below_condensation_boundary"
            flag["pressure_Pa"] = float(pressure_Pa)
            _refuse(
                flag,
                "Air state is at or below the CoolProp two-phase/condensation boundary: "
                + phase,
            )
        return None
    return phase


def _dew_temperature_K(pressure_Pa: float, limits: dict[str, float]) -> float | None:
    if pressure_Pa >= limits["p_critical_Pa"]:
        return None
    try:
        return _air_props("T", "P", float(pressure_Pa), "Q", 1.0)
    except CycleFluidOutOfRangeError:
        raise
    except PowerConversionError:
        return None


def require_air_above_condensation(temp_K: float, pressure_Pa: float) -> str:
    """Refuse liquid, two-phase, or at-or-below-dew Air states."""
    limits = require_air_tp_in_range(temp_K, pressure_Pa)
    phase = _air_phase(temp_K, pressure_Pa)
    dew = _dew_temperature_K(pressure_Pa, limits)
    condensed = False
    reason = ""
    if phase in CONDENSED_PHASES:
        condensed = True
        reason = f"CoolProp Air phase is {phase}"
    elif dew is not None and temp_K <= dew:
        condensed = True
        reason = f"temperature_K={temp_K} is at or below CoolProp dew temperature {dew} K"
    elif phase is None:
        condensed = True
        reason = "CoolProp Air phase is unavailable at this (T, P)"
    elif phase not in GAS_PHASES:
        condensed = True
        reason = f"CoolProp Air phase {phase!r} is not a gas or supercritical Brayton state"
    if condensed:
        flag = _flag(
            variable="temperature_K",
            value=temp_K,
            valid_range=(
                f"T > CoolProp dew/condensation boundary at P={pressure_Pa} Pa"
                if dew is None
                else f"T > {dew} K (CoolProp dew temperature at P={pressure_Pa} Pa)"
            ),
            reason=reason,
        )
        flag["flag"] = "below_condensation_boundary"
        flag["pressure_Pa"] = float(pressure_Pa)
        flag["phase"] = phase
        if dew is not None:
            flag["dew_temperature_K"] = dew
        _refuse(
            flag,
            "Air state is at or below the CoolProp two-phase/condensation boundary: "
            + reason,
        )
    return str(phase)


def air_state_from_TP(
    temp_K: float,
    pressure_Pa: float,
    *,
    mass_flow_kg_s: float | None = None,
) -> dict[str, Any]:
    phase = require_air_above_condensation(float(temp_K), float(pressure_Pa))
    enthalpy = _air_props("H", "T", float(temp_K), "P", float(pressure_Pa))
    entropy = _air_props("S", "T", float(temp_K), "P", float(pressure_Pa))
    density = _air_props("D", "T", float(temp_K), "P", float(pressure_Pa))
    viscosity = _air_props("V", "T", float(temp_K), "P", float(pressure_Pa))
    return {
        "fluid_id": AIR_FLUID_ID,
        "pressure_Pa": float(pressure_Pa),
        "temp_K": float(temp_K),
        "enthalpy_J_kg": enthalpy,
        "entropy_J_kgK": entropy,
        "density_kg_m3": density,
        "viscosity_Pa_s": viscosity,
        "quality": None,
        "phase": phase,
        "mass_flow_kg_s": mass_flow_kg_s,
        "backend": AIR_BACKEND,
        "flags": [],
        "notes": [
            "CoolProp Air pseudo-pure Helmholtz EOS",
            f"BibTeX-EOS {air_eos_citation()}",
        ],
        "usable_for_final_margins": True,
        "out_of_validity_range": False,
    }


def air_state_from_hP(
    enthalpy_J_kg: float,
    pressure_Pa: float,
    *,
    mass_flow_kg_s: float | None = None,
) -> Any:
    if not math.isfinite(enthalpy_J_kg):
        raise PowerConversionError("Air enthalpy_J_kg must be finite")
    if not math.isfinite(pressure_Pa) or pressure_Pa <= 0.0:
        raise PowerConversionError(f"Air pressure_Pa must be positive and finite, got {pressure_Pa}")
    limits = air_coolprop_limits()
    if pressure_Pa > limits["pmax_Pa"]:
        require_air_tp_in_range(limits["Tmin_K"], pressure_Pa)
    temp_K = _air_props("T", "H", float(enthalpy_J_kg), "P", float(pressure_Pa))
    return air_state_from_TP(temp_K, float(pressure_Pa), mass_flow_kg_s=mass_flow_kg_s)


def air_isentropic_enthalpy_J_kg(entropy_J_kgK: float, pressure_Pa: float) -> tuple[float, str]:
    limits = air_coolprop_limits()
    if pressure_Pa > limits["pmax_Pa"]:
        require_air_tp_in_range(limits["Tmin_K"], pressure_Pa)
    enthalpy = _air_props("H", "S", float(entropy_J_kgK), "P", float(pressure_Pa))
    # Confirm the isentropic outlet is a usable gas/supercritical state.
    air_state_from_hP(enthalpy, float(pressure_Pa))
    return enthalpy, AIR_BACKEND


def air_saturation_enthalpies(pressure_Pa: float) -> dict[str, Any]:
    """Bubble and dew enthalpies from CoolProp Air. Two-phase interiors are not returned."""
    limits = air_coolprop_limits()
    if pressure_Pa <= 0.0 or pressure_Pa >= limits["p_critical_Pa"]:
        raise PowerConversionError(
            "Air saturation properties require 0 < P < CoolProp Air critical pressure"
        )
    t_bubble = _air_props("T", "P", float(pressure_Pa), "Q", 0.0)
    t_dew = _air_props("T", "P", float(pressure_Pa), "Q", 1.0)
    h_f = _air_props("H", "P", float(pressure_Pa), "Q", 0.0)
    h_g = _air_props("H", "P", float(pressure_Pa), "Q", 1.0)
    return {
        "T_sat": t_dew,
        "T_bubble_K": t_bubble,
        "T_dew_K": t_dew,
        "h_f": h_f,
        "h_g": h_g,
        "h_fg": h_g - h_f,
        "rho_f": _air_props("D", "P", float(pressure_Pa), "Q", 0.0),
        "rho_g": _air_props("D", "P", float(pressure_Pa), "Q", 1.0),
        "mu_f": None,
        "mu_g": None,
        "sigma": None,
        "flags": [],
        "usable_for_final_margins": True,
        "backend": AIR_BACKEND,
    }
