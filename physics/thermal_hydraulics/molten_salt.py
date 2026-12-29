"""Molten-salt forced convection for FLiBe, FLiNaK and FLiBe-UF4 (M4-T07).

Approved records:
- MOLTEN-SALT-SIEDER-TATE: H1 and H2 with ORNL salt properties, multiplied by
  (mu_b / mu_w)^0.14, or optionally (Pr_b / Pr_w)^0.11.
- MOLTEN-SALT-INTERNAL-HEAT-GENERATION: analytic superposition (Poppendiek 1954;
  Sparrow and Siegel 1958). Poppendiek ORNL-1395 Eq. (15), which is the laboratory
  report of the 1954 symposium paper, gives
    T_w - T_b = (q''' R^2 / k) (11 F - 8) / 48
  with F = 1 - 2 q''_wall / (q''' R). Adiabatic wall: F = 1, T_w - T_b = q''' R^2 / (16 k).
  The M4-T01 example text writes 11 q''' R^2 / (48 k) for the adiabatic-wall case; that
  coefficient is the no-generation laminar wall-flux factor and does not match
  Poppendiek Eq. (15) at F = 1. The cited analytic solution is used.
- Freezing: T below the cited melting point is flagged (FLiBe 732.0 K, FLiNaK 727.0 K,
  FLiBe-UF4 liquidus 732.0 K).

FLiBe-UF4 thermophysical properties remain source_coefficients_unavailable (M4-T02/M4-T04).
Pure FLiBe values are never substituted. Channel evaluation of FLiBe-UF4 is refused.

H1/H2 are circular-tube correlations. Annular molten-salt rings are evaluated with the
mesh hydraulic diameter and flagged because no approved annular Nusselt correlation exists.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import (
    SourceCoefficientsUnavailableError,
    ValidityFlag,
)
from physics.thermal_hydraulics.coolant_properties import (
    BLOCKED_COOLANTS,
    T_from_h,
    evaluate_coolant_state,
    resolve_coolant_id,
)
from physics.thermal_hydraulics.forced_convection import (
    LAMINAR_RE_MAX,
    UNIFORM_HEAT_FLUX,
    single_phase_nusselt,
)
from physics.thermal_hydraulics.friction import (
    ChannelPressureDrop,
    PressureDropSegment,
    channel_pressure_drop,
    require_elevation_scale,
)
from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField

SIEDER_TATE_ID = "MOLTEN-SALT-SIEDER-TATE"
GENERATION_ID = "MOLTEN-SALT-INTERNAL-HEAT-GENERATION"
FREEZING_ID = "MOLTEN-SALT-FREEZING"
SALT_COOLANTS = ("FLiBe", "FLiNaK")
SALT_AND_FUEL = ("FLiBe", "FLiNaK", "FLiBe-UF4")
VISCOSITY_RATIO_EXPONENT = 0.14
PRANDTL_RATIO_EXPONENT = 0.11
POPPENDIEK_ADIABATIC_COEFFICIENT = 1.0 / 16.0  # (11*1 - 8)/48
APPROVAL_EXAMPLE_ADIABATIC_COEFFICIENT = 11.0 / 48.0
MELTING_POINT_K = {
    "FLiBe": 732.0,
    "FLiNaK": 727.0,
    "FLiBe-UF4": 732.0,
}


class MoltenSaltInputError(ValueError):
    """Raised when molten-salt inputs are missing or physically invalid."""


def _pos(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise MoltenSaltInputError(f"{name} must be positive and finite, got {value}")
    return value


def salt_coolant_id(coolant_id: str) -> str:
    key = str(coolant_id).strip()
    if key in BLOCKED_COOLANTS or key.lower() in {
        "flibe-uf4",
        "flibeuf4",
        "flibe_uf4",
        "fuel.flibe_uf4",
    }:
        return "FLiBe-UF4"
    cid = resolve_coolant_id(coolant_id)
    if cid not in SALT_COOLANTS:
        raise MoltenSaltInputError(
            f"molten-salt regime covers FLiBe, FLiNaK and FLiBe-UF4, got {coolant_id!r}"
        )
    return cid


def freezing_flag(coolant_id: str, temp_K: float) -> ValidityFlag | None:
    cid = salt_coolant_id(coolant_id) if coolant_id != "FLiBe-UF4" else "FLiBe-UF4"
    if coolant_id in MELTING_POINT_K:
        cid = coolant_id
    melt = MELTING_POINT_K[cid]
    if temp_K < melt:
        return ValidityFlag(
            FREEZING_ID,
            "temperature_K (below cited melting point)",
            float(temp_K),
            f"T >= {melt} K (cited melting point)",
        )
    return None


def sieder_tate_factor(
    *,
    mu_bulk: float | None = None,
    mu_wall: float | None = None,
    pr_bulk: float | None = None,
    pr_wall: float | None = None,
    method: str = "viscosity_ratio",
) -> float:
    """Sieder-Tate multiplier (mu_b/mu_w)^0.14 or (Pr_b/Pr_w)^0.11."""
    if method == "viscosity_ratio":
        if mu_bulk is None or mu_wall is None:
            raise MoltenSaltInputError("viscosity_ratio method requires mu_bulk and mu_wall")
        return (_pos("mu_bulk", mu_bulk) / _pos("mu_wall", mu_wall)) ** VISCOSITY_RATIO_EXPONENT
    if method == "prandtl_ratio":
        if pr_bulk is None or pr_wall is None:
            raise MoltenSaltInputError("prandtl_ratio method requires pr_bulk and pr_wall")
        return (_pos("pr_bulk", pr_bulk) / _pos("pr_wall", pr_wall)) ** PRANDTL_RATIO_EXPONENT
    raise MoltenSaltInputError("method must be 'viscosity_ratio' or 'prandtl_ratio'")


def poppendiek_F(
    volumetric_generation_W_m3: float, radius_m: float, wall_heat_flux_W_m2: float
) -> float:
    """Poppendiek F = 1 - 2 q''_wall / (q''' R). q''_wall > 0 means heat leaving the fluid."""
    q3 = float(volumetric_generation_W_m3)
    radius = _pos("radius_m", radius_m)
    if q3 == 0.0:
        raise MoltenSaltInputError("Poppendiek F is defined for non-zero volumetric generation")
    return 1.0 - 2.0 * float(wall_heat_flux_W_m2) / (q3 * radius)


def poppendiek_wall_minus_bulk_K(
    volumetric_generation_W_m3: float,
    radius_m: float,
    conductivity_W_mK: float,
    *,
    wall_heat_flux_W_m2: float = 0.0,
) -> float:
    """Poppendiek ORNL-1395 Eq. (15): T_w - T_b = (q''' R^2 / k) (11 F - 8) / 48."""
    q3 = float(volumetric_generation_W_m3)
    radius = _pos("radius_m", radius_m)
    k = _pos("conductivity_W_mK", conductivity_W_mK)
    f_val = poppendiek_F(q3, radius, wall_heat_flux_W_m2)
    return (q3 * radius * radius / k) * (11.0 * f_val - 8.0) / 48.0


def laminar_adiabatic_generation_wall_minus_bulk_K(
    volumetric_generation_W_m3: float, radius_m: float, conductivity_W_mK: float
) -> float:
    """Adiabatic-wall laminar circular channel: T_w - T_b = q''' R^2 / (16 k)."""
    return poppendiek_wall_minus_bulk_K(
        volumetric_generation_W_m3, radius_m, conductivity_W_mK, wall_heat_flux_W_m2=0.0
    )


@dataclass(frozen=True)
class MoltenSaltNusseltResult:
    nusselt: float
    nusselt_uncorrected: float
    regime: str
    reynolds: float
    prandtl: float
    sieder_tate_factor: float
    sieder_tate_method: str
    correlations: tuple[str, ...]
    heat_transfer_coefficient_W_m2K: float | None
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
            "nusselt_uncorrected": self.nusselt_uncorrected,
            "regime": self.regime,
            "reynolds": self.reynolds,
            "prandtl": self.prandtl,
            "sieder_tate_factor": self.sieder_tate_factor,
            "sieder_tate_method": self.sieder_tate_method,
            "correlations": list(self.correlations),
            "heat_transfer_coefficient_W_m2K": self.heat_transfer_coefficient_W_m2K,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
            "details": dict(self.details),
        }


def molten_salt_nusselt(
    reynolds: float,
    prandtl: float,
    *,
    coolant_id: str,
    t_bulk_K: float,
    t_wall_K: float | None = None,
    pressure_Pa: float = 1.0e5,
    method: str = "viscosity_ratio",
    boundary_condition: str = UNIFORM_HEAT_FLUX,
    coolant_k_W_mK: float | None = None,
    hydraulic_diameter_m: float | None = None,
    geometry: str = "circular_tube",
) -> MoltenSaltNusseltResult:
    """H1/H2 molten-salt Nusselt number with Sieder-Tate correction."""
    cid = salt_coolant_id(coolant_id)
    if cid == "FLiBe-UF4":
        evaluate_coolant_state("FLiBe-UF4", t_bulk_K, pressure_Pa)  # raises unavailable
    flags: list[ValidityFlag] = []
    notes: list[str] = ["ORNL salt properties from M4-T04 / M4-T02"]
    fl = freezing_flag(cid, t_bulk_K)
    if fl is not None:
        flags.append(fl)
    if t_wall_K is not None:
        flw = freezing_flag(cid, t_wall_K)
        if flw is not None:
            flags.append(flw)
    base = single_phase_nusselt(
        reynolds,
        prandtl,
        boundary_condition=boundary_condition,
        geometry="tube",
        coolant_k_W_mK=coolant_k_W_mK,
        hydraulic_diameter_m=hydraulic_diameter_m,
    )
    flags.extend(base.flags)
    notes.extend(base.notes)
    factor = 1.0
    if t_wall_K is None:
        notes.append("T_wall not supplied; Sieder-Tate correction not applied")
    else:
        bulk = evaluate_coolant_state(cid, t_bulk_K, pressure_Pa)
        wall = evaluate_coolant_state(cid, t_wall_K, pressure_Pa)
        flags.extend(f for f in bulk.flags if f not in flags)
        flags.extend(f for f in wall.flags if f not in flags)
        if method == "viscosity_ratio":
            if bulk.mu is None or wall.mu is None:
                notes.append("wall or bulk viscosity unavailable; Sieder-Tate not applied")
            else:
                factor = sieder_tate_factor(mu_bulk=bulk.mu, mu_wall=wall.mu, method=method)
        else:
            if bulk.Pr is None or wall.Pr is None:
                notes.append("wall or bulk Prandtl unavailable; Sieder-Tate not applied")
            else:
                factor = sieder_tate_factor(pr_bulk=bulk.Pr, pr_wall=wall.Pr, method=method)
    if geometry != "circular_tube":
        flags.append(
            ValidityFlag(
                SIEDER_TATE_ID,
                "geometry",
                0.0,
                "H1/H2 approved for circular tubes; annular D_h application is flagged",
            )
        )
        notes.append(
            "annular channel evaluated with hydraulic diameter; no approved annular Nu correlation"
        )
    nu = base.nusselt * factor
    corr = list(base.correlations) + [SIEDER_TATE_ID]
    htc = None
    if coolant_k_W_mK is not None and hydraulic_diameter_m is not None:
        htc = nu * _pos("coolant_k_W_mK", coolant_k_W_mK) / _pos(
            "hydraulic_diameter_m", hydraulic_diameter_m
        )
    return MoltenSaltNusseltResult(
        nusselt=nu,
        nusselt_uncorrected=base.nusselt,
        regime=base.regime,
        reynolds=base.reynolds,
        prandtl=base.prandtl,
        sieder_tate_factor=factor,
        sieder_tate_method=method,
        correlations=tuple(corr),
        heat_transfer_coefficient_W_m2K=htc,
        flags=tuple(flags),
        notes=tuple(dict.fromkeys(notes)),
        details={"melting_point_K": MELTING_POINT_K[cid]},
    )


@dataclass(frozen=True)
class FuelSaltGenerationResult:
    wall_minus_bulk_K: float | None
    poppendiek_F: float | None
    available: bool
    reason: str
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "wall_minus_bulk_K": self.wall_minus_bulk_K,
            "poppendiek_F": self.poppendiek_F,
            "available": self.available,
            "reason": self.reason,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
        }


def fuel_salt_internal_generation(
    *,
    reynolds: float,
    volumetric_generation_W_m3: float,
    radius_m: float,
    conductivity_W_mK: float | None,
    wall_heat_flux_W_m2: float = 0.0,
    geometry: str = "circular_tube",
) -> FuelSaltGenerationResult:
    """Analytic internal-generation wall-to-bulk difference for fuel salt."""
    notes = [
        "Poppendiek ORNL-1395 Eq. (15); adiabatic F=1 gives T_w - T_b = q''' R^2 / (16 k)",
        (
            "M4-T01 example text 11 q''' R^2 / (48 k) is the no-generation laminar wall-flux "
            "factor and is not the adiabatic-wall generation solution"
        ),
    ]
    if geometry != "circular_tube":
        return FuelSaltGenerationResult(
            None,
            None,
            False,
            "no approved analytic generation solution for non-circular channels",
            notes=tuple(notes),
        )
    if reynolds > LAMINAR_RE_MAX:
        return FuelSaltGenerationResult(
            None,
            None,
            False,
            "Poppendiek turbulent generation result is graphical (ORNL-1395 Fig. 6); "
            "no closed cited formula is staged",
            flags=(
                ValidityFlag(GENERATION_ID, "Re", float(reynolds), f"Re <= {LAMINAR_RE_MAX} for Eq. (15)"),
            ),
            notes=tuple(notes),
        )
    if conductivity_W_mK is None:
        return FuelSaltGenerationResult(
            None,
            None,
            False,
            "fuel-salt conductivity unavailable; generation temperature difference refused",
            notes=tuple(notes),
        )
    f_val = poppendiek_F(volumetric_generation_W_m3, radius_m, wall_heat_flux_W_m2)
    dt = poppendiek_wall_minus_bulk_K(
        volumetric_generation_W_m3,
        radius_m,
        conductivity_W_mK,
        wall_heat_flux_W_m2=wall_heat_flux_W_m2,
    )
    return FuelSaltGenerationResult(dt, f_val, True, "Poppendiek Eq. (15)", notes=tuple(notes))


