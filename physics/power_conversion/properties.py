"""Real-fluid cycle properties for M4-T17.

H2O uses CoolProp 8.1.0 IF97::Water (IAPWS-IF97) as primary backend, with
CoolProp Water (IAPWS-95) as fallback, matching M4-T04. D2O, He and CO2 use
CoolProp HeavyWater, Helium and CarbonDioxide. Air uses CoolProp fluid name
Air (pseudo-pure Helmholtz EOS) on the gas Brayton path (M5-T13). ORC fluids
R245fa, Toluene, Isopentane and n-Pentane use CoolProp Helmholtz EOS backends
of those exact names on the Rankine path (M5-T14). Catalog T/P
validity flags are taken from M4-T04 evaluate_coolant_state, T_from_h and
saturation_properties. Air and ORC Tmin/Tmax/pmax fences are taken from
CoolProp at runtime.

Entropy and isentropic flashes are evaluated with CoolProp.CoolProp.PropsSI
because M4-T04 does not expose entropy. No ideal-gas or steam-table substitute
is used. If CoolProp cannot be imported, evaluation raises CoolPropUnavailableError.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import ValidityFlag
from physics.power_conversion.air_properties import (
    AIR_FLUID_ID,
    air_isentropic_enthalpy_J_kg,
    air_saturation_enthalpies,
    air_state_from_hP,
    air_state_from_TP,
    is_air_identifier,
)
from physics.power_conversion.errors import CoolPropUnavailableError, PowerConversionError
from physics.power_conversion.orc import (
    is_orc_identifier,
    orc_isentropic_enthalpy_J_kg,
    orc_saturation_enthalpies,
    orc_state_from_hP,
    orc_state_from_TP,
    resolve_orc_fluid_id,
)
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
    "Air": ("Air",),
    "R245fa": ("R245fa",),
    "Toluene": ("Toluene",),
    "Isopentane": ("Isopentane",),
    "n-Pentane": ("n-Pentane",),
}

CORRELATION_FLUIDS = frozenset({"Na", "Pb", "LBE", "NaK-78", "FLiBe", "FLiNaK"})

# Numerical enthalpy match for the saturated-liquid / saturated-vapour boundary.
# Not a physics value.
SATURATION_BOUNDARY_RELATIVE_TOLERANCE = 1.0e-8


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


def resolve_cycle_fluid_id(fluid_id: str) -> str:
    """Canonical cycle working-fluid ID. Air and ORC fluids are not M4-T04 reactor coolants."""
    if is_air_identifier(fluid_id):
        return AIR_FLUID_ID
    if is_orc_identifier(fluid_id):
        return resolve_orc_fluid_id(fluid_id)
    return resolve_coolant_id(fluid_id)


def _cycle_state_from_payload_dict(payload: dict[str, Any]) -> CycleState:
    return CycleState(
        fluid_id=str(payload["fluid_id"]),
        pressure_Pa=float(payload["pressure_Pa"]),
        temp_K=payload.get("temp_K"),
        enthalpy_J_kg=payload.get("enthalpy_J_kg"),
        entropy_J_kgK=payload.get("entropy_J_kgK"),
        density_kg_m3=payload.get("density_kg_m3"),
        viscosity_Pa_s=payload.get("viscosity_Pa_s"),
        quality=payload.get("quality"),
        phase=payload.get("phase"),
        mass_flow_kg_s=payload.get("mass_flow_kg_s"),
        backend=str(payload["backend"]),
        flags=list(payload.get("flags") or []),
        notes=list(payload.get("notes") or []),
        usable_for_final_margins=bool(payload.get("usable_for_final_margins", True)),
        out_of_validity_range=bool(payload.get("out_of_validity_range", False)),
    )


def backends_for_fluid(fluid_id: str) -> tuple[str, ...]:
    cid = resolve_cycle_fluid_id(fluid_id)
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


def _enthalpy_near(value: float, target: float) -> bool:
    return abs(value - target) <= SATURATION_BOUNDARY_RELATIVE_TOLERANCE * max(abs(target), 1.0)


def _two_phase_tp_flag(flag: Mapping[str, Any] | dict[str, Any]) -> bool:
    variable = str(flag.get("variable", ""))
    valid_range = str(flag.get("valid_range", ""))
    return "two-phase saturation state" in variable or "two_phase_state_not_defined_at_T_P" in valid_range


def _quality_from_h(fluid_id: str, enthalpy_J_kg: float, pressure_Pa: float) -> float | None:
    cid = resolve_cycle_fluid_id(fluid_id)
    if cid not in {"H2O", "D2O"}:
        return None
    sat = saturation_properties(cid, pressure_Pa)
    hf = sat.properties["h_f"].value
    hg = sat.properties["h_g"].value
    if hf is None or hg is None or hg <= hf:
        return None
    if _enthalpy_near(enthalpy_J_kg, float(hf)):
        return 0.0
    if _enthalpy_near(enthalpy_J_kg, float(hg)):
        return 1.0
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
    cid = resolve_cycle_fluid_id(fluid_id)
    if cid == AIR_FLUID_ID:
        return _cycle_state_from_payload_dict(
            air_state_from_TP(float(temp_K), float(pressure_Pa), mass_flow_kg_s=mass_flow_kg_s)
        )
    if cid in {"R245fa", "Toluene", "Isopentane", "n-Pentane"}:
        return _cycle_state_from_payload_dict(
            orc_state_from_TP(
                cid, float(temp_K), float(pressure_Pa), mass_flow_kg_s=mass_flow_kg_s
            )
        )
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
    cid = resolve_cycle_fluid_id(fluid_id)
    if cid == AIR_FLUID_ID:
        return _cycle_state_from_payload_dict(
            air_state_from_hP(
                float(enthalpy_J_kg), float(pressure_Pa), mass_flow_kg_s=mass_flow_kg_s
            )
        )
    if cid in {"R245fa", "Toluene", "Isopentane", "n-Pentane"}:
        return _cycle_state_from_payload_dict(
            orc_state_from_hP(
                cid,
                float(enthalpy_J_kg),
                float(pressure_Pa),
                mass_flow_kg_s=mass_flow_kg_s,
            )
        )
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
    subcooled_from_enthalpy = False
    if quality is None and cid in {"H2O", "D2O"}:
        sat_h = saturation_properties(cid, float(pressure_Pa))
        hf = sat_h.properties["h_f"].value
        if hf is not None and float(enthalpy_J_kg) < float(hf) and not _enthalpy_near(
            float(enthalpy_J_kg), float(hf)
        ):
            # 1 J/kg below h_f is still compressed or subcooled liquid. T(h, P)
            # inversion can land on T_sat and be labeled two-phase by (T, P).
            subcooled_from_enthalpy = True
            phase = "liquid"
            flags = [flag for flag in flags if not _two_phase_tp_flag(flag)]
            notes = [
                note
                for note in notes
                if "two-phase" not in note and "quality is not determined" not in note
            ]
            notes.append(
                "subcooled or compressed liquid: enthalpy is below saturated-liquid h_f"
            )
    saturation_defined = quality is not None
    if saturation_defined:
        # (h, P) saturation and two-phase states are defined by quality. Do not copy
        # M4-T04 (T, P) two-phase flags, which apply because (T, P) is undefined on
        # the saturation line.
        flags = [flag for flag in flags if not _two_phase_tp_flag(flag)]
        notes = [
            note
            for note in notes
            if "two-phase" not in note and "quality is not determined" not in note
        ]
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
            if quality == 0.0:
                density = rhof
                viscosity = muf
                phase = "saturated_liquid"
                notes.append("saturated-liquid (h, P) boundary state from saturation properties")
            elif quality == 1.0:
                density = rhog
                viscosity = mug
                phase = "saturated_vapour"
                notes.append("saturated-vapour (h, P) boundary state from saturation properties")
            else:
                if rhof is not None and rhog is not None:
                    density = 1.0 / (quality / rhog + (1.0 - quality) / rhof)
                viscosity = None
                phase = "two_phase"
                notes.append(
                    "two-phase (h, P) quality is defined from saturation enthalpies; "
                    "a single mixture viscosity is not stored"
                )
            flags.extend(_flag_dicts(sat.flags))
            backend = backend_s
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
                catalog_flags = _flag_dicts(catalog.flags)
                if subcooled_from_enthalpy:
                    catalog_flags = [flag for flag in catalog_flags if not _two_phase_tp_flag(flag)]
                    notes.extend(
                        note
                        for note in catalog.notes
                        if "two-phase" not in note and "quality is not determined" not in note
                    )
                    phase = "liquid"
                else:
                    flags.extend(catalog_flags)
                    notes.extend(catalog.notes)
                    if catalog.phase:
                        phase = catalog.phase
                    catalog_flags = []
                flags.extend(catalog_flags)
    elif temp_K is not None:
        catalog = evaluate_coolant_state(cid, float(temp_K), float(pressure_Pa))
        density = catalog.rho
        viscosity = catalog.mu
        flags.extend(_flag_dicts(catalog.flags))
        notes.extend(catalog.notes)
        notes.append(
            f"{cid} entropy is not evaluated: M4-T04 correlation fluids have no CoolProp entropy backend"
        )
    usable = inverted.temp_K is not None
    if subcooled_from_enthalpy:
        usable = inverted.temp_K is not None
    elif not saturation_defined:
        usable = usable and inverted.usable_for_final_margins
    # Dedupe flags by serialized form
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for flag in flags:
        key = str(sorted(flag.items()))
        if key not in seen:
            seen.add(key)
            unique.append(flag)
    catalog_oor = inverted.out_of_validity_range and not saturation_defined and not subcooled_from_enthalpy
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
        out_of_validity_range=bool(unique) or catalog_oor,
    )


def isentropic_enthalpy_J_kg(fluid_id: str, entropy_J_kgK: float, pressure_Pa: float) -> tuple[float, str]:
    """Isentropic outlet enthalpy h(s, P) from CoolProp."""
    if is_air_identifier(fluid_id):
        return air_isentropic_enthalpy_J_kg(float(entropy_J_kgK), float(pressure_Pa))
    if is_orc_identifier(fluid_id):
        return orc_isentropic_enthalpy_J_kg(
            fluid_id, float(entropy_J_kgK), float(pressure_Pa)
        )
    backends = backends_for_fluid(fluid_id)
    if not backends:
        raise PowerConversionError(
            f"isentropic flash requires a CoolProp fluid; {fluid_id!r} has no entropy backend"
        )
    return _first_backend_value(backends, "H", "S", float(entropy_J_kgK), "P", float(pressure_Pa))


def saturation_enthalpies(fluid_id: str, pressure_Pa: float) -> dict[str, Any]:
    """Saturated-liquid and saturated-vapour enthalpies from M4-T04."""
    if is_air_identifier(fluid_id):
        return air_saturation_enthalpies(float(pressure_Pa))
    if is_orc_identifier(fluid_id):
        return orc_saturation_enthalpies(fluid_id, float(pressure_Pa))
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
