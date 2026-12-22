"""Coolant property evaluation for all 10 coolants for thermal-hydraulics use (M4-T04).

Coolants: H2O, D2O, He, CO2/sCO2, Na, Pb, LBE, NaK-78, FLiBe, FLiNaK. The fuel salt
FLiBe-UF4 is recognized but refused with SourceCoefficientsUnavailableError because its
thermophysical models (flibe_uf4_ornl_cp, flibe_uf4_ornl_k, flibe_uf4_ornl_mu) are
source_coefficients_unavailable; pure FLiBe values are never substituted.

Backends (approved records in data/thermal_hydraulics/approved_correlations.json):
- H2O: CoolProp 8.1.0 IF97::Water (IAPWS-IF97) primary for rho, h, cp, k, mu and all
  saturation properties including surface tension; CoolProp Water (IAPWS-95) is the
  fallback for any property IF97::Water cannot evaluate at the requested state, and the
  cross-check backend (water_backend_cross_check). The backend is recorded per property.
- D2O, He, CO2/sCO2: CoolProp 8.1.0 HeavyWater, Helium, CarbonDioxide.
- Na, Pb, LBE, NaK-78, FLiBe, FLiNaK: cited k(T), cp(T), mu(T) from the M4-T02 registry
  (physics/materials/thermophysical_registry.py) and cited rho(T) from the M2 density
  registry (physics/materials/density.py), so each formula has a single source of truth.
  Enthalpy h(T) - h(T_ref) is the analytic integral of the registered cp(T) from the
  documented reference temperature T_ref (the cited melting point; 398.0 K for LBE, which
  reuses physics/materials/thermophysical.py:lbe_oecd_nea_2015_state inside 400-1100 K).

Out-of-range rule (approved proposal Section 1): a state outside a cited validity range is
never clamped or extrapolated silently. The result carries explicit out_of_validity_range
flags (correlation, variable, value, valid_range) and usable_for_final_margins is False.
Values are the cited expression or backend evaluated at the requested point when that is
defined; when the backend or expression cannot be evaluated, the property is None and the
result is flagged. No fallback guess is ever substituted.

Units: T in K, P in Pa at the API boundary, rho in kg/m^3, k in W/(m*K), cp in J/(kg*K),
mu in Pa*s, h in J/kg, sigma in N/m, Pr = cp*mu/k dimensionless.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from CoolProp.CoolProp import AbstractState, PhaseSI, PropsSI

from physics.materials.density import CORRELATION_REGISTRY
from physics.materials.thermophysical import lbe_oecd_nea_2015_state
from physics.materials.thermophysical_registry import (
    OUT_OF_VALIDITY_RANGE,
    SourceCoefficientsUnavailableError,
    ValidityFlag,
    evaluate_thermophysical_model,
    get_thermophysical_model,
)

_ROOT = Path(__file__).resolve().parents[2]
_APPROVED_PATH = _ROOT / "data" / "thermal_hydraulics" / "approved_correlations.json"
_MATERIALS_DIR = _ROOT / "data" / "materials"

H2O_PRIMARY_BACKEND = "IF97::Water"
H2O_CROSS_CHECK_BACKEND = "Water"

PROPERTY_UNITS: dict[str, str] = {
    "rho": "kg/m^3",
    "k": "W/(m*K)",
    "cp": "J/(kg*K)",
    "mu": "Pa*s",
    "h": "J/kg",
    "Pr": "dimensionless",
}
STATE_PROPERTIES = ("rho", "k", "cp", "mu", "h", "Pr")

SATURATION_UNITS: dict[str, str] = {
    "T_sat": "K",
    "P_sat": "Pa",
    "h_f": "J/kg",
    "h_g": "J/kg",
    "h_fg": "J/kg",
    "rho_f": "kg/m^3",
    "rho_g": "kg/m^3",
    "mu_f": "Pa*s",
    "mu_g": "Pa*s",
    "k_f": "W/(m*K)",
    "k_g": "W/(m*K)",
    "cp_f": "J/(kg*K)",
    "cp_g": "J/(kg*K)",
    "sigma": "N/m",
}

TWO_PHASE_AT_TP = "two_phase_state_not_defined_at_T_P"

# Approved near-critical CO2 band (CO2-NEAR-CRITICAL-FLAG-BAND, implemented by M4-T07 for
# constant-property Gnielinski). Reported here as information for downstream tickets.
CO2_NEAR_CRITICAL_RECORD = "CO2-NEAR-CRITICAL-FLAG-BAND"


class UnknownCoolantError(KeyError):
    """Raised when a coolant identifier is not one of the supported coolants."""


class SaturationNotApplicableError(ValueError):
    """Raised when saturation properties are requested for a coolant without a saturation model."""


@dataclass(frozen=True)
class CoolantPropertyValue:
    """One property at one state, with its backend/correlation and flags."""

    name: str
    value: float | None
    unit: str
    backend: str
    out_of_validity_range: bool
    flags: tuple[ValidityFlag, ...]
    usable_for_final_margins: bool
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": self.value,
            "unit": self.unit,
            "backend": self.backend,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class CoolantState:
    """Coolant properties at (T, P)."""

    coolant_id: str
    temp_K: float
    pressure_Pa: float
    properties: Mapping[str, CoolantPropertyValue]
    property_backends: Mapping[str, str]
    backend: str
    phase: str | None
    out_of_validity_range: bool
    flags: tuple[ValidityFlag, ...]
    usable_for_final_margins: bool
    notes: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    info: Mapping[str, Any] = field(default_factory=dict)

    @property
    def rho(self) -> float | None:
        return self.properties["rho"].value

    @property
    def k(self) -> float | None:
        return self.properties["k"].value

    @property
    def cp(self) -> float | None:
        return self.properties["cp"].value

    @property
    def mu(self) -> float | None:
        return self.properties["mu"].value

    @property
    def h(self) -> float | None:
        return self.properties["h"].value

    @property
    def Pr(self) -> float | None:
        return self.properties["Pr"].value

    def as_dict(self) -> dict[str, Any]:
        return {
            "coolant_id": self.coolant_id,
            "temp_K": self.temp_K,
            "pressure_Pa": self.pressure_Pa,
            "properties": {n: p.as_dict() for n, p in self.properties.items()},
            "property_backends": dict(self.property_backends),
            "backend": self.backend,
            "phase": self.phase,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
            "tags": list(self.tags),
            "info": dict(self.info),
        }


@dataclass(frozen=True)
class SaturationState:
    """Saturation properties of H2O or D2O at pressure P (and P_sat at T_sat)."""

    coolant_id: str
    pressure_Pa: float
    properties: Mapping[str, CoolantPropertyValue]
    property_backends: Mapping[str, str]
    backend: str
    out_of_validity_range: bool
    flags: tuple[ValidityFlag, ...]
    usable_for_final_margins: bool
    notes: tuple[str, ...] = ()

    def value(self, name: str) -> float | None:
        return self.properties[name].value

    def as_dict(self) -> dict[str, Any]:
        return {
            "coolant_id": self.coolant_id,
            "pressure_Pa": self.pressure_Pa,
            "properties": {n: p.as_dict() for n, p in self.properties.items()},
            "property_backends": dict(self.property_backends),
            "backend": self.backend,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class TemperatureFromEnthalpy:
    """Result of the inverse T(h, P)."""

    coolant_id: str
    enthalpy_J_kg: float
    pressure_Pa: float
    temp_K: float | None
    phase: str | None
    backend: str
    out_of_validity_range: bool
    flags: tuple[ValidityFlag, ...]
    usable_for_final_margins: bool
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "coolant_id": self.coolant_id,
            "enthalpy_J_kg": self.enthalpy_J_kg,
            "pressure_Pa": self.pressure_Pa,
            "temp_K": self.temp_K,
            "phase": self.phase,
            "backend": self.backend,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


# --------------------------------------------------------------------------------------
# Coolant definitions
# --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class _CoolantDef:
    coolant_id: str
    kind: str  # "coolprop" or "correlation"
    catalog_file: str
    approved_record: str
    coolprop_backend: str = ""
    density_correlation: str = ""
    k_model: str = ""
    cp_model: str = ""
    mu_model: str = ""
    aliases: tuple[str, ...] = ()


_COOLANTS: dict[str, _CoolantDef] = {
    "H2O": _CoolantDef("H2O", "coolprop", "coolants/h2o.json", "PROP-H2O-IF97", H2O_PRIMARY_BACKEND,
                       aliases=("water", "coolant.h2o", "moderator.h2o")),
    "D2O": _CoolantDef("D2O", "coolprop", "coolants/d2o.json", "PROP-D2O-COOLPROP", "HeavyWater",
                       aliases=("heavywater", "heavy water", "coolant.d2o", "moderator.d2o")),
    "He": _CoolantDef("He", "coolprop", "coolants/helium.json", "PROP-HE-COOLPROP", "Helium",
                      aliases=("helium", "coolant.helium")),
    "CO2": _CoolantDef("CO2", "coolprop", "coolants/co2_sco2.json", "PROP-CO2-COOLPROP", "CarbonDioxide",
                       aliases=("sco2", "co2/sco2", "co2_sco2", "carbondioxide", "coolant.co2_sco2")),
    "Na": _CoolantDef("Na", "correlation", "coolants/sodium.json", "PROP-NA-FINK-1995",
                      density_correlation="sodium_anl_re_95_2_liquid", k_model="sodium_anl_re_95_2_k",
                      cp_model="sodium_anl_re_95_2_cp", mu_model="sodium_anl_re_95_2_mu",
                      aliases=("sodium", "coolant.sodium")),
    "Pb": _CoolantDef("Pb", "correlation", "coolants/lead.json", "PROP-PB-OECD-NEA-2015",
                      density_correlation="lead_oecd_nea_2015_liquid", k_model="lead_oecd_nea_2015_k",
                      cp_model="lead_oecd_nea_2015_cp", mu_model="lead_oecd_nea_2015_mu",
                      aliases=("lead", "coolant.lead")),
    "LBE": _CoolantDef("LBE", "correlation", "coolants/lbe.json", "PROP-LBE-OECD-NEA-2015-ENTHALPY",
                       density_correlation="lbe_oecd_nea_2015_liquid", k_model="lbe_oecd_nea_2015_k",
                       cp_model="lbe_oecd_nea_2015_cp", mu_model="lbe_oecd_nea_2015_mu",
                       aliases=("lead-bismuth", "lead bismuth eutectic", "coolant.lbe")),
    "NaK-78": _CoolantDef("NaK-78", "correlation", "coolants/nak_78.json", "PROP-NAK78-FOUST-1972",
                          density_correlation="nak78_foust_1972_liquid", k_model="nak78_foust_1972_k",
                          cp_model="nak78_foust_1972_cp", mu_model="nak78_foust_1972_mu",
                          aliases=("nak78", "nak", "nak-78", "coolant.nak_78")),
    "FLiBe": _CoolantDef("FLiBe", "correlation", "coolants/flibe.json", "PROP-FLIBE-ORNL-2006",
                         density_correlation="flibe_ornl_2006_liquid", k_model="flibe_ornl_2006_k",
                         cp_model="flibe_ornl_2006_cp", mu_model="flibe_ornl_2006_mu",
                         aliases=("flibe", "coolant.flibe")),
    "FLiNaK": _CoolantDef("FLiNaK", "correlation", "coolants/flinak.json", "PROP-FLINAK-ORNL-2006",
                          density_correlation="flinak_ornl_2006_liquid", k_model="flinak_ornl_2006_k",
                          cp_model="flinak_ornl_2006_cp", mu_model="flinak_ornl_2006_mu",
                          aliases=("flinak", "coolant.flinak")),
}

SUPPORTED_COOLANTS: tuple[str, ...] = tuple(_COOLANTS)
BLOCKED_COOLANTS: tuple[str, ...] = ("FLiBe-UF4",)
_BLOCKED_ALIASES = {"flibe-uf4", "flibeuf4", "flibe_uf4", "fuel.flibe_uf4", "flibe-uf4 fuel salt"}
_BLOCKED_MODELS = ("flibe_uf4_ornl_cp", "flibe_uf4_ornl_k", "flibe_uf4_ornl_mu")

_ALIAS_MAP: dict[str, str] = {}
for _cid, _cdef in _COOLANTS.items():
    _ALIAS_MAP[_cid.lower()] = _cid
    for _a in _cdef.aliases:
        _ALIAS_MAP[_a.lower()] = _cid


def resolve_coolant_id(coolant_id: str) -> str:
    """Return the canonical coolant ID; refuse FLiBe-UF4; raise for unknown IDs."""
    key = str(coolant_id).strip().lower()
    if key in _BLOCKED_ALIASES:
        reasons = []
        for model_id in _BLOCKED_MODELS:
            model = get_thermophysical_model(model_id)
            reasons.append(f"{model_id}: {model.unavailable_reason}")
        raise SourceCoefficientsUnavailableError(
            "source_coefficients_unavailable: FLiBe-UF4 fuel salt thermophysical properties are blocked ("
            + "; ".join(reasons)
            + "); pure FLiBe values are not substituted"
        )
    try:
        return _ALIAS_MAP[key]
    except KeyError:
        raise UnknownCoolantError(
            f"unknown coolant {coolant_id!r}; supported coolants: {', '.join(SUPPORTED_COOLANTS)}"
        ) from None


@cache
def _catalog_record(rel: str) -> dict[str, Any]:
    return json.loads((_MATERIALS_DIR / rel).read_text(encoding="utf-8"))


@cache
def _approved_record(record_id: str) -> dict[str, Any]:
    data = json.loads(_APPROVED_PATH.read_text(encoding="utf-8"))
    for rec in data["correlations"]:
        if rec.get("correlation_id") == record_id:
            return rec
    raise KeyError(f"approved correlation record {record_id!r} not found")


def _catalog_ranges(cdef: _CoolantDef) -> tuple[tuple[float, float], tuple[float, float]]:
    rec = _catalog_record(cdef.catalog_file)
    t = rec["valid_temp_range_K"]
    p = rec["valid_pressure_range_MPa"]
    return (float(t[0]), float(t[1])), (float(p[0]) * 1.0e6, float(p[1]) * 1.0e6)


def coolant_validity_ranges(coolant_id: str) -> dict[str, Any]:
    """Cited coolant-level validity ranges (catalog record and approved M4-T01 record)."""
    cid = resolve_coolant_id(coolant_id)
    cdef = _COOLANTS[cid]
    (t_lo, t_hi), (p_lo, p_hi) = _catalog_ranges(cdef)
    approved = _approved_record(cdef.approved_record)
    return {
        "coolant_id": cid,
        "catalog_temp_range_K": (t_lo, t_hi),
        "catalog_pressure_range_Pa": (p_lo, p_hi),
        "approved_record": cdef.approved_record,
        "approved_validity_ranges": tuple(approved.get("validity_ranges", [])),
        "source_citation": approved.get("source_citation", ""),
    }


# --------------------------------------------------------------------------------------
# Flag helpers
# --------------------------------------------------------------------------------------
def _dedupe(flags: list[ValidityFlag]) -> tuple[ValidityFlag, ...]:
    seen: set[tuple[Any, ...]] = set()
    out: list[ValidityFlag] = []
    for f in flags:
        key = (f.correlation, f.variable, f.value, f.valid_range, f.flag)
        if key not in seen:
            seen.add(key)
            out.append(f)
    return tuple(out)


def _coolant_level_flags(cdef: _CoolantDef, temp_K: float, pressure_Pa: float) -> list[ValidityFlag]:
    flags: list[ValidityFlag] = []
    (t_lo, t_hi), (p_lo, p_hi) = _catalog_ranges(cdef)
    label = f"{cdef.approved_record} ({cdef.catalog_file} catalog range)"
    if not (t_lo <= temp_K <= t_hi):
        flags.append(ValidityFlag(label, "temperature_K", float(temp_K), (t_lo, t_hi)))
    if not (p_lo <= pressure_Pa <= p_hi):
        flags.append(ValidityFlag(label, "pressure_Pa", float(pressure_Pa), (p_lo, p_hi)))
    return flags


def _phase_bound_flags(cdef: _CoolantDef, temp_K: float) -> list[ValidityFlag]:
    """Freezing (below cited melting point) and boiling (above cited boiling point) flags."""
    flags: list[ValidityFlag] = []
    tp = _catalog_record(cdef.catalog_file).get("thermophysical_properties", {})
    melt = tp.get("melting_point_K")
    if isinstance(melt, dict) and temp_K < float(melt["value"]):
        flags.append(
            ValidityFlag(
                f"{cdef.coolant_id} freezing bound ({melt.get('source_citation', '')}; {melt.get('source_page_or_table', '')})",
                "temperature_K (below cited melting point)",
                float(temp_K),
                f"T >= {float(melt['value'])} K (cited melting point)",
            )
        )
    boil = tp.get("boiling_point_K")
    if isinstance(boil, dict) and temp_K > float(boil["value"]):
        flags.append(
            ValidityFlag(
                f"{cdef.coolant_id} boiling bound ({boil.get('source_citation', '')}; {boil.get('source_page_or_table', '')})",
                "temperature_K (above cited normal boiling point)",
                float(temp_K),
                f"T <= {float(boil['value'])} K (cited normal boiling point)",
            )
        )
    return flags


def _domain_flag(correlation: str, variable: str, value: float, reason: str) -> ValidityFlag:
    return ValidityFlag(correlation, variable, float(value), f"backend domain: {reason}")


def _check_inputs(temp_K: float, pressure_Pa: float) -> None:
    if not (math.isfinite(temp_K) and math.isfinite(pressure_Pa)):
        raise ValueError("temp_K and pressure_Pa must be finite")
    if temp_K <= 0.0:
        raise ValueError(f"temp_K must be positive, got {temp_K}")
    if pressure_Pa <= 0.0:
        raise ValueError(f"pressure_Pa must be positive, got {pressure_Pa}")


# --------------------------------------------------------------------------------------
# CoolProp backend helpers
# --------------------------------------------------------------------------------------
_COOLPROP_KEYS = {"rho": "D", "h": "H", "cp": "C", "k": "L", "mu": "V"}


def _cp_call(
    backend: str, out: str, n1: str, v1: float, n2: str | None = None, v2: float | None = None
) -> tuple[float | None, str]:
    try:
        if n2 is None or v2 is None:
            val = float(PropsSI(out, n1, v1, backend))
        else:
            val = float(PropsSI(out, n1, v1, n2, v2, backend))
    except (ValueError, RuntimeError) as exc:
        return None, f"{type(exc).__name__}: {str(exc).splitlines()[0][:220]}"
    if not math.isfinite(val):
        return None, "backend returned a non-finite value"
    return val, ""


@cache
def _backend_limits(backend: str) -> dict[str, float]:
    name = backend.split("::")[-1]
    kind = backend.split("::")[0] if "::" in backend else "HEOS"
    st = AbstractState(kind, name)
    return {
        "T_min": float(st.Tmin()),
        "T_max": float(st.Tmax()),
        "p_max": float(st.pmax()),
        "T_crit": float(st.T_critical()),
        "p_crit": float(st.p_critical()),
        "T_triple": float(st.Ttriple()),
    }


def _phase_name(backend: str, temp_K: float, pressure_Pa: float) -> str | None:
    try:
        phase = str(PhaseSI("T", temp_K, "P", pressure_Pa, backend))
    except (ValueError, RuntimeError):
        return None
    if phase.startswith("unknown"):
        return None
    return phase


def _h2o_backends() -> tuple[str, ...]:
    return (H2O_PRIMARY_BACKEND, H2O_CROSS_CHECK_BACKEND)


def _coolprop_property(
    name: str,
    backends: tuple[str, ...],
    temp_K: float,
    pressure_Pa: float,
    base_flags: list[ValidityFlag],
) -> CoolantPropertyValue:
    notes: list[str] = []
    errors: list[str] = []
    for backend in backends:
        val, err = _cp_call(backend, _COOLPROP_KEYS[name], "T", temp_K, "P", pressure_Pa)
        if val is not None:
            if backend != backends[0]:
                notes.append(f"{backends[0]} could not evaluate {name} here; fallback backend {backend} used")
            flags = tuple(base_flags)
            return CoolantPropertyValue(
                name, val, PROPERTY_UNITS[name], backend, bool(flags), flags, not flags, tuple(notes)
            )
        errors.append(f"{backend}: {err}")
    flags = list(base_flags)
    flags.append(
        _domain_flag(
            " / ".join(backends),
            f"{name} at (temperature_K, pressure_Pa)",
            temp_K,
            "; ".join(errors) + f"; pressure_Pa = {pressure_Pa}",
        )
    )
    return CoolantPropertyValue(
        name, None, PROPERTY_UNITS[name], backends[0], True, tuple(flags), False, tuple(errors)
    )


def _prandtl(props: Mapping[str, CoolantPropertyValue], backend: str) -> CoolantPropertyValue:
    cp, mu, k = props["cp"], props["mu"], props["k"]
    flags = _dedupe(list(cp.flags) + list(mu.flags) + list(k.flags))
    if cp.value is None or mu.value is None or k.value is None or k.value == 0.0:
        return CoolantPropertyValue(
            "Pr", None, PROPERTY_UNITS["Pr"], backend, True, flags,
            False, ("Pr requires cp, mu and k; at least one is unavailable",),
        )
    pr = cp.value * mu.value / k.value
    usable = cp.usable_for_final_margins and mu.usable_for_final_margins and k.usable_for_final_margins
    return CoolantPropertyValue("Pr", pr, PROPERTY_UNITS["Pr"], backend, bool(flags), flags, usable and not flags)


def _sat_call_backends(cid: str) -> tuple[str, ...]:
    if cid == "H2O":
        return _h2o_backends()
    if cid == "D2O":
        return ("HeavyWater",)
    raise SaturationNotApplicableError(
        f"saturation properties are provided for H2O and D2O only; {cid} has no approved saturation model in M4-T04"
    )


def _t_sat(backends: tuple[str, ...], pressure_Pa: float) -> float | None:
    for backend in backends:
        val, _ = _cp_call(backend, "T", "P", pressure_Pa, "Q", 0)
        if val is not None:
            return val
    return None


def _coolprop_state(cdef: _CoolantDef, temp_K: float, pressure_Pa: float) -> CoolantState:
    backends = _h2o_backends() if cdef.coolant_id == "H2O" else (cdef.coolprop_backend,)
    base = _coolant_level_flags(cdef, temp_K, pressure_Pa)
    notes: list[str] = []
    phase = _phase_name(backends[0], temp_K, pressure_Pa)
    if phase is None and len(backends) > 1:
        phase = _phase_name(backends[1], temp_K, pressure_Pa)
        if phase is not None:
            notes.append(f"phase from fallback backend {backends[1]}")
    two_phase = False
    limits = _backend_limits(backends[-1])
    info: dict[str, Any] = {}
    if cdef.coolant_id in ("H2O", "D2O", "CO2") and pressure_Pa < limits["p_crit"]:
        t_sat = _t_sat(backends, pressure_Pa)
        if t_sat is not None:
            info["T_sat_at_P_K"] = t_sat
            if abs(temp_K - t_sat) <= 1.0e-6 * t_sat or phase == "twophase":
                two_phase = True
            elif cdef.coolant_id in ("H2O", "D2O"):
                info["subcooled_liquid"] = bool(temp_K < t_sat and phase == "liquid")
    if two_phase:
        base = base + [
            ValidityFlag(
                " / ".join(backends),
                "temperature_K (two-phase saturation state at (T, P))",
                float(temp_K),
                TWO_PHASE_AT_TP + "; use saturation_properties for saturated liquid and vapor values",
            )
        ]
    props: dict[str, CoolantPropertyValue] = {}
    for name in ("rho", "k", "cp", "mu", "h"):
        if two_phase:
            props[name] = CoolantPropertyValue(
                name, None, PROPERTY_UNITS[name], backends[0], True, tuple(base), False,
                ("single-phase (T, P) properties are undefined for a two-phase saturation state",),
            )
        else:
            props[name] = _coolprop_property(name, backends, temp_K, pressure_Pa, base)
    pr_backend = backends[0]
    component_backends = {props[n].backend for n in ("cp", "mu", "k")}
    if len(component_backends) == 1:
        pr_backend = component_backends.pop()
    elif backends[0] not in component_backends and component_backends:
        pr_backend = " + ".join(sorted(component_backends))
    props["Pr"] = _prandtl(props, pr_backend)
    all_flags = _dedupe([f for p in props.values() for f in p.flags])
    usable = all(p.usable_for_final_margins for p in props.values()) and not all_flags
    if cdef.coolant_id == "CO2":
        info.update(_co2_near_critical_info(temp_K, pressure_Pa))
    return CoolantState(
        coolant_id=cdef.coolant_id,
        temp_K=float(temp_K),
        pressure_Pa=float(pressure_Pa),
        properties=props,
        property_backends={n: p.backend for n, p in props.items()},
        backend=backends[0],
        phase="two_phase" if two_phase else phase,
        out_of_validity_range=bool(all_flags),
        flags=all_flags,
        usable_for_final_margins=usable,
        notes=tuple(notes),
        info=info,
    )


def _co2_near_critical_info(temp_K: float, pressure_Pa: float) -> dict[str, Any]:
    rec = _approved_record(CO2_NEAR_CRITICAL_RECORD)
    params = rec["parameters"]
    p_c = _backend_limits("CarbonDioxide")["p_crit"]
    p_lo = float(params["P_c_fraction_lower"]) * p_c
    p_hi = float(params["P_c_fraction_upper"]) * p_c
    half_width = float(params["pseudocritical_temperature_half_width_K"])
    info: dict[str, Any] = {
        "near_critical_band_record": CO2_NEAR_CRITICAL_RECORD,
        "near_critical_band_pressure_Pa": (p_lo, p_hi),
        "near_critical_band_half_width_K": half_width,
        "in_near_critical_pressure_band": bool(p_lo <= pressure_Pa <= p_hi),
    }
    if not info["in_near_critical_pressure_band"]:
        info["pseudocritical_temperature_K"] = None
        info["in_near_critical_band"] = False
        return info
    t_pc = _pseudocritical_temperature_K(pressure_Pa)
    info["pseudocritical_temperature_K"] = t_pc
    info["pseudocritical_definition"] = (
        "temperature of maximum cp at the given pressure, located by golden-section search on CoolProp CarbonDioxide cp(T, P)"
    )
    info["in_near_critical_band"] = bool(t_pc is not None and abs(temp_K - t_pc) <= half_width)
    info["near_critical_band_note"] = (
        "informational for M4-T07: constant-property Gnielinski is flagged inside this band; "
        "CoolProp property values themselves are not flagged by this band"
    )
    return info


def _pseudocritical_temperature_K(pressure_Pa: float) -> float | None:
    t_c = _backend_limits("CarbonDioxide")["T_crit"]
    a, b = t_c, t_c + 150.0
    gr = (math.sqrt(5.0) - 1.0) / 2.0

    def cp_at(t: float) -> float | None:
        return _cp_call("CarbonDioxide", "C", "T", t, "P", pressure_Pa)[0]

    c = b - gr * (b - a)
    d = a + gr * (b - a)
    fc, fd = cp_at(c), cp_at(d)
    if fc is None or fd is None:
        return None
    for _ in range(200):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - gr * (b - a)
            fc = cp_at(c)
            if fc is None:
                return None
        else:
            a, c, fc = c, d, fd
            d = a + gr * (b - a)
            fd = cp_at(d)
            if fd is None:
                return None
        if b - a < 1.0e-6:
            break
    return 0.5 * (a + b)


# --------------------------------------------------------------------------------------
# Correlation-based coolants (liquid metals and molten salts)
# --------------------------------------------------------------------------------------
CAL_TO_J = 4.184  # thermochemical calorie, same unit conversion as the M4-T02 registry


def enthalpy_reference_temperature_K(coolant_id: str) -> float:
    """Documented T_ref for h(T) - h(T_ref): 398.0 K for LBE (M4-T02), cited melting point otherwise."""
    cid = resolve_coolant_id(coolant_id)
    cdef = _COOLANTS[cid]
    if cdef.kind != "correlation":
        raise ValueError(f"{cid} enthalpy comes from CoolProp and uses the CoolProp reference state")
    if cid == "LBE":
        return 398.0
    melt = _catalog_record(cdef.catalog_file)["thermophysical_properties"]["melting_point_K"]
    return float(melt["value"])


def _h_sodium(t: float, tr: float) -> float:
    # cp = 1000*(1.6582 - 2*4.2395e-4*T + 3*1.4847e-7*T^2 - 2992.6/T^2) (registry sodium_anl_re_95_2_cp)
    return 1000.0 * (
        1.6582 * (t - tr)
        - 4.2395e-4 * (t**2 - tr**2)
        + 1.4847e-7 * (t**3 - tr**3)
        + 2992.6 * (1.0 / t - 1.0 / tr)
    )


def _h_lead(t: float, tr: float) -> float:
    # cp = 176.2 - 4.923e-2*T + 1.544e-5*T^2 - 1.524e6/T^2 (registry lead_oecd_nea_2015_cp)
    return (
        176.2 * (t - tr)
        - 0.5 * 4.923e-2 * (t**2 - tr**2)
        + (1.544e-5 / 3.0) * (t**3 - tr**3)
        + 1.524e6 * (1.0 / t - 1.0 / tr)
    )


def _h_lbe(t: float, tr: float) -> float:
    # cp = 164.8 - 3.94e-2*T + 1.25e-5*T^2 - 4.56e5/T^2 (registry lbe_cp_J_kgK); same terms as lbe_oecd_nea_2015_state
    return (
        164.8 * (t - tr)
        - 0.5 * 3.94e-2 * (t**2 - tr**2)
        + (1.25e-5 / 3.0) * (t**3 - tr**3)
        + 4.56e5 * (1.0 / t - 1.0 / tr)
    )


def _h_nak78(t: float, tr: float) -> float:
    # cp = 4184*(0.2320 - 8.82e-5*tC + 8.2e-8*tC^2), tC = T - 273.15 (registry nak78_foust_1972_cp)
    c, r = t - 273.15, tr - 273.15
    return CAL_TO_J * 1000.0 * (
        0.2320 * (t - tr) - 0.5 * 8.82e-5 * (c**2 - r**2) + (8.2e-8 / 3.0) * (c**3 - r**3)
    )


def _h_flibe(t: float, tr: float) -> float:
    # cp = 0.577 cal/(g*degC), cited temperature-independent (registry flibe_ornl_2006_cp)
    return 0.577 * CAL_TO_J * 1000.0 * (t - tr)


def _h_flinak(t: float, tr: float) -> float:
    # cp = 4184*(0.2333 + 2.54e-4*T) (registry flinak_ornl_2006_cp)
    return CAL_TO_J * 1000.0 * (0.2333 * (t - tr) + 0.5 * 2.54e-4 * (t**2 - tr**2))


_ENTHALPY_INTEGRALS: dict[str, Callable[[float, float], float]] = {
    "Na": _h_sodium,
    "Pb": _h_lead,
    "LBE": _h_lbe,
    "NaK-78": _h_nak78,
    "FLiBe": _h_flibe,
    "FLiNaK": _h_flinak,
}


def _lbe_uses_m4_t02_state(cid: str, temp_K: float) -> bool:
    return cid == "LBE" and 400.0 <= temp_K <= 1100.0


def liquid_metal_or_salt_enthalpy_J_kg(coolant_id: str, temp_K: float) -> float:
    """h(T) - h(T_ref) as the analytic integral of the registered cited cp(T)."""
    cid = resolve_coolant_id(coolant_id)
    if cid not in _ENTHALPY_INTEGRALS:
        raise ValueError(f"{cid} enthalpy comes from CoolProp")
    if _lbe_uses_m4_t02_state(cid, temp_K):
        return float(lbe_oecd_nea_2015_state(temp_K).enthalpy_J_kg)
    return _ENTHALPY_INTEGRALS[cid](float(temp_K), enthalpy_reference_temperature_K(cid))


def _registry_property(
    name: str, model_id: str, temp_K: float, pressure_Pa: float
) -> tuple[CoolantPropertyValue, tuple[str, ...]]:
    ev = evaluate_thermophysical_model(model_id, float(temp_K), pressure_Pa / 1.0e6)
    flags: tuple[ValidityFlag, ...] = ev.flags
    if ev.value is None and not flags:
        flags = (_domain_flag(model_id, f"{name} at temperature_K", temp_K, "; ".join(ev.notes) or "undefined"),)
    usable = ev.usable_for_final_margins and ev.value is not None and not flags
    return (
        CoolantPropertyValue(
            name, ev.value, PROPERTY_UNITS[name], model_id, bool(flags), flags, usable, tuple(ev.notes)
        ),
        tuple(ev.tags),
    )


def _density_property(
    cdef: _CoolantDef, temp_K: float, pressure_Pa: float, base_flags: list[ValidityFlag]
) -> CoolantPropertyValue:
    reg = CORRELATION_REGISTRY[cdef.density_correlation]
    flags = list(base_flags)
    notes: list[str] = []
    value: float | None
    try:
        if cdef.coolant_id == "Na" and temp_K >= 2503.7:
            # density.py guards tau = 1 - T/T_c with max(..., 1e-9); that guard is a clamp, so refuse.
            raise ValueError("sodium density correlation undefined at or above its critical temperature 2503.7 K")
        value = float(reg.evaluator(float(temp_K), pressure_Pa / 1.0e6)) * 1000.0
        if not math.isfinite(value) or value <= 0.0:
            value = None
            notes.append("cited density correlation returned a non-physical value")
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        value = None
        notes.append(f"cited density correlation could not be evaluated: {type(exc).__name__}: {exc}")
    if value is None and not flags:
        flags.append(_domain_flag(cdef.density_correlation, "rho at temperature_K", temp_K, "; ".join(notes)))
    return CoolantPropertyValue(
        "rho", value, PROPERTY_UNITS["rho"], cdef.density_correlation, bool(flags), tuple(flags),
        value is not None and not flags, tuple(notes),
    )


def _with_base(pv: CoolantPropertyValue, base: list[ValidityFlag]) -> CoolantPropertyValue:
    merged = _dedupe(list(base) + list(pv.flags))
    return CoolantPropertyValue(
        pv.name, pv.value, pv.unit, pv.backend, bool(merged), merged,
        pv.value is not None and not merged, pv.notes,
    )


def _correlation_state(cdef: _CoolantDef, temp_K: float, pressure_Pa: float) -> CoolantState:
    base = _coolant_level_flags(cdef, temp_K, pressure_Pa) + _phase_bound_flags(cdef, temp_K)
    props: dict[str, CoolantPropertyValue] = {}
    tags: list[str] = []
    props["rho"] = _density_property(cdef, temp_K, pressure_Pa, base)
    for name, model_id in (("k", cdef.k_model), ("cp", cdef.cp_model), ("mu", cdef.mu_model)):
        pv, ptags = _registry_property(name, model_id, temp_K, pressure_Pa)
        props[name] = _with_base(pv, base)
        tags.extend(t for t in ptags if t not in tags)
    cp_prop = props["cp"]
    h_flags = list(_dedupe(list(base) + list(cp_prop.flags)))
    h_notes: list[str] = []
    h_val: float | None
    try:
        h_val = liquid_metal_or_salt_enthalpy_J_kg(cdef.coolant_id, temp_K)
        if not math.isfinite(h_val):
            h_val = None
    except (ValueError, ArithmeticError) as exc:
        h_val = None
        h_notes.append(f"enthalpy integral could not be evaluated: {type(exc).__name__}: {exc}")
    if h_val is None and not h_flags:
        h_flags.append(_domain_flag(cp_prop.backend, "h at temperature_K", temp_K, "; ".join(h_notes)))
    tr = enthalpy_reference_temperature_K(cdef.coolant_id)
    h_backend = (
        "physics.materials.thermophysical.lbe_oecd_nea_2015_state"
        if _lbe_uses_m4_t02_state(cdef.coolant_id, temp_K)
        else f"analytic integral of {cdef.cp_model}"
    )
    h_notes.append(f"h(T) - h(T_ref) with T_ref = {tr} K")
    props["h"] = CoolantPropertyValue(
        "h", h_val, PROPERTY_UNITS["h"], h_backend, bool(h_flags), tuple(h_flags),
        h_val is not None and not h_flags, tuple(h_notes),
    )
    props["Pr"] = _prandtl(props, cdef.approved_record)
    all_flags = _dedupe([f for p in props.values() for f in p.flags])
    usable = all(p.usable_for_final_margins for p in props.values()) and not all_flags
    melt = _catalog_record(cdef.catalog_file)["thermophysical_properties"].get("melting_point_K", {})
    phase = "liquid"
    if isinstance(melt, dict) and temp_K < float(melt["value"]):
        phase = "below_melting_point"
    info = {
        "enthalpy_reference_T_K": tr,
        "pressure_dependence": "liquid density and transport correlations are functions of T only, as in the cited sources",
    }
    return CoolantState(
        coolant_id=cdef.coolant_id,
        temp_K=float(temp_K),
        pressure_Pa=float(pressure_Pa),
        properties=props,
        property_backends={n: p.backend for n, p in props.items()},
        backend=cdef.approved_record,
        phase=phase,
        out_of_validity_range=bool(all_flags),
        flags=all_flags,
        usable_for_final_margins=usable,
        tags=tuple(tags),
        info=info,
    )


# --------------------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------------------
def evaluate_coolant_state(coolant_id: str, temp_K: float, pressure_Pa: float) -> CoolantState:
    """Evaluate rho, k, cp, mu, h and Pr of a coolant at (T [K], P [Pa])."""
    cid = resolve_coolant_id(coolant_id)
    temp_K = float(temp_K)
    pressure_Pa = float(pressure_Pa)
    _check_inputs(temp_K, pressure_Pa)
    cdef = _COOLANTS[cid]
    if cdef.kind == "coolprop":
        return _coolprop_state(cdef, temp_K, pressure_Pa)
    return _correlation_state(cdef, temp_K, pressure_Pa)


def coolant_property(coolant_id: str, name: str, temp_K: float, pressure_Pa: float) -> CoolantPropertyValue:
    """Evaluate one property ('rho', 'k', 'cp', 'mu', 'h' or 'Pr')."""
    if name not in STATE_PROPERTIES:
        raise ValueError(f"unknown property {name!r}; expected one of {STATE_PROPERTIES}")
    return evaluate_coolant_state(coolant_id, temp_K, pressure_Pa).properties[name]


# --------------------------------------------------------------------------------------
# Saturation properties (H2O, D2O)
# --------------------------------------------------------------------------------------
_SAT_KEYS: dict[str, tuple[str, int]] = {
    "h_f": ("H", 0), "h_g": ("H", 1),
    "rho_f": ("D", 0), "rho_g": ("D", 1),
    "mu_f": ("V", 0), "mu_g": ("V", 1),
    "k_f": ("L", 0), "k_g": ("L", 1),
    "cp_f": ("C", 0), "cp_g": ("C", 1),
    "sigma": ("I", 0),
}


def _sat_property(
    name: str,
    backends: tuple[str, ...],
    out: str,
    n1: str,
    v1: float,
    q: int | None,
    base_flags: list[ValidityFlag],
) -> CoolantPropertyValue:
    errors: list[str] = []
    notes: list[str] = []
    for backend in backends:
        if q is None:
            val, err = _cp_call(backend, out, n1, v1)
        else:
            val, err = _cp_call(backend, out, n1, v1, "Q", float(q))
        if val is None:
            errors.append(f"{backend}: {err}")
            continue
        if backend != backends[0]:
            notes.append(f"{backends[0]} could not evaluate {name} here; fallback backend {backend} used")
        flags = tuple(base_flags)
        return CoolantPropertyValue(
            name, val, SATURATION_UNITS[name], backend, bool(flags), flags, not flags, tuple(notes)
        )
    flags = list(base_flags)
    flags.append(_domain_flag(" / ".join(backends), f"{name} at {n1}", v1, "; ".join(errors)))
    return CoolantPropertyValue(
        name, None, SATURATION_UNITS[name], backends[0], True, tuple(flags), False, tuple(errors)
    )


def saturation_properties(coolant_id: str, pressure_Pa: float) -> SaturationState:
    """Saturation properties of H2O or D2O at pressure P [Pa]."""
    cid = resolve_coolant_id(coolant_id)
    backends = _sat_call_backends(cid)
    pressure_Pa = float(pressure_Pa)
    if not math.isfinite(pressure_Pa) or pressure_Pa <= 0.0:
        raise ValueError(f"pressure_Pa must be positive and finite, got {pressure_Pa}")
    cdef = _COOLANTS[cid]
    (_, _), (p_lo, p_hi) = _catalog_ranges(cdef)
    base: list[ValidityFlag] = []
    label = f"{cdef.approved_record} ({cdef.catalog_file} catalog range)"
    if not (p_lo <= pressure_Pa <= p_hi):
        base.append(ValidityFlag(label, "pressure_Pa", pressure_Pa, (p_lo, p_hi)))
    props: dict[str, CoolantPropertyValue] = {}
    props["T_sat"] = _sat_property("T_sat", backends, "T", "P", pressure_Pa, 0, base)
    for name, (key, q) in _SAT_KEYS.items():
        props[name] = _sat_property(name, backends, key, "P", pressure_Pa, q, base)
    hf, hg = props["h_f"], props["h_g"]
    hfg_flags = _dedupe(list(hf.flags) + list(hg.flags))
    if hf.value is None or hg.value is None:
        props["h_fg"] = CoolantPropertyValue(
            "h_fg", None, "J/kg", hf.backend, True, hfg_flags, False, ("h_fg requires h_f and h_g",)
        )
    else:
        props["h_fg"] = CoolantPropertyValue(
            "h_fg", hg.value - hf.value, "J/kg", hf.backend, bool(hfg_flags), hfg_flags, not hfg_flags
        )
    t_sat = props["T_sat"].value
    if t_sat is None:
        props["P_sat"] = CoolantPropertyValue(
            "P_sat", None, "Pa", backends[0], True, props["T_sat"].flags, False, ("P_sat(T_sat) requires T_sat",)
        )
    else:
        props["P_sat"] = _sat_property("P_sat", backends, "P", "T", t_sat, 0, base)
    order = ("T_sat", "P_sat", "h_f", "h_g", "h_fg", "rho_f", "rho_g", "mu_f", "mu_g", "k_f", "k_g",
             "cp_f", "cp_g", "sigma")
    props = {n: props[n] for n in order}
    all_flags = _dedupe([f for p in props.values() for f in p.flags])
    usable = all(p.usable_for_final_margins for p in props.values()) and not all_flags
    return SaturationState(
        coolant_id=cid,
        pressure_Pa=pressure_Pa,
        properties=props,
        property_backends={n: p.backend for n, p in props.items()},
        backend=backends[0],
        out_of_validity_range=bool(all_flags),
        flags=all_flags,
        usable_for_final_margins=usable,
    )


def saturation_pressure_Pa(coolant_id: str, temp_K: float) -> CoolantPropertyValue:
    """P_sat(T) [Pa] for H2O or D2O."""
    cid = resolve_coolant_id(coolant_id)
    backends = _sat_call_backends(cid)
    temp_K = float(temp_K)
    if not math.isfinite(temp_K) or temp_K <= 0.0:
        raise ValueError(f"temp_K must be positive and finite, got {temp_K}")
    cdef = _COOLANTS[cid]
    (t_lo, t_hi), _ = _catalog_ranges(cdef)
    base: list[ValidityFlag] = []
    if not (t_lo <= temp_K <= t_hi):
        base.append(
            ValidityFlag(
                f"{cdef.approved_record} ({cdef.catalog_file} catalog range)", "temperature_K", temp_K, (t_lo, t_hi)
            )
        )
    return _sat_property("P_sat", backends, "P", "T", temp_K, 0, base)


def saturation_temperature_K(coolant_id: str, pressure_Pa: float) -> CoolantPropertyValue:
    """T_sat(P) [K] for H2O or D2O."""
    return saturation_properties(coolant_id, pressure_Pa).properties["T_sat"]


# --------------------------------------------------------------------------------------
# Water backend cross-check
# --------------------------------------------------------------------------------------
def water_backend_cross_check(temp_K: float, pressure_Pa: float) -> dict[str, Any]:
    """Compare IF97::Water and Water (IAPWS-95) H2O properties at (T, P)."""
    temp_K = float(temp_K)
    pressure_Pa = float(pressure_Pa)
    _check_inputs(temp_K, pressure_Pa)
    out: dict[str, Any] = {"temp_K": temp_K, "pressure_Pa": pressure_Pa, "properties": {}}
    for name, key in _COOLPROP_KEYS.items():
        a, ea = _cp_call(H2O_PRIMARY_BACKEND, key, "T", temp_K, "P", pressure_Pa)
        b, eb = _cp_call(H2O_CROSS_CHECK_BACKEND, key, "T", temp_K, "P", pressure_Pa)
        rel = None if a is None or b is None or b == 0.0 else (a - b) / abs(b)
        out["properties"][name] = {
            H2O_PRIMARY_BACKEND: a,
            H2O_CROSS_CHECK_BACKEND: b,
            "relative_difference": rel,
            "errors": [e for e in (ea, eb) if e],
        }
    return out


def water_saturation_backend_cross_check(pressure_Pa: float) -> dict[str, Any]:
    """Compare IF97::Water and Water (IAPWS-95) H2O saturation properties at P [Pa]."""
    pressure_Pa = float(pressure_Pa)
    out: dict[str, Any] = {"pressure_Pa": pressure_Pa, "properties": {}}
    items: dict[str, tuple[str, int]] = {"T_sat": ("T", 0), **_SAT_KEYS}
    for name, (key, q) in items.items():
        vals: dict[str, float | None] = {}
        for backend in _h2o_backends():
            vals[backend], _ = _cp_call(backend, key, "P", pressure_Pa, "Q", float(q))
        a, b = vals[H2O_PRIMARY_BACKEND], vals[H2O_CROSS_CHECK_BACKEND]
        rel = None if a is None or b is None or b == 0.0 else (a - b) / abs(b)
        out["properties"][name] = {**vals, "relative_difference": rel}
    return out


# --------------------------------------------------------------------------------------
# Inverse T(h, P)
# --------------------------------------------------------------------------------------
_INVERSE_T_TOL_K = 1.0e-9
_INVERSE_MAX_ITER = 300


def _bisect_root(f: Callable[[float], float | None], lo: float, hi: float) -> float | None:
    flo, fhi = f(lo), f(hi)
    if flo is None or fhi is None:
        return None
    if flo == 0.0:
        return lo
    if fhi == 0.0:
        return hi
    if flo * fhi > 0.0:
        return None
    for _ in range(_INVERSE_MAX_ITER):
        mid = 0.5 * (lo + hi)
        fm = f(mid)
        if fm is None:
            return None
        if fm == 0.0 or (hi - lo) < _INVERSE_T_TOL_K:
            return mid
        if flo * fm < 0.0:
            hi = mid
        else:
            lo, flo = mid, fm
    return 0.5 * (lo + hi)


def _defined_bound(
    h_of: Callable[[float], float | None], inner: float, outer: float
) -> float | None:
    """Outermost T between a defined ``inner`` and ``outer`` at which h(T, P) is defined."""
    if h_of(outer) is not None:
        return outer
    if h_of(inner) is None:
        return None
    a, b = inner, outer  # a on the defined side, b on the undefined side
    for _ in range(200):
        m = 0.5 * (a + b)
        if h_of(m) is None:
            b = m
        else:
            a = m
        if abs(b - a) < 1.0e-6:
            break
    return a


def _coolprop_inverse(
    cdef: _CoolantDef, h: float, pressure_Pa: float
) -> tuple[float | None, str | None, str, list[str]]:
    backends = _h2o_backends() if cdef.coolant_id == "H2O" else (cdef.coolprop_backend,)
    notes: list[str] = []
    for backend in backends:
        lim = _backend_limits(backend)

        def h_of(t: float, _b: str = backend) -> float | None:
            return _cp_call(_b, "H", "T", t, "P", pressure_Pa)[0]

        def resid(t: float) -> float | None:
            v = h_of(t)
            return None if v is None else v - h

        anchor = None
        for frac in (0.5, 0.25, 0.75, 0.1, 0.9, 0.05, 0.95):
            cand = lim["T_min"] + frac * (lim["T_max"] - lim["T_min"])
            if h_of(cand) is not None:
                anchor = cand
                break
        if anchor is None:
            continue
        t_lo = _defined_bound(h_of, anchor, lim["T_min"])
        t_hi = _defined_bound(h_of, anchor, lim["T_max"])
        if t_lo is None or t_hi is None:
            continue
        segments: list[tuple[float, float, str]] = []
        if pressure_Pa < lim["p_crit"]:
            t_sat, _ = _cp_call(backend, "T", "P", pressure_Pa, "Q", 0)
            if t_sat is not None and t_lo < t_sat < t_hi:
                hf, _ = _cp_call(backend, "H", "P", pressure_Pa, "Q", 0)
                hg, _ = _cp_call(backend, "H", "P", pressure_Pa, "Q", 1)
                if hf is not None and hg is not None and hf <= h <= hg:
                    if backend != backends[0]:
                        notes.append(f"{backends[0]} inversion fallback backend {backend} used")
                    notes.append(
                        "enthalpy lies between h_f and h_g at this pressure; T = T_sat(P) and quality is not determined by (h, P)"
                    )
                    return t_sat, "two_phase", backend, notes
                left = _defined_bound(h_of, t_lo, t_sat)
                right = _defined_bound(h_of, t_hi, t_sat)
                if left is not None and left > t_lo:
                    segments.append((t_lo, left, "liquid"))
                if right is not None and right < t_hi:
                    segments.append((right, t_hi, "gas"))
        if not segments:
            segments = [(t_lo, t_hi, "single_phase")]
        for a, b, label in segments:
            root = _bisect_root(resid, a, b)
            if root is not None:
                if backend != backends[0]:
                    notes.append(f"{backends[0]} inversion fallback backend {backend} used")
                phase = _phase_name(backend, root, pressure_Pa)
                return root, phase or label, backend, notes
    notes.append("no temperature in the backend domain reproduces the requested enthalpy at this pressure")
    return None, None, backends[0], notes


# Lower bracket for liquid-metal/salt inversion: above the temperatures where the cited
# cp(T) expressions (which contain -1/T^2 terms) become negative, so h(T) is monotonic.
_CORRELATION_INVERSE_MIN_T_K = 150.0
_CORRELATION_INVERSE_MAX_T_K = 6000.0


def _correlation_inverse(
    cdef: _CoolantDef, h: float, pressure_Pa: float
) -> tuple[float | None, str | None, str, list[str]]:
    del pressure_Pa
    fn = _ENTHALPY_INTEGRALS[cdef.coolant_id]
    tr = enthalpy_reference_temperature_K(cdef.coolant_id)

    def resid(t: float) -> float | None:
        try:
            return fn(t, tr) - h
        except (ValueError, ArithmeticError):
            return None

    root = _bisect_root(resid, _CORRELATION_INVERSE_MIN_T_K, _CORRELATION_INVERSE_MAX_T_K)
    notes = [f"h referenced to T_ref = {tr} K, consistent with evaluate_coolant_state"]
    if root is None:
        notes.append(
            f"no temperature in [{_CORRELATION_INVERSE_MIN_T_K}, {_CORRELATION_INVERSE_MAX_T_K}] K reproduces the requested enthalpy"
        )
        return None, None, cdef.approved_record, notes
    return root, None, cdef.approved_record, notes


def T_from_h(coolant_id: str, h_J_kg: float, pressure_Pa: float) -> TemperatureFromEnthalpy:
    """Inverse temperature T(h, P) for axial enthalpy integration (M4-T05..M4-T08)."""
    cid = resolve_coolant_id(coolant_id)
    h_J_kg = float(h_J_kg)
    pressure_Pa = float(pressure_Pa)
    if not math.isfinite(h_J_kg):
        raise ValueError("h_J_kg must be finite")
    if not math.isfinite(pressure_Pa) or pressure_Pa <= 0.0:
        raise ValueError(f"pressure_Pa must be positive and finite, got {pressure_Pa}")
    cdef = _COOLANTS[cid]
    flags: list[ValidityFlag] = []
    (_, _), (p_lo, p_hi) = _catalog_ranges(cdef)
    if not (p_lo <= pressure_Pa <= p_hi):
        flags.append(
            ValidityFlag(
                f"{cdef.approved_record} ({cdef.catalog_file} catalog range)", "pressure_Pa", pressure_Pa, (p_lo, p_hi)
            )
        )
    if cdef.kind == "coolprop":
        t, phase, backend, notes = _coolprop_inverse(cdef, h_J_kg, pressure_Pa)
    else:
        t, phase, backend, notes = _correlation_inverse(cdef, h_J_kg, pressure_Pa)
    if t is None:
        flags.append(
            _domain_flag(backend, "enthalpy_J_kg", h_J_kg, "; ".join(notes) + f"; pressure_Pa = {pressure_Pa}")
        )
        fl = _dedupe(flags)
        return TemperatureFromEnthalpy(cid, h_J_kg, pressure_Pa, None, None, backend, True, fl, False, tuple(notes))
    state = evaluate_coolant_state(cid, t, pressure_Pa)
    flags.extend(state.flags)
    if phase is None or phase != "two_phase":
        phase = state.phase if state.phase is not None else phase
    fl = _dedupe(flags)
    usable = not fl and state.usable_for_final_margins and phase != "two_phase"
    if phase == "two_phase":
        usable = False
        notes = tuple(notes) + ("two-phase (h, P) state: not a single-phase coolant state",)
    return TemperatureFromEnthalpy(cid, h_J_kg, pressure_Pa, t, phase, backend, bool(fl), fl, usable, tuple(notes))


__all__ = [
    "BLOCKED_COOLANTS",
    "CO2_NEAR_CRITICAL_RECORD",
    "H2O_CROSS_CHECK_BACKEND",
    "H2O_PRIMARY_BACKEND",
    "OUT_OF_VALIDITY_RANGE",
    "PROPERTY_UNITS",
    "SATURATION_UNITS",
    "STATE_PROPERTIES",
    "SUPPORTED_COOLANTS",
    "CoolantPropertyValue",
    "CoolantState",
    "SaturationNotApplicableError",
    "SaturationState",
    "SourceCoefficientsUnavailableError",
    "T_from_h",
    "TemperatureFromEnthalpy",
    "UnknownCoolantError",
    "ValidityFlag",
    "coolant_property",
    "coolant_validity_ranges",
    "enthalpy_reference_temperature_K",
    "evaluate_coolant_state",
    "liquid_metal_or_salt_enthalpy_J_kg",
    "resolve_coolant_id",
    "saturation_pressure_Pa",
    "saturation_properties",
    "saturation_temperature_K",
    "water_backend_cross_check",
    "water_saturation_backend_cross_check",
]
