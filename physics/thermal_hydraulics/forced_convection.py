"""Single-phase forced-convection heat transfer and axial channel solver for water and
heavy water channels and rod bundles (M4-T05).

Approved Nusselt correlations (data/thermal_hydraulics/approved_correlations.json):
- H1 laminar fully developed circular tube: Nu = 4.364 (uniform heat flux) or
  Nu = 3.658 (uniform wall temperature), Re <= 2300 (Kays, Crawford and Weigand,
  Convective Heat and Mass Transfer).
- H2 Gnielinski (1976), primary turbulent correlation:
    Nu = (f/8) (Re - 1000) Pr / [1 + 12.7 sqrt(f/8) (Pr^(2/3) - 1)]
    f = (0.790 ln Re - 1.64)^-2 (Petukhov)
  3000 <= Re <= 5e6, 0.5 <= Pr <= 2000. Gnielinski, V. (1976), Int. Chem. Eng.
  16(2):359-368.
- Transition 2300 < Re < 3000: linear blending between H1 at Re = 2300 and H2
  evaluated at Re = 3000 (approved record H2 transition_blending).
- H3 Dittus-Boelter (1930) cross-check: Nu = 0.023 Re^0.8 Pr^n, n = 0.4 heating,
  n = 0.33 cooling; Re >= 10^4, 0.6 <= Pr <= 160, L/D >= 10 (IAEA (2024) Section
  3.2.1.1, Eq. (49), lower Re bound corrected as approved).
- H4 Weisman (1959) rod-bundle multiplier: Nu_bundle = Nu_tube C / 0.023, with
  C = 0.042 (P/D) - 0.024 square (1.1 <= P/D <= 1.3) and C = 0.026 (P/D) - 0.006
  triangular (1.1 <= P/D <= 1.5). Weisman, J. (1959), Nucl. Sci. Eng. 6(1):78-79.
  Weisman correlated turbulent bundle data; applying the multiplier in laminar or
  transition flow is recorded as a note.

Axial channel solver: per axial cell h_out = h_in + Q_cell / m_dot with the M4-T03
mapped cell power, T_b from T_from_h (M4-T04), h_conv = Nu k / D_h, clad outer surface
T_co = T_b + q'' / h_conv, and clad inner surface from cylindrical conduction through
the clad with temperature-dependent k_clad(T) from the M4-T02 registry:
  q'' r_co ln(r_co / r_ci) = integral_{T_co}^{T_ci} k_clad(T) dT
solved by iteration on the clad temperature. Constant clad conductivity is never used
(NN-46). Bulk or clad-surface temperatures at or above T_sat(P) flag the end of the
single-phase assumption for M4-T08.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from scipy.integrate import quad

from physics.materials.thermophysical_registry import (
    SourceCoefficientsUnavailableError,
    ValidityFlag,
    evaluate_thermophysical_model,
)
from physics.thermal_hydraulics.coolant_properties import (
    T_from_h,
    evaluate_coolant_state,
    saturation_properties,
)
from physics.thermal_hydraulics.friction import (
    SQUARE,
    TRIANGULAR,
    ChannelPressureDrop,
    PressureDropSegment,
    bare_rod_bundle_friction_factor,
    channel_pressure_drop,
    churchill_friction_factor,
    elevation_pressure_drop_Pa,
    require_elevation_scale,
)
from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField

H1_ID = "H1-LAMINAR-TUBE"
H2_ID = "H2-GNIELINSKI-1976"
H3_ID = "H3-DITTUS-BOELTER-1930"
H4_ID = "H4-WEISMAN-1959-BUNDLE"
TRANSITION_ID = "H1-H2-TRANSITION-BLEND"

NU_LAMINAR_UNIFORM_HEAT_FLUX = 4.364
NU_LAMINAR_UNIFORM_WALL_TEMPERATURE = 3.658
LAMINAR_RE_MAX = 2300.0
TURBULENT_RE_MIN = 3000.0
GNIELINSKI_RE_MAX = 5.0e6
GNIELINSKI_PR_RANGE = (0.5, 2000.0)
DITTUS_BOELTER_RE_MIN = 1.0e4
DITTUS_BOELTER_PR_RANGE = (0.6, 160.0)
DITTUS_BOELTER_L_OVER_D_MIN = 10.0
WEISMAN = {
    SQUARE: {"slope": 0.042, "intercept": -0.024, "P_over_D_min": 1.1, "P_over_D_max": 1.3},
    TRIANGULAR: {"slope": 0.026, "intercept": -0.006, "P_over_D_min": 1.1, "P_over_D_max": 1.5},
}
WATER_COOLANTS = ("H2O", "D2O")

UNIFORM_HEAT_FLUX = "uniform_heat_flux"
UNIFORM_WALL_TEMPERATURE = "uniform_wall_temperature"


class ForcedConvectionInputError(ValueError):
    """Raised when forced-convection inputs are missing or physically invalid."""


def _pos(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise ForcedConvectionInputError(f"{name} must be positive and finite, got {value}")
    return value


def _flag_below(cid: str, var: str, value: float, lo: float, rng: Any) -> ValidityFlag | None:
    return ValidityFlag(cid, var, value, rng) if value < lo else None


def _flag_range(cid: str, var: str, value: float, lo: float, hi: float) -> ValidityFlag | None:
    if value < lo or value > hi:
        return ValidityFlag(cid, var, value, (lo, hi))
    return None


def _lattice(lattice_type: str) -> str:
    lt = str(lattice_type).lower()
    if lt in ("hexagonal", "hex"):
        lt = TRIANGULAR
    if lt not in (SQUARE, TRIANGULAR):
        raise ForcedConvectionInputError(
            f"lattice_type must be 'square' or 'triangular' (hexagonal), got {lattice_type!r}"
        )
    return lt


@dataclass(frozen=True)
class NusseltResult:
    """Nusselt number with the correlations used, regime and validity flags."""

    nusselt: float
    regime: str
    reynolds: float
    prandtl: float
    correlations: tuple[str, ...]
    tube_nusselt: float
    heat_transfer_coefficient_W_m2K: float | None = None
    bundle_multiplier: float | None = None
    dittus_boelter_nusselt: float | None = None
    dittus_boelter_flags: tuple[ValidityFlag, ...] = ()
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def out_of_validity_range(self) -> bool:
        return len(self.flags) > 0

    @property
    def usable_for_final_margins(self) -> bool:
        return not self.flags

    def as_dict(self) -> dict[str, Any]:
        return {
            "nusselt": self.nusselt,
            "regime": self.regime,
            "reynolds": self.reynolds,
            "prandtl": self.prandtl,
            "correlations": list(self.correlations),
            "tube_nusselt": self.tube_nusselt,
            "heat_transfer_coefficient_W_m2K": self.heat_transfer_coefficient_W_m2K,
            "bundle_multiplier": self.bundle_multiplier,
            "dittus_boelter_nusselt": self.dittus_boelter_nusselt,
            "dittus_boelter_flags": [f.as_dict() for f in self.dittus_boelter_flags],
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
            "details": dict(self.details),
        }


def laminar_tube_nusselt(boundary_condition: str) -> float:
    """H1 laminar fully developed circular tube Nusselt number."""
    if boundary_condition == UNIFORM_HEAT_FLUX:
        return NU_LAMINAR_UNIFORM_HEAT_FLUX
    if boundary_condition == UNIFORM_WALL_TEMPERATURE:
        return NU_LAMINAR_UNIFORM_WALL_TEMPERATURE
    raise ForcedConvectionInputError(
        "boundary_condition must be 'uniform_heat_flux' or 'uniform_wall_temperature', "
        f"got {boundary_condition!r}"
    )


def petukhov_friction_factor(reynolds: float) -> float:
    """Petukhov smooth-tube friction factor f = (0.790 ln Re - 1.64)^-2 used in H2."""
    re = _pos("reynolds", reynolds)
    return (0.790 * math.log(re) - 1.64) ** -2


def gnielinski_nusselt(reynolds: float, prandtl: float) -> float:
    """H2 Gnielinski (1976) turbulent pipe Nusselt number (no range checks)."""
    re = _pos("reynolds", reynolds)
    pr = _pos("prandtl", prandtl)
    f = petukhov_friction_factor(re)
    return (f / 8.0) * (re - 1000.0) * pr / (1.0 + 12.7 * math.sqrt(f / 8.0) * (pr ** (2.0 / 3.0) - 1.0))


def dittus_boelter_nusselt(
    reynolds: float,
    prandtl: float,
    *,
    heating: bool = True,
    length_over_diameter: float | None = None,
) -> tuple[float, tuple[ValidityFlag, ...]]:
    """H3 Dittus-Boelter cross-check with its validity flags."""
    re = _pos("reynolds", reynolds)
    pr = _pos("prandtl", prandtl)
    n = 0.4 if heating else 0.33
    nu = 0.023 * re**0.8 * pr**n
    flags: list[ValidityFlag] = []
    if re < DITTUS_BOELTER_RE_MIN:
        flags.append(ValidityFlag(H3_ID, "Re", re, ">= 10000"))
    fl = _flag_range(H3_ID, "Pr", pr, *DITTUS_BOELTER_PR_RANGE)
    if fl is not None:
        flags.append(fl)
    if length_over_diameter is not None and length_over_diameter < DITTUS_BOELTER_L_OVER_D_MIN:
        flags.append(ValidityFlag(H3_ID, "L_over_D", float(length_over_diameter), ">= 10"))
    return nu, tuple(flags)


def weisman_bundle_multiplier(
    pitch_over_diameter: float, lattice_type: str
) -> tuple[float, float, tuple[ValidityFlag, ...]]:
    """H4 Weisman (1959) multiplier C / 0.023 and C, with P/D validity flags."""
    lt = _lattice(lattice_type)
    pd = _pos("pitch_over_diameter", pitch_over_diameter)
    p = WEISMAN[lt]
    c = p["slope"] * pd + p["intercept"]
    flags: list[ValidityFlag] = []
    fl = _flag_range(H4_ID, "P_over_D", pd, p["P_over_D_min"], p["P_over_D_max"])
    if fl is not None:
        flags.append(fl)
    return c / 0.023, c, tuple(flags)


def single_phase_nusselt(
    reynolds: float,
    prandtl: float,
    *,
    boundary_condition: str = UNIFORM_HEAT_FLUX,
    geometry: str = "tube",
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    length_over_diameter: float | None = None,
    heating: bool = True,
    coolant_k_W_mK: float | None = None,
    hydraulic_diameter_m: float | None = None,
) -> NusseltResult:
    """Approved single-phase forced-convection Nusselt number for water channels.

    Laminar (Re <= 2300) H1, transition (2300 < Re < 3000) linear H1-H2 blend, turbulent
    (Re >= 3000) H2 Gnielinski. geometry 'rod_bundle' multiplies the tube value by the H4
    Weisman multiplier and requires pitch_over_diameter and lattice_type.
    """
    re = _pos("reynolds", reynolds)
    pr = _pos("prandtl", prandtl)
    nu_lam = laminar_tube_nusselt(boundary_condition)
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    details: dict[str, Any] = {"boundary_condition": boundary_condition}
    if re <= LAMINAR_RE_MAX:
        nu_tube = nu_lam
        regime = "laminar"
        corr = [H1_ID]
        notes.append("H1 applies to fully developed laminar flow; thermally developing lengths are not corrected")
    elif re < TURBULENT_RE_MIN:
        nu_t = gnielinski_nusselt(TURBULENT_RE_MIN, pr)
        w = (re - LAMINAR_RE_MAX) / (TURBULENT_RE_MIN - LAMINAR_RE_MAX)
        nu_tube = (1.0 - w) * nu_lam + w * nu_t
        regime = "transition"
        corr = [TRANSITION_ID]
        details.update({"blend_weight": w, "gnielinski_at_Re_3000": nu_t, "laminar_nusselt": nu_lam})
        fl = _flag_range(H2_ID, "Pr", pr, *GNIELINSKI_PR_RANGE)
        if fl is not None:
            flags.append(fl)
    else:
        nu_tube = gnielinski_nusselt(re, pr)
        regime = "turbulent"
        corr = [H2_ID]
        if re > GNIELINSKI_RE_MAX:
            flags.append(ValidityFlag(H2_ID, "Re", re, (TURBULENT_RE_MIN, GNIELINSKI_RE_MAX)))
        fl = _flag_range(H2_ID, "Pr", pr, *GNIELINSKI_PR_RANGE)
        if fl is not None:
            flags.append(fl)
    if nu_tube <= 0.0:
        raise ForcedConvectionInputError(f"non-positive Nusselt number {nu_tube} at Re={re}, Pr={pr}")

    nu = nu_tube
    mult: float | None = None
    if geometry == "rod_bundle":
        if pitch_over_diameter is None or lattice_type is None:
            raise ForcedConvectionInputError(
                "rod_bundle geometry requires explicit pitch_over_diameter and lattice_type"
            )
        mult, c, wf = weisman_bundle_multiplier(pitch_over_diameter, lattice_type)
        flags.extend(wf)
        corr.append(H4_ID)
        details.update({"weisman_C": c, "P_over_D": float(pitch_over_diameter), "lattice_type": _lattice(lattice_type)})
        if regime != "turbulent":
            notes.append(
                "Weisman (1959) bundle multiplier was correlated for turbulent flow; applied here in the "
                f"{regime} regime as recorded"
            )
        nu = nu_tube * mult
    elif geometry != "tube":
        raise ForcedConvectionInputError(f"geometry must be 'tube' or 'rod_bundle', got {geometry!r}")

    db_nu, db_flags = dittus_boelter_nusselt(
        re, pr, heating=heating, length_over_diameter=length_over_diameter
    )
    if mult is not None:
        db_nu *= mult
    htc = None
    if coolant_k_W_mK is not None and hydraulic_diameter_m is not None:
        htc = nu * _pos("coolant_k_W_mK", coolant_k_W_mK) / _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    return NusseltResult(
        nusselt=nu,
        regime=regime,
        reynolds=re,
        prandtl=pr,
        correlations=tuple(corr),
        tube_nusselt=nu_tube,
        heat_transfer_coefficient_W_m2K=htc,
        bundle_multiplier=mult,
        dittus_boelter_nusselt=db_nu,
        dittus_boelter_flags=db_flags,
        flags=tuple(flags),
        notes=tuple(notes),
        details=details,
    )


# --------------------------------------------------------------------------------------
# Clad conduction
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CladConductionResult:
    clad_inner_surface_temperature_K: float | None
    clad_outer_surface_temperature_K: float
    conductivity_integral_W_m: float | None
    k_clad_mean_W_mK: float | None
    iterations: int
    converged: bool
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def usable_for_final_margins(self) -> bool:
        return self.converged and self.clad_inner_surface_temperature_K is not None and not self.flags


def clad_conductivity_model_for_material(material_id: str) -> str:
    """Catalog thermal_conductivity_model ID of a clad material (data/materials)."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "data" / "materials"
    for path in sorted(root.rglob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if rec.get("material_id") == material_id:
            model = rec.get("thermophysical_properties", {}).get("thermal_conductivity_model", {})
            value = model.get("value")
            if not value:
                raise ForcedConvectionInputError(
                    f"material {material_id!r} has no catalog thermal_conductivity_model"
                )
            return str(value)
    raise KeyError(f"unknown material_id {material_id!r}")


def clad_inner_surface_temperature(
    clad_outer_surface_temperature_K: float,
    heat_flux_outer_W_m2: float,
    clad_inner_radius_m: float,
    clad_outer_radius_m: float,
    clad_conductivity_model_id: str,
    *,
    model_kwargs: Mapping[str, Any] | None = None,
    tolerance_K: float = 1e-9,
    max_iterations: int = 200,
) -> CladConductionResult:
    """Clad inner surface temperature from cylindrical clad conduction with k_clad(T).

    Solves q''_co r_co ln(r_co/r_ci) = integral_{T_co}^{T_ci} k_clad(T) dT by fixed-point
    iteration on T_ci, evaluating the registered temperature-dependent conductivity.
    """
    t_co = _pos("clad_outer_surface_temperature_K", clad_outer_surface_temperature_K)
    r_ci = _pos("clad_inner_radius_m", clad_inner_radius_m)
    r_co = _pos("clad_outer_radius_m", clad_outer_radius_m)
    if r_co <= r_ci:
        raise ForcedConvectionInputError("clad_outer_radius_m must exceed clad_inner_radius_m")
    q = float(heat_flux_outer_W_m2)
    if not math.isfinite(q):
        raise ForcedConvectionInputError("heat_flux_outer_W_m2 must be finite")
    kwargs = dict(model_kwargs or {})
    target = q * r_co * math.log(r_co / r_ci)
    flags: list[ValidityFlag] = []
    notes: list[str] = []

    def k_of(t: float) -> float | None:
        ev = evaluate_thermophysical_model(clad_conductivity_model_id, t, **kwargs)
        for fl in ev.flags:
            if fl not in flags:
                flags.append(fl)
        return ev.value

    if q == 0.0:
        return CladConductionResult(t_co, t_co, 0.0, k_of(t_co), 0, True, tuple(flags), ("zero heat flux",))

    def integral_to(t_end: float) -> float | None:
        lo_, hi_ = min(t_co, t_end), max(t_co, t_end)
        if hi_ == lo_:
            return 0.0
        vals: list[float | None] = []

        def kf(t: float) -> float:
            v = k_of(t)
            vals.append(v)
            return math.nan if v is None else v

        val, _ = quad(kf, lo_, hi_, limit=200)
        if any(v is None for v in vals) or not math.isfinite(val):
            return None
        return math.copysign(val, t_end - t_co)

    # Fixed-point iteration on T_ci using the conductivity integral (temperature-dependent k).
    t_ci = t_co
    converged = False
    it = 0
    for it in range(1, max_iterations + 1):
        integ = integral_to(t_ci)
        if integ is None:
            notes.append(f"{clad_conductivity_model_id} not evaluable between {t_co} K and {t_ci} K")
            return CladConductionResult(None, t_co, None, None, it, False, tuple(flags), tuple(notes))
        k_secant = integ / (t_ci - t_co) if t_ci != t_co else k_of(t_co)
        if k_secant is None or k_secant <= 0.0:
            notes.append(f"{clad_conductivity_model_id} not evaluable at {t_co} K")
            return CladConductionResult(None, t_co, None, None, it, False, tuple(flags), tuple(notes))
        t_new = t_co + target / k_secant
        if t_ci == t_co:
            t_new = t_co + target / k_secant
        if abs(t_new - t_ci) <= tolerance_K and t_ci != t_co:
            t_ci = t_new
            converged = True
            break
        t_ci = t_new
    integral = integral_to(t_ci)
    k_mean = integral / (t_ci - t_co) if t_ci != t_co else k_of(t_co)
    if not converged:
        notes.append("clad conduction iteration did not converge")
    notes.append(
        f"cylindrical conduction with temperature-dependent {clad_conductivity_model_id}; residual "
        f"target - integral = {target - integral:.6e} W/m"
    )
    return CladConductionResult(
        clad_inner_surface_temperature_K=t_ci,
        clad_outer_surface_temperature_K=t_co,
        conductivity_integral_W_m=integral,
        k_clad_mean_W_mK=k_mean,
        iterations=it,
        converged=converged,
        flags=tuple(flags),
        notes=tuple(notes),
    )


# --------------------------------------------------------------------------------------
# Axial channel solver
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AxialCellResult:
    axial_zone: int
    z_bottom_m: float
    z_top_m: float
    dz_m: float
    Q_W: float
    h_in_J_kg: float
    h_out_J_kg: float
    h_mid_J_kg: float
    T_bulk_in_K: float | None
    T_bulk_out_K: float | None
    T_bulk_K: float | None
    pressure_Pa: float
    rho_kg_m3: float | None
    reynolds: float | None
    prandtl: float | None
    nusselt: float | None
    nusselt_regime: str | None
    heat_transfer_coefficient_W_m2K: float | None
    heat_flux_W_m2: float
    T_clad_outer_K: float | None
    T_clad_inner_K: float | None
    T_sat_K: float | None
    bulk_at_or_above_saturation: bool
    clad_surface_at_or_above_saturation: bool
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["flags"] = [f.as_dict() for f in self.flags]
        d["notes"] = list(self.notes)
        return d


@dataclass(frozen=True)
class ChannelThermalHydraulicsResult:
    channel_id: str
    coolant_id: str
    mass_flow_kg_s: float
    inlet_temperature_K: float
    inlet_pressure_Pa: float
    cells: tuple[AxialCellResult, ...]
    total_power_W: float
    enthalpy_rise_J_kg: float
    energy_balance_relative_residual: float
    outlet_temperature_K: float | None
    max_T_clad_outer_K: float | None
    max_T_clad_inner_K: float | None
    single_phase_liquid: bool
    pressure_drop: ChannelPressureDrop | None
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    usable_for_final_margins: bool = True
    margin_usability_reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "channel_id": self.channel_id,
            "coolant_id": self.coolant_id,
            "mass_flow_kg_s": self.mass_flow_kg_s,
            "inlet_temperature_K": self.inlet_temperature_K,
            "inlet_pressure_Pa": self.inlet_pressure_Pa,
            "cells": [c.as_dict() for c in self.cells],
            "total_power_W": self.total_power_W,
            "enthalpy_rise_J_kg": self.enthalpy_rise_J_kg,
            "energy_balance_relative_residual": self.energy_balance_relative_residual,
            "outlet_temperature_K": self.outlet_temperature_K,
            "max_T_clad_outer_K": self.max_T_clad_outer_K,
            "max_T_clad_inner_K": self.max_T_clad_inner_K,
            "single_phase_liquid": self.single_phase_liquid,
            "pressure_drop": None if self.pressure_drop is None else self.pressure_drop.as_dict(),
            "out_of_validity_range": len(self.flags) > 0,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "margin_usability_reasons": list(self.margin_usability_reasons),
        }


