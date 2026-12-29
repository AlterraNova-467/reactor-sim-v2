"""Real-fluid cycle properties for M4-T17.

H2O uses CoolProp 8.1.0 IF97::Water (IAPWS-IF97) as primary backend, with
CoolProp Water (IAPWS-95) as fallback, matching M4-T04. D2O, He and CO2 use
CoolProp HeavyWater, Helium and CarbonDioxide. Catalog T/P validity flags are
taken from M4-T04 evaluate_coolant_state, T_from_h and saturation_properties.

Entropy and isentropic flashes are evaluated with CoolProp.CoolProp.PropsSI
because M4-T04 does not expose entropy. No ideal-gas or steam-table substitute
is used. If CoolProp cannot be imported, evaluation raises CoolPropUnavailableError.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import ValidityFlag
from physics.power_conversion.errors import CoolPropUnavailableError, PowerConversionError
from physics.thermal_hydraulics.coolant_properties import (
    H2O_CROSS_CHECK_BACKEND,
    H2O_PRIMARY_BACKEND,
    T_from_h,
    evaluate_coolant_state,
    resolve_coolant_id,
    saturation_properties,
)

COOLPROP_BACKENDS: dict[str, tuple[str, ...]] = {
    "H2O": (H2O_PRIMARY_BACKEND, H2O_CROSS_CHECK_BACKEND),
    "D2O": ("HeavyWater",),
    "He": ("Helium",),
    "CO2": ("CarbonDioxide",),
}

CORRELATION_FLUIDS = frozenset({"Na", "Pb", "LBE", "NaK-78", "FLiBe", "FLiNaK"})


def require_coolprop() -> Any:
    """Import CoolProp.CoolProp or raise a clear RuntimeError."""
    try:
        from CoolProp import CoolProp as coolprop_mod
    except ImportError as exc:
        raise CoolPropUnavailableError(
            "CoolProp 8.1.0 is required for M4-T17 real-fluid cycle properties "
            "and is not importable. Fake steam tables and ideal-gas fallbacks "
            "are not used."
        ) from exc
    return coolprop_mod


def coolprop_available() -> bool:
    try:
        require_coolprop()
    except CoolPropUnavailableError:
        return False
    return True


def _props_si(backend: str, out: str, n1: str, v1: float, n2: str, v2: float) -> float:
    coolprop_mod = require_coolprop()
    value = float(coolprop_mod.PropsSI(out, n1, v1, n2, v2, backend))
    if not math.isfinite(value):
        raise PowerConversionError(
            f"CoolProp backend {backend} returned a non-finite {out} at {n1}={v1}, {n2}={v2}"
        )
    return value


def _first_backend_value(
    backends: tuple[str, ...], out: str, n1: str, v1: float, n2: str, v2: float
) -> tuple[float, str]:
    errors: list[str] = []
    for backend in backends:
        try:
            return _props_si(backend, out, n1, v1, n2, v2), backend
        except CoolPropUnavailableError:
            raise
        except (ValueError, RuntimeError) as exc:
            errors.append(f"{backend}: {type(exc).__name__}: {str(exc).splitlines()[0][:220]}")
    raise PowerConversionError(
        f"CoolProp could not evaluate {out}({n1}={v1}, {n2}={v2}): " + "; ".join(errors)
    )


def backends_for_fluid(fluid_id: str) -> tuple[str, ...]:
    cid = resolve_coolant_id(fluid_id)
    if cid in COOLPROP_BACKENDS:
        return COOLPROP_BACKENDS[cid]
    if cid in CORRELATION_FLUIDS:
        return ()
    raise PowerConversionError(f"no cycle-property backend for fluid {fluid_id!r}")


@dataclass
class CycleState:
    """Thermodynamic state of one cycle stream."""

    fluid_id: str
    pressure_Pa: float
    temp_K: float | None
    enthalpy_J_kg: float | None
    entropy_J_kgK: float | None
    density_kg_m3: float | None
    viscosity_Pa_s: float | None
    quality: float | None
    phase: str | None
    mass_flow_kg_s: float | None
    backend: str
    flags: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    usable_for_final_margins: bool = True
    out_of_validity_range: bool = False

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "fluid_id": self.fluid_id,
            "pressure_Pa": self.pressure_Pa,
            "backend": self.backend,
            "flags": list(self.flags),
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "out_of_validity_range": self.out_of_validity_range,
        }
        if self.temp_K is not None:
            payload["temp_K"] = self.temp_K
        if self.enthalpy_J_kg is not None:
            payload["enthalpy_J_kg"] = self.enthalpy_J_kg
        if self.entropy_J_kgK is not None:
            payload["entropy_J_kgK"] = self.entropy_J_kgK
        if self.density_kg_m3 is not None:
            payload["density_kg_m3"] = self.density_kg_m3
        if self.viscosity_Pa_s is not None:
            payload["viscosity_Pa_s"] = self.viscosity_Pa_s
        if self.quality is not None:
            payload["quality"] = self.quality
        if self.phase is not None:
            payload["phase"] = self.phase
        if self.mass_flow_kg_s is not None:
            payload["mass_flow_kg_s"] = self.mass_flow_kg_s
        return payload


def _flag_dicts(flags: tuple[ValidityFlag, ...] | list[ValidityFlag]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for flag in flags:
        if hasattr(flag, "as_dict"):
            out.append(flag.as_dict())
        else:
            out.append(dict(flag))  # type: ignore[arg-type]
    return out


def _quality_from_h(fluid_id: str, enthalpy_J_kg: float, pressure_Pa: float) -> float | None:
    cid = resolve_coolant_id(fluid_id)
    if cid not in {"H2O", "D2O"}:
        return None
    sat = saturation_properties(cid, pressure_Pa)
    hf = sat.properties["h_f"].value
    hg = sat.properties["h_g"].value
    if hf is None or hg is None or hg <= hf:
        return None
    if enthalpy_J_kg < hf or enthalpy_J_kg > hg:
        return None
    return (enthalpy_J_kg - hf) / (hg - hf)


def state_from_TP(
    fluid_id: str,
    temp_K: float,
    pressure_Pa: float,
    *,
    mass_flow_kg_s: float | None = None,
) -> CycleState:
    """State at (T, P). Reuses M4-T04 for catalog properties and flags."""
    cid = resolve_coolant_id(fluid_id)
    catalog = evaluate_coolant_state(cid, float(temp_K), float(pressure_Pa))
    flags = _flag_dicts(catalog.flags)
    notes = list(catalog.notes)
    backends = backends_for_fluid(cid)
    entropy = None
    backend = catalog.backend
    if backends:
        entropy, backend = _first_backend_value(
            backends, "S", "T", float(temp_K), "P", float(pressure_Pa)
        )
        if backend != backends[0]:
            notes.append(f"{backends[0]} entropy fallback backend {backend} used")
    else:
        notes.append(
            f"{cid} entropy is not evaluated: M4-T04 correlation fluids have no CoolProp entropy backend"
        )
    quality = None
    if catalog.phase == "two_phase":
        quality = None
        notes.append("two-phase (T, P) state: quality is not defined")
    usable = bool(catalog.usable_for_final_margins) and catalog.h is not None
    return CycleState(
        fluid_id=cid,
        pressure_Pa=float(pressure_Pa),
        temp_K=float(temp_K),
        enthalpy_J_kg=catalog.h,
        entropy_J_kgK=entropy,
        density_kg_m3=catalog.rho,
        viscosity_Pa_s=catalog.mu,
        quality=quality,
        phase=catalog.phase,
        mass_flow_kg_s=mass_flow_kg_s,
        backend=backend,
        flags=flags,
        notes=notes,
        usable_for_final_margins=usable,
        out_of_validity_range=bool(catalog.out_of_validity_range),
    )


def state_from_hP(
    fluid_id: str,
    enthalpy_J_kg: float,
    pressure_Pa: float,
    *,
    mass_flow_kg_s: float | None = None,
) -> CycleState:
    """State at (h, P). Two-phase H2O/D2O quality is computed from saturation enthalpies."""
    cid = resolve_coolant_id(fluid_id)
    inverted = T_from_h(cid, float(enthalpy_J_kg), float(pressure_Pa))
    flags = _flag_dicts(inverted.flags)
    notes = list(inverted.notes)
    backends = backends_for_fluid(cid)
    quality = _quality_from_h(cid, float(enthalpy_J_kg), float(pressure_Pa))
    entropy = None
    density = None
    viscosity = None
    backend = inverted.backend
    temp_K = inverted.temp_K
    phase = inverted.phase
    if backends:
        if quality is not None:
            sat = saturation_properties(cid, float(pressure_Pa))
            sf, backend_s = _first_backend_value(
                backends, "S", "P", float(pressure_Pa), "Q", 0.0
            )
            sg, _ = _first_backend_value(backends, "S", "P", float(pressure_Pa), "Q", 1.0)
            entropy = sf + quality * (sg - sf)
            rhof = sat.properties["rho_f"].value
            rhog = sat.properties["rho_g"].value
            muf = sat.properties["mu_f"].value
            mug = sat.properties["mu_g"].value
            if rhof is not None and rhog is not None:
                density = 1.0 / (quality / rhog + (1.0 - quality) / rhof)
            if muf is not None and mug is not None:
                viscosity = muf  # liquid viscosity used only with two-phase flags
                notes.append(
                    "two-phase viscosity is not a single CoolProp value; saturated-liquid mu is stored and the state is flagged"
                )
            flags.extend(_flag_dicts(sat.flags))
            backend = backend_s
            phase = "two_phase"
            temp_K = sat.properties["T_sat"].value
        else:
            entropy, backend = _first_backend_value(
                backends, "S", "H", float(enthalpy_J_kg), "P", float(pressure_Pa)
            )
            try:
                density, _ = _first_backend_value(
                    backends, "D", "H", float(enthalpy_J_kg), "P", float(pressure_Pa)
                )
            except PowerConversionError as exc:
                notes.append(str(exc))
            if temp_K is not None:
                catalog = evaluate_coolant_state(cid, float(temp_K), float(pressure_Pa))
                viscosity = catalog.mu
                flags.extend(_flag_dicts(catalog.flags))
                notes.extend(catalog.notes)
                if catalog.phase:
                    phase = catalog.phase
    elif temp_K is not None:
        catalog = evaluate_coolant_state(cid, float(temp_K), float(pressure_Pa))
        density = catalog.rho
        viscosity = catalog.mu
        flags.extend(_flag_dicts(catalog.flags))
        notes.extend(catalog.notes)
        notes.append(
            f"{cid} entropy is not evaluated: M4-T04 correlation fluids have no CoolProp entropy backend"
        )
    usable = inverted.usable_for_final_margins and inverted.temp_K is not None
    if quality is not None:
        usable = False
        notes.append("two-phase (h, P) state is not usable for final margins")
    # Dedupe flags by serialized form
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for flag in flags:
        key = str(sorted(flag.items()))
        if key not in seen:
            seen.add(key)
            unique.append(flag)
    return CycleState(
        fluid_id=cid,
        pressure_Pa=float(pressure_Pa),
        temp_K=temp_K,
        enthalpy_J_kg=float(enthalpy_J_kg),
        entropy_J_kgK=entropy,
        density_kg_m3=density,
        viscosity_Pa_s=viscosity,
        quality=quality,
        phase=phase,
        mass_flow_kg_s=mass_flow_kg_s,
        backend=backend,
        flags=unique,
        notes=list(dict.fromkeys(notes)),
        usable_for_final_margins=usable and not unique,
        out_of_validity_range=bool(unique) or inverted.out_of_validity_range,
    )


def isentropic_enthalpy_J_kg(fluid_id: str, entropy_J_kgK: float, pressure_Pa: float) -> tuple[float, str]:
    """Isentropic outlet enthalpy h(s, P) from CoolProp."""
    backends = backends_for_fluid(fluid_id)
    if not backends:
        raise PowerConversionError(
            f"isentropic flash requires a CoolProp fluid; {fluid_id!r} has no entropy backend"
        )
    return _first_backend_value(backends, "H", "S", float(entropy_J_kgK), "P", float(pressure_Pa))


def saturation_enthalpies(fluid_id: str, pressure_Pa: float) -> dict[str, Any]:
    """Saturated-liquid and saturated-vapour enthalpies from M4-T04."""
    sat = saturation_properties(fluid_id, float(pressure_Pa))
    return {
        "T_sat": sat.properties["T_sat"].value,
        "h_f": sat.properties["h_f"].value,
        "h_g": sat.properties["h_g"].value,
        "h_fg": sat.properties["h_fg"].value,
        "rho_f": sat.properties["rho_f"].value,
        "rho_g": sat.properties["rho_g"].value,
        "mu_f": sat.properties["mu_f"].value,
        "mu_g": sat.properties["mu_g"].value,
        "sigma": sat.properties["sigma"].value,
        "flags": _flag_dicts(sat.flags),
        "usable_for_final_margins": sat.usable_for_final_margins,
        "backend": sat.backend,
    }