@dataclass(frozen=True)
class MoltenSaltAxialCellResult:
    axial_zone: int
    Q_W: float
    T_bulk_K: float | None
    reynolds: float | None
    nusselt: float | None
    heat_transfer_coefficient_W_m2K: float | None
    T_wall_K: float | None
    generation_wall_minus_bulk_K: float | None
    frozen: bool
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["flags"] = [f.as_dict() for f in self.flags]
        d["notes"] = list(self.notes)
        return d


@dataclass(frozen=True)
class MoltenSaltChannelResult:
    channel_id: str
    coolant_id: str
    available: bool
    unavailable_reason: str | None
    cells: tuple[MoltenSaltAxialCellResult, ...]
    pressure_drop: ChannelPressureDrop | None
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    usable_for_final_margins: bool = True
    margin_usability_reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "channel_id": self.channel_id,
            "coolant_id": self.coolant_id,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "cells": [c.as_dict() for c in self.cells],
            "pressure_drop": None if self.pressure_drop is None else self.pressure_drop.as_dict(),
            "out_of_validity_range": len(self.flags) > 0,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "margin_usability_reasons": list(self.margin_usability_reasons),
        }


def solve_molten_salt_channel(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    *,
    coolant_id: str,
    mass_flow_kg_s: float,
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    relative_roughness: float | None = None,
    form_losses: Sequence[Mapping[str, Any]] | None = None,
    wall_boundary: str | None = None,
    wall_heat_flux_W_m2: float | None = None,
    sieder_tate_method: str = "viscosity_ratio",
    elevation_scale: float = 1.0,
) -> MoltenSaltChannelResult:
    """Axial molten-salt channel solution. FLiBe-UF4 properties are refused."""
    cid = salt_coolant_id(coolant_id)
    if cid == "FLiBe-UF4":
        try:
            evaluate_coolant_state("FLiBe-UF4", inlet_temperature_K, inlet_pressure_Pa)
        except SourceCoefficientsUnavailableError as exc:
            return MoltenSaltChannelResult(
                channel_id=channel_id,
                coolant_id="FLiBe-UF4",
                available=False,
                unavailable_reason=str(exc),
                cells=(),
                pressure_drop=None,
                notes=("pure FLiBe values are not substituted",),
                usable_for_final_margins=False,
                margin_usability_reasons=("FLiBe-UF4 properties unavailable",),
            )
    m_dot = _pos("mass_flow_kg_s", mass_flow_kg_s)
    elev_scale = require_elevation_scale(elevation_scale)
    t_in = _pos("inlet_temperature_K", inlet_temperature_K)
    p_in = _pos("inlet_pressure_Pa", inlet_pressure_Pa)
    cells = sorted((c for c in mesh.cells if c.channel_id == channel_id), key=lambda c: c.axial_zone)
    if not cells:
        raise KeyError(f"channel_id {channel_id!r} has no cells in the TH mesh")
    col = mesh.column_by_id()[channel_id]
    r_in = float(col.radial_position.get("r_inner_cm", 0.0) or 0.0)
    circular = r_in == 0.0
    geom = "circular_tube" if circular else "annulus"
    fuel_bearing = bool(col.extra.get("fuel_bearing"))
    if fuel_bearing and wall_boundary is None and wall_heat_flux_W_m2 is None:
        raise MoltenSaltInputError(
            "fuel-salt channel requires explicit wall_boundary='adiabatic' or wall_heat_flux_W_m2"
        )
    if wall_boundary == "adiabatic":
        q_wall = 0.0
    elif wall_heat_flux_W_m2 is not None:
        q_wall = float(wall_heat_flux_W_m2)
    else:
        q_wall = None

    lookup = power.cell_lookup()
    inlet = evaluate_coolant_state(cid, t_in, p_in)
    if inlet.h is None:
        raise MoltenSaltInputError(f"inlet enthalpy undefined for {cid}")
    flags: list[ValidityFlag] = list(inlet.flags)
    notes: list[str] = []
    reasons: list[str] = []
    usable = inlet.usable_for_final_margins and power.usable_for_final_margins
    fl_in = freezing_flag(cid, t_in)
    if fl_in is not None:
        flags.append(fl_in)
        usable = False
        reasons.append("inlet temperature below cited melting point")
    flow_area = cells[0].flow_area_m2
    g_flux = m_dot / flow_area
    h_cursor = inlet.h
    results: list[MoltenSaltAxialCellResult] = []
    segments: list[PressureDropSegment] = []
    radius_m = cells[0].hydraulic_diameter_m / 2.0 if circular else None
    for c in cells:
        mp = lookup.get((channel_id, c.axial_zone))
        if mp is None:
            raise KeyError(f"mapped power missing for ({channel_id!r}, axial_zone={c.axial_zone})")
        h_in = h_cursor
        h_out = h_in + mp.Q_W / m_dot
        h_mid = 0.5 * (h_in + h_out)
        h_cursor = h_out
        t_mid = T_from_h(cid, h_mid, p_in)
        cflags: list[ValidityFlag] = list(t_mid.flags)
        cnotes: list[str] = []
        tb = t_mid.temp_K
        re = nu = htc = t_w = dt_gen = None
        frozen = False
        if tb is not None:
            flb = freezing_flag(cid, tb)
            if flb is not None:
                cflags.append(flb)
                frozen = True
            st = evaluate_coolant_state(cid, tb, p_in)
            cflags.extend(f for f in st.flags if f not in cflags)
            q_flux = (
                q_wall
                if q_wall is not None
                else (mp.Q_W / c.heated_area_m2 if c.heated_area_m2 > 0.0 else 0.0)
            )
            if st.rho and st.mu and st.k and st.Pr:
                d_h = c.hydraulic_diameter_m
                re = g_flux * d_h / st.mu
                tw_guess = tb + 1.0
                nr = None
                for _ in range(16):
                    nr = molten_salt_nusselt(
                        re,
                        st.Pr,
                        coolant_id=cid,
                        t_bulk_K=tb,
                        t_wall_K=tw_guess,
                        pressure_Pa=p_in,
                        method=sieder_tate_method,
                        coolant_k_W_mK=st.k,
                        hydraulic_diameter_m=d_h,
                        geometry=geom,
                    )
                    htc = nr.heat_transfer_coefficient_W_m2K
                    t_new = tb + (q_flux / htc if htc and not fuel_bearing else 0.0)
                    if fuel_bearing and radius_m is not None and st.k:
                        q3 = mp.Q_W / c.heat_source_volume_m3 if c.heat_source_volume_m3 > 0 else 0.0
                        if q3 == 0.0:
                            dt_gen = 0.0
                            t_new = tb
                        else:
                            gen = fuel_salt_internal_generation(
                                reynolds=re,
                                volumetric_generation_W_m3=q3,
                                radius_m=radius_m,
                                conductivity_W_mK=st.k,
                                wall_heat_flux_W_m2=0.0 if q_wall is None else q_wall,
                                geometry=geom,
                            )
                            dt_gen = gen.wall_minus_bulk_K
                            cflags.extend(f for f in gen.flags if f not in cflags)
                            cnotes.extend(gen.notes)
                            if not gen.available:
                                usable = False
                                reasons.append(f"axial zone {c.axial_zone}: {gen.reason}")
                            t_new = tb + (dt_gen or 0.0)
                        if q_wall not in (None, 0.0) and htc:
                            t_new = t_new + q_wall / htc
                        if abs(t_new - tw_guess) < 1e-8:
                            tw_guess = t_new
                            break
                        tw_guess = t_new
                        continue
                    if abs(t_new - tw_guess) < 1e-8:
                        tw_guess = t_new
                        break
                    tw_guess = t_new
                assert nr is not None
                nu, t_w = nr.nusselt, tw_guess
                cflags.extend(f for f in nr.flags if f not in cflags)
                cnotes.extend(nr.notes)
                if t_w is not None:
                    flw = freezing_flag(cid, t_w)
                    if flw is not None:
                        cflags.append(flw)
                        frozen = True
                segments.append(
                    PressureDropSegment(
                        length_m=c.dz_m,
                        dz_m=((c.z_top_cm - c.z_bottom_cm) / 100.0) * elev_scale,
                        hydraulic_diameter_m=d_h,
                        rho=st.rho,
                        mu=st.mu,
                    )
                )
        for fl in cflags:
            if fl not in flags:
                flags.append(fl)
        if cflags:
            usable = False
            reasons.append(f"axial zone {c.axial_zone}: out_of_validity_range flags present")
        results.append(
            MoltenSaltAxialCellResult(
                axial_zone=c.axial_zone,
                Q_W=mp.Q_W,
                T_bulk_K=tb,
                reynolds=re,
                nusselt=nu,
                heat_transfer_coefficient_W_m2K=htc,
                T_wall_K=t_w,
                generation_wall_minus_bulk_K=dt_gen,
                frozen=frozen,
                flags=tuple(cflags),
                notes=tuple(dict.fromkeys(cnotes)),
            )
        )

    dp_result = None
    if form_losses is not None and relative_roughness is not None and len(segments) == len(cells):
        dp_result = channel_pressure_drop(
            channel_id,
            segments,
            m_dot,
            flow_area,
            geometry="pipe",
            relative_roughness=relative_roughness,
            form_losses=form_losses,
            rho_in=inlet.rho,
            rho_out=segments[-1].rho,
        )
        for fl in dp_result.flags:
            if fl not in flags:
                flags.append(fl)
    if flags:
        usable = False
    return MoltenSaltChannelResult(
        channel_id=channel_id,
        coolant_id=cid,
        available=True,
        unavailable_reason=None,
        cells=tuple(results),
        pressure_drop=dp_result,
        flags=tuple(flags),
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
        margin_usability_reasons=tuple(dict.fromkeys(reasons)),
    )