def channel_geometry_from_mesh(mesh: THMesh, channel_id: str) -> dict[str, Any]:
    """Lattice type and pitch-to-diameter ratio of a bare-rod channel from the M4-T03 mesh."""
    col = mesh.column_by_id().get(channel_id)
    if col is None:
        raise KeyError(f"channel_id {channel_id!r} not in TH mesh")
    pitch_cm = col.extra.get("lattice_pitch_cm", col.extra.get("pin_pitch_cm"))
    if col.geometry_type == "pin_lattice_square":
        lattice = SQUARE
    elif col.geometry_type == "pin_lattice_hexagonal":
        lattice = TRIANGULAR
    elif "pin_arrangement" in col.extra:
        lattice = SQUARE if col.extra["pin_arrangement"] == "square" else TRIANGULAR
    else:
        lattice = None
    d_rod_m = col.heated_perimeter_m / math.pi if col.heated_perimeter_m > 0 else None
    pd = None
    if pitch_cm is not None and d_rod_m:
        pd = (float(pitch_cm) / 100.0) / d_rod_m
    return {
        "lattice_type": lattice,
        "pitch_over_diameter": pd,
        "rod_outer_diameter_m": d_rod_m,
        "flow_area_m2": col.flow_area_m2,
        "hydraulic_diameter_m": col.hydraulic_diameter_m,
        "coolant_region": col.coolant_region,
    }


def solve_channel_single_phase(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    *,
    coolant_id: str,
    mass_flow_kg_s: float,
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    clad_conductivity_model_id: str,
    clad_inner_radius_m: float,
    clad_outer_radius_m: float,
    geometry: str = "rod_bundle",
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    boundary_condition: str = UNIFORM_HEAT_FLUX,
    relative_roughness: float | None = None,
    form_losses: Sequence[Mapping[str, Any]] | None = None,
    friction_geometry: str | None = None,
    clad_model_kwargs: Mapping[str, Any] | None = None,
    pressure_drop_passes: int = 3,
    elevation_scale: float = 1.0,
) -> ChannelThermalHydraulicsResult:
    """Axial single-phase forced-convection solution of one water or heavy-water channel.

    Integrates the coolant enthalpy rise per axial cell from the mapped cell power,
    evaluates bulk temperature, heat-transfer coefficient, clad outer and inner surface
    temperatures, checks saturation, and computes the channel pressure drop from the
    axial density, viscosity and local pressure profile. Local pressure is updated from
    the cumulative pressure drop over pressure_drop_passes passes.
    """
    if coolant_id not in WATER_COOLANTS:
        raise ForcedConvectionInputError(
            f"M4-T05 covers H2O and D2O channels only, got {coolant_id!r}"
        )
    m_dot = _pos("mass_flow_kg_s", mass_flow_kg_s)
    t_in = _pos("inlet_temperature_K", inlet_temperature_K)
    p_in = _pos("inlet_pressure_Pa", inlet_pressure_Pa)
    elev_scale = require_elevation_scale(elevation_scale)
    cells = sorted((c for c in mesh.cells if c.channel_id == channel_id), key=lambda c: c.axial_zone)
    if not cells:
        raise KeyError(f"channel_id {channel_id!r} has no cells in the TH mesh")
    lookup = power.cell_lookup()
    q_cells = []
    for c in cells:
        mp = lookup.get((channel_id, c.axial_zone))
        if mp is None:
            raise KeyError(f"mapped power missing for ({channel_id!r}, axial_zone={c.axial_zone})")
        q_cells.append(mp)

    geo = channel_geometry_from_mesh(mesh, channel_id)
    if geometry == "rod_bundle":
        if pitch_over_diameter is None:
            pitch_over_diameter = geo["pitch_over_diameter"]
        if lattice_type is None:
            lattice_type = geo["lattice_type"]
        if pitch_over_diameter is None or lattice_type is None:
            raise ForcedConvectionInputError(
                f"channel {channel_id!r}: rod_bundle requires pitch_over_diameter and lattice_type; "
                "they are not declared by the mesh for this channel"
            )
    fr_geo = friction_geometry or ("bare_rod_bundle" if geometry == "rod_bundle" else "pipe")
    if fr_geo == "pipe" and relative_roughness is None:
        from physics.thermal_hydraulics.inputs import MissingTHInputError

        raise MissingTHInputError("rough_wall_friction", ["relative_roughness"])

    flow_area = cells[0].flow_area_m2
    g_flux = m_dot / flow_area
    z0_cm = cells[0].z_bottom_cm

    inlet_state = evaluate_coolant_state(coolant_id, t_in, p_in)
    if inlet_state.h is None:
        raise ForcedConvectionInputError(
            f"inlet enthalpy undefined for {coolant_id} at T={t_in} K, P={p_in} Pa"
        )
    h_inlet = inlet_state.h

    flags: list[ValidityFlag] = []
    notes: list[str] = []
    reasons: list[str] = []
    usable = True

    def add_flags(fs: Sequence[ValidityFlag]) -> None:
        for fl in fs:
            if fl not in flags:
                flags.append(fl)

    add_flags(inlet_state.flags)
    if not inlet_state.usable_for_final_margins:
        usable = False
        reasons.append("inlet coolant properties not usable for final margins")
    if not power.usable_for_final_margins:
        usable = False
        reasons.append(f"power mapping not usable for final margins: {power.margin_usability_reason}")

    sat_cache: dict[float, Any] = {}

    def sat_at(p: float) -> Any:
        key = round(p, 3)
        if key not in sat_cache:
            sat_cache[key] = saturation_properties(coolant_id, p)
        return sat_cache[key]

    # local pressure profile, inlet pressure on the first pass
    cell_pressures = [p_in] * len(cells)
    results: list[AxialCellResult] = []
    dp_result: ChannelPressureDrop | None = None
    single_phase = True
    passes = max(1, int(pressure_drop_passes)) if form_losses is not None else 1

    for pass_idx in range(passes):
        results = []
        flags_pass: list[ValidityFlag] = []
        notes_pass: list[str] = []
        usable_pass = True
        reasons_pass: list[str] = []
        single_phase = True
        h_cursor = h_inlet
        segments: list[PressureDropSegment] = []
        rho_inlet = inlet_state.rho
        rho_outlet = None


        for c, mp, p_loc in zip(cells, q_cells, cell_pressures, strict=True):
            h_in = h_cursor
            h_out = h_in + mp.Q_W / m_dot
            h_mid = 0.5 * (h_in + h_out)
            h_cursor = h_out
            cflags: list[ValidityFlag] = []
            cnotes: list[str] = []
            t_in_cell = T_from_h(coolant_id, h_in, p_loc)
            t_out_cell = T_from_h(coolant_id, h_out, p_loc)
            t_mid = T_from_h(coolant_id, h_mid, p_loc)
            for tr in (t_in_cell, t_out_cell, t_mid):
                cflags.extend(f for f in tr.flags if f not in cflags)
                if not tr.usable_for_final_margins:
                    usable_pass = False
                    reasons_pass.append(f"axial zone {c.axial_zone}: T_from_h not usable for final margins")
            two_phase = any(tr.phase == "two_phase" for tr in (t_in_cell, t_out_cell, t_mid))
            tb = t_mid.temp_K
            q_flux = mp.Q_W / c.heated_area_m2 if c.heated_area_m2 > 0 else 0.0
            rho = mu = kk = pr = None
            re = nu = htc = t_co = t_ci = None
            regime = None
            if tb is not None and not two_phase:
                st = evaluate_coolant_state(coolant_id, tb, p_loc)
                cflags.extend(f for f in st.flags if f not in cflags)
                if not st.usable_for_final_margins:
                    usable_pass = False
                    reasons_pass.append(f"axial zone {c.axial_zone}: coolant properties not usable for final margins")
                rho, mu, kk, pr = st.rho, st.mu, st.k, st.Pr
            if rho and mu and kk and pr:
                d_h = c.hydraulic_diameter_m
                re = g_flux * d_h / mu
                l_over_d = (c.z_top_cm - z0_cm) / 100.0 / d_h
                nr = single_phase_nusselt(
                    re,
                    pr,
                    boundary_condition=boundary_condition,
                    geometry=geometry,
                    pitch_over_diameter=pitch_over_diameter,
                    lattice_type=lattice_type,
                    length_over_diameter=l_over_d,
                    heating=q_flux >= 0.0,
                )
                nu, htc, regime = nr.nusselt, nr.nusselt / d_h * kk, nr.regime
                cflags.extend(f for f in nr.flags if f not in cflags)
                cnotes.extend(nr.notes)
                if nr.flags:
                    usable_pass = False
                    reasons_pass.append(f"axial zone {c.axial_zone}: Nusselt correlation outside validity range")
                t_co = tb + q_flux / htc
                try:
                    cc = clad_inner_surface_temperature(
                        t_co,
                        q_flux,
                        clad_inner_radius_m,
                        clad_outer_radius_m,
                        clad_conductivity_model_id,
                        model_kwargs=clad_model_kwargs,
                    )
                except SourceCoefficientsUnavailableError as exc:
                    cc = None
                    cnotes.append(str(exc))
                    usable_pass = False
                    reasons_pass.append(
                        f"axial zone {c.axial_zone}: clad conductivity {clad_conductivity_model_id} unavailable"
                    )
                if cc is not None:
                    t_ci = cc.clad_inner_surface_temperature_K
                    cflags.extend(f for f in cc.flags if f not in cflags)
                    if not cc.usable_for_final_margins:
                        usable_pass = False
                        reasons_pass.append(
                            f"axial zone {c.axial_zone}: clad conductivity evaluation not usable for final margins"
                        )
            sat = sat_at(p_loc)
            t_sat = sat.value("T_sat")
            cflags.extend(f for f in sat.flags if f not in cflags)
            bulk_sat = two_phase or (tb is not None and t_sat is not None and tb >= t_sat)
            surf_sat = t_co is not None and t_sat is not None and t_co >= t_sat
            if t_out_cell.temp_K is not None and t_sat is not None and t_out_cell.temp_K >= t_sat:
                bulk_sat = True
            if bulk_sat or surf_sat:
                single_phase = False
                usable_pass = False
                what = []
                if bulk_sat:
                    what.append("bulk coolant")
                if surf_sat:
                    what.append("clad outer surface")
                reasons_pass.append(
                    f"axial zone {c.axial_zone}: {' and '.join(what)} at or above T_sat(P); single-phase "
                    "assumption violated (boiling handled by M4-T08)"
                )
                cnotes.append("saturation reached: single-phase forced convection no longer holds")
            if rho and mu:
                segments.append(
                    PressureDropSegment(
                        length_m=c.dz_m,
                        dz_m=((c.z_top_cm - c.z_bottom_cm) / 100.0) * elev_scale,
                        hydraulic_diameter_m=c.hydraulic_diameter_m,
                        rho=rho,
                        mu=mu,
                    )
                )
                rho_outlet = rho
            for fl in cflags:
                if fl not in flags_pass:
                    flags_pass.append(fl)
            results.append(
                AxialCellResult(
                    axial_zone=c.axial_zone,
                    z_bottom_m=c.z_bottom_cm / 100.0,
                    z_top_m=c.z_top_cm / 100.0,
                    dz_m=c.dz_m,
                    Q_W=mp.Q_W,
                    h_in_J_kg=h_in,
                    h_out_J_kg=h_out,
                    h_mid_J_kg=h_mid,
                    T_bulk_in_K=t_in_cell.temp_K,
                    T_bulk_out_K=t_out_cell.temp_K,
                    T_bulk_K=tb,
                    pressure_Pa=p_loc,
                    rho_kg_m3=rho,
                    reynolds=re,
                    prandtl=pr,
                    nusselt=nu,
                    nusselt_regime=regime,
                    heat_transfer_coefficient_W_m2K=htc,
                    heat_flux_W_m2=q_flux,
                    T_clad_outer_K=t_co,
                    T_clad_inner_K=t_ci,
                    T_sat_K=t_sat,
                    bulk_at_or_above_saturation=bulk_sat,
                    clad_surface_at_or_above_saturation=surf_sat,
                    flags=tuple(cflags),
                    notes=tuple(dict.fromkeys(cnotes)),
                )
            )

        if form_losses is not None and len(segments) == len(cells):
            dp_result = channel_pressure_drop(
                channel_id,
                segments,
                m_dot,
                flow_area,
                geometry=fr_geo,
                pitch_over_diameter=pitch_over_diameter,
                lattice_type=lattice_type,
                relative_roughness=relative_roughness,
                form_losses=form_losses,
                rho_in=rho_inlet,
                rho_out=rho_outlet,
            )
            for fl in dp_result.flags:
                if fl not in flags_pass:
                    flags_pass.append(fl)
            if not dp_result.usable_for_final_margins:
                usable_pass = False
                reasons_pass.append("channel pressure drop not usable for final margins")
            # update local pressures at cell midpoints from cumulative losses
            new_p = []
            p_cursor = p_in
            g2 = g_flux * g_flux
            for seg, c in zip(segments, cells, strict=True):
                # distribute form losses: inlet loss at channel inlet, others neglected in profile
                frac_mid = 0.5
                re = g_flux * seg.hydraulic_diameter_m / seg.mu

                if fr_geo == "pipe":
                    f = churchill_friction_factor(re, relative_roughness).friction_factor
                else:
                    f = bare_rod_bundle_friction_factor(re, pitch_over_diameter, lattice_type).friction_factor
                dp_seg = (
                    f * seg.length_m / seg.hydraulic_diameter_m * g2 / (2.0 * seg.rho)
                    + elevation_pressure_drop_Pa(seg.rho, seg.dz_m)
                )
                new_p.append(p_cursor - frac_mid * dp_seg)
                p_cursor -= dp_seg
            cell_pressures = new_p
        elif form_losses is None:
            notes_pass.append(
                "form_loss_coefficients not supplied; channel pressure drop not computed and local pressure "
                "kept at the inlet pressure"
            )

    add_flags(flags_pass)
    notes.extend(notes_pass)
    if not usable_pass:
        usable = False
    reasons.extend(reasons_pass)
    if flags:
        usable = False
        if not any("validity" in r for r in reasons):
            reasons.append("out_of_validity_range flags present")

    total_q = sum(mp.Q_W for mp in q_cells)
    h_exit = results[-1].h_out_J_kg
    dh = h_exit - h_inlet
    resid = abs(m_dot * dh - total_q) / abs(total_q) if total_q != 0.0 else abs(m_dot * dh)
    tcos = [r.T_clad_outer_K for r in results if r.T_clad_outer_K is not None]
    tcis = [r.T_clad_inner_K for r in results if r.T_clad_inner_K is not None]
    return ChannelThermalHydraulicsResult(
        channel_id=channel_id,
        coolant_id=coolant_id,
        mass_flow_kg_s=m_dot,
        inlet_temperature_K=t_in,
        inlet_pressure_Pa=p_in,
        cells=tuple(results),
        total_power_W=total_q,
        enthalpy_rise_J_kg=dh,
        energy_balance_relative_residual=resid,
        outlet_temperature_K=results[-1].T_bulk_out_K,
        max_T_clad_outer_K=max(tcos) if tcos else None,
        max_T_clad_inner_K=max(tcis) if tcis else None,
        single_phase_liquid=single_phase,
        pressure_drop=dp_result,
        flags=tuple(flags),
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
        margin_usability_reasons=tuple(dict.fromkeys(reasons)),
    )
