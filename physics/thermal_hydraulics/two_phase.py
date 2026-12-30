"""Two-phase quality, void fraction, pressure drop and boiling channel solver (M4-T08).

Approved relations:
- Equilibrium quality x_e = (h - h_f) / h_fg from the axial energy balance.
- TP-SAHA-ZUBER-1974-OSV: onset of significant void. The criterion as coded in
  RELAP5/MOD3 Code Manual Volume 4, NUREG/CR-5535, Section 4.5, and in
  Salko et al. (2023), CTF Theory Manual Version 4.4, Eqs. (501)-(502):
    Pe = G D_h cp_f / k_f
    Pe <= 70000: Nu' = q'' D_h / (k_f (T_sat - T_bulk)) = 455
    Pe >  70000: St' = q'' / (G cp_f (T_sat - T_bulk)) = 0.0065
  The original Saha and Zuber (1974) paper was not retrieved, so its numeric
  validity ranges were not transcribed. Evaluations carry that unavailability
  and are not usable for final margins.
- TP-CHEXAL-LELLOUCHE-1992-VOID: drift-flux void fraction. The implemented
  equations and Appendix A sample problems are Chexal and Lellouche,
  EPRI NP-3989-SR Revision 1 (September 1986). Astra formally approved that
  1986 EPRI source on 29 December 2026 for vertical LWR steam-water boiling
  channels. The 1992 journal paper Nucl. Technol. 98:116-130 was not retrieved
  and is not claimed for the implemented equations. RELAP5/MOD3 documents
  later modifications (NSAC-139); those modifications are not used because
  the modified equation pages were not verified against a retrieved source.
  HEM is not used for void or buoyancy.
- TP-FRIEDEL-1979: two-phase friction multiplier phi_lo^2, as given in
  IAEA (2024), Sodium Coolant Handbook, IAEAL 24-01660, Section 4.2.1.11,
  Eqs. (571)-(575). Approved limit mu_l/mu_g < 1000. Valid for horizontal and
  vertical upward flow.

Subcooled flow quality after OSV is not given by an approved relation, so void
fraction and Friedel pressure drop are refused in that region.

D2O: Chexal-Lellouche as retrieved is a steam-water correlation. D2O void and
two-phase pressure drop are refused. D2O saturation properties remain available
from CoolProp HeavyWater (M4-T04).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import ValidityFlag
from physics.thermal_hydraulics.boiling import BoilingZoneResult, evaluate_boiling_zone
from physics.thermal_hydraulics.coolant_properties import (
    T_from_h,
    evaluate_coolant_state,
    saturation_properties,
)
from physics.thermal_hydraulics.forced_convection import channel_geometry_from_mesh
from physics.thermal_hydraulics.friction import (
    STANDARD_GRAVITY_M_S2,
    bare_rod_bundle_friction_factor,
    churchill_friction_factor,
    friction_pressure_drop_Pa,
    require_elevation_scale,
)
from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField

SAHA_ID = "TP-SAHA-ZUBER-1974-OSV"
CHEXAL_ID = "TP-CHEXAL-LELLOUCHE-1992-VOID"
FRIEDEL_ID = "TP-FRIEDEL-1979"

PE_OSV_SWITCH = 70000.0
NU_OSV = 455.0
ST_OSV = 0.0065
FRIEDEL_MU_RATIO_MAX = 1000.0

# Exact unit definitions used only to compare EPRI NP-3989-SR Appendix A sample problems.
PSI_TO_PA = 6894.757293168
FT_TO_M = 0.3048


class TwoPhaseInputError(ValueError):
    """Raised when two-phase inputs are missing or physically invalid."""


class TwoPhaseUnavailableError(RuntimeError):
    """Raised when a two-phase evaluation is refused."""


def _pos(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise TwoPhaseInputError(f"{name} must be positive and finite, got {value}")
    return value


def equilibrium_quality(enthalpy_J_kg: float, h_f_J_kg: float, h_fg_J_kg: float) -> float:
    """Thermodynamic equilibrium quality (h - h_f) / h_fg."""
    h_fg = _pos("h_fg_J_kg", h_fg_J_kg)
    return (float(enthalpy_J_kg) - float(h_f_J_kg)) / h_fg


@dataclass(frozen=True)
class OsvResult:
    peclet: float
    regime: str
    delta_T_sub_OSV_K: float
    equilibrium_quality_OSV: float
    bulk_temperature_OSV_K: float
    osv_reached: bool
    flags: tuple[ValidityFlag, ...]
    notes: tuple[str, ...]
    usable_for_final_margins: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "peclet": self.peclet,
            "regime": self.regime,
            "delta_T_sub_OSV_K": self.delta_T_sub_OSV_K,
            "equilibrium_quality_OSV": self.equilibrium_quality_OSV,
            "bulk_temperature_OSV_K": self.bulk_temperature_OSV_K,
            "osv_reached": self.osv_reached,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
        }


def saha_zuber_osv(
    *,
    heat_flux_W_m2: float,
    mass_flux_kg_m2_s: float,
    hydraulic_diameter_m: float,
    cp_f_J_kgK: float,
    k_f_W_mK: float,
    h_fg_J_kg: float,
    t_sat_K: float,
    bulk_temperature_K: float,
    coolant_id: str = "H2O",
) -> OsvResult:
    """Saha-Zuber onset of significant void at the local heat flux and mass flux."""
    if coolant_id != "H2O":
        raise TwoPhaseUnavailableError(
            f"Saha-Zuber OSV is implemented for H2O; {coolant_id} is refused"
        )
    q = float(heat_flux_W_m2)
    g = _pos("mass_flux_kg_m2_s", mass_flux_kg_m2_s)
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    cp = _pos("cp_f_J_kgK", cp_f_J_kgK)
    k = _pos("k_f_W_mK", k_f_W_mK)
    h_fg = _pos("h_fg_J_kg", h_fg_J_kg)
    pe = g * d_h * cp / k
    notes = [
        "Saha and Zuber (1974) numeric validity ranges were not transcribed because the original paper was not retrieved; this evaluation is not usable for final margins",
    ]
    flags = (
        ValidityFlag(
            SAHA_ID,
            "validity_range",
            pe,
            "unavailable: Saha and Zuber (1974) ranges not retrieved",
        ),
    )
    if pe <= PE_OSV_SWITCH:
        regime = "thermally_controlled"
        # Nu' = q D / (k dT) = 455 => dT = q D / (455 k)
        dt = q * d_h / (NU_OSV * k) if q > 0.0 else 0.0
    else:
        regime = "hydrodynamically_controlled"
        # St' = q / (G cp dT) = 0.0065 => dT = q / (0.0065 G cp)
        dt = q / (ST_OSV * g * cp) if q > 0.0 else 0.0
    t_osv = t_sat_K - dt
    x_osv = -cp * dt / h_fg
    reached = bulk_temperature_K >= t_osv
    return OsvResult(
        peclet=pe,
        regime=regime,
        delta_T_sub_OSV_K=dt,
        equilibrium_quality_OSV=x_osv,
        bulk_temperature_OSV_K=t_osv,
        osv_reached=reached,
        flags=flags,
        notes=tuple(notes),
        usable_for_final_margins=False,
    )


@dataclass(frozen=True)
class VoidFractionResult:
    void_fraction: float | None
    distribution_parameter_C0: float | None
    drift_velocity_m_s: float | None
    flags: tuple[ValidityFlag, ...]
    notes: tuple[str, ...]
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def usable_for_final_margins(self) -> bool:
        return self.void_fraction is not None and not self.flags

    def as_dict(self) -> dict[str, Any]:
        return {
            "void_fraction": self.void_fraction,
            "distribution_parameter_C0": self.distribution_parameter_C0,
            "drift_velocity_m_s": self.drift_velocity_m_s,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "details": dict(self.details),
        }


def _chexal_parameters(
    alpha: float,
    *,
    pressure_Pa: float,
    p_crit_Pa: float,
    diameter_m: float,
    j_f: float,
    j_g: float,
    rho_f: float,
    rho_g: float,
    mu_f: float,
    mu_g: float,
    sigma: float,
) -> tuple[float, float, dict[str, float]]:
    re_f = rho_f * j_f * diameter_m / mu_f
    re_g = rho_g * j_g * diameter_m / mu_g
    re = re_g if (re_g > re_f or re_g < 0.0) else re_f
    a1 = 1.0 / (1.0 + math.exp(-re / 60000.0))
    b1 = min(0.8, a1)
    k0 = b1 + (1.0 - b1) * ((rho_g / rho_f) ** 0.25)
    c1 = 4.0 * p_crit_Pa**2 / (pressure_Pa * (p_crit_Pa - pressure_Pa))
    # L(alpha, P)
    if abs(c1) < 1.0e-14:
        ell = alpha
    else:
        ell = (1.0 - math.exp(-c1 * alpha)) / (1.0 - math.exp(-c1))
    r = (1.0 + 1.57 * rho_g / rho_f) / (1.0 - b1)
    c0 = ell / (k0 + (1.0 - k0) * (alpha**r))

    c5 = math.sqrt(150.0 * rho_g / rho_f)
    if c5 >= 1.0:
        c2 = 1.0
    else:
        c6 = c5 / (1.0 - c5)
        c2 = 1.0 / (1.0 - math.exp(-c6))
    d2 = 0.3 * FT_TO_M
    c7 = (d2 / diameter_m) ** 0.6
    if c7 >= 1.0:
        c4 = 1.0
    else:
        c8 = c7 / (1.0 - c7)
        c4 = 1.0 / (1.0 - math.exp(-c8))

    if re_g >= 0.0:
        k1 = b1
    else:
        k1 = min(0.65, 0.5 * math.exp(abs(re_g) / 4000.0))

    d1 = 0.125 * FT_TO_M
    if j_f >= 0.0 and j_g >= 0.0:
        c3 = max(0.50, 2.0 * math.exp(-abs(re_f) / 60000.0))
        flow = "upflow"
    elif j_f < 0.0 and j_g < 0.0:
        c3 = (
            2.0
            * math.exp((abs(re_f) / 350000.0) ** 0.4)
            - 1.75 * (abs(re_f) ** 0.03) * math.exp(-abs(re_f) / 50000.0 * (d1 / diameter_m) ** 2)
            + (d1 / diameter_m) ** 0.25 * (abs(re_f) ** 0.001)
        )
        flow = "downflow"
    else:
        # Countercurrent C3 depends on the CCFL construction in EPRI Section 3.
        # That construction is not evaluated here.
        raise TwoPhaseUnavailableError(
            "Chexal-Lellouche countercurrent C3 requires the EPRI CCFL construction, "
            "which is not evaluated in M4-T08"
        )

    v_gj = (
        1.41
        * (((rho_f - rho_g) * sigma * STANDARD_GRAVITY_M_S2 / (rho_f**2)) ** 0.25)
        * ((1.0 - alpha) ** k1)
        * c2
        * c3
        * c4
    )
    details = {
        "Re_f": re_f,
        "Re_g": re_g,
        "C0": c0,
        "Vgj_m_s": v_gj,
        "C2": c2,
        "C3": c3,
        "C4": c4,
        "K1": k1,
        "B1": b1,
        "flow": flow,
    }
    return c0, v_gj, details


def chexal_lellouche_void_fraction(
    *,
    pressure_Pa: float,
    hydraulic_diameter_m: float,
    superficial_liquid_velocity_m_s: float,
    superficial_vapor_velocity_m_s: float,
    rho_f: float,
    rho_g: float,
    mu_f: float,
    mu_g: float,
    sigma: float,
    p_crit_Pa: float,
    coolant_id: str = "H2O",
    vertical: bool = True,
) -> VoidFractionResult:
    """Chexal-Lellouche void fraction from EPRI NP-3989-SR Rev. 1."""
    notes = [
        "Equations and Appendix A samples are from EPRI NP-3989-SR Revision 1 (1986).",
        (
            "Astra formal approval 2026-12-29: EPRI NP-3989-SR Revision 1 (1986) is the "
            "approved Chexal-Lellouche source for vertical LWR steam-water boiling channels. "
            "The 1992 journal paper Nucl. Technol. 98:116-130 was not retrieved and is not "
            "claimed for the implemented equations."
        ),
    ]
    flags: list[ValidityFlag] = []
    if coolant_id != "H2O":
        raise TwoPhaseUnavailableError(
            f"Chexal-Lellouche void fraction is implemented for H2O steam-water; {coolant_id} is refused"
        )
    if not vertical:
        flags.append(ValidityFlag(CHEXAL_ID, "orientation", 0.0, "vertical flow"))
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    # EPRI NP-3989-SR Rev. 1 compares pipes up to 18 in. 18 in = 0.4572 m.
    if d_h > 0.4572:
        flags.append(
            ValidityFlag(
                CHEXAL_ID,
                "hydraulic_diameter_m",
                d_h,
                "<= 18 in (0.4572 m), EPRI NP-3989-SR Rev. 1 comparison range",
            )
        )
    if pressure_Pa >= p_crit_Pa:
        return VoidFractionResult(
            None,
            None,
            None,
            tuple(flags),
            tuple(notes + ["pressure is at or above the critical pressure"]),
        )
    j_f = float(superficial_liquid_velocity_m_s)
    j_g = float(superficial_vapor_velocity_m_s)
    j = j_f + j_g

    def residual(alpha: float) -> float:
        c0, v_gj, _ = _chexal_parameters(
            alpha,
            pressure_Pa=pressure_Pa,
            p_crit_Pa=p_crit_Pa,
            diameter_m=d_h,
            j_f=j_f,
            j_g=j_g,
            rho_f=rho_f,
            rho_g=rho_g,
            mu_f=mu_f,
            mu_g=mu_g,
            sigma=sigma,
        )
        return alpha * (c0 * j + v_gj) - j_g

    # Bracket a root on (0, 1). alpha = 0 gives -j_g; alpha = 1 gives C0*j + Vgj - j_g.
    try:
        r0 = residual(1.0e-8)
        r1 = residual(1.0 - 1.0e-8)
    except TwoPhaseUnavailableError as exc:
        return VoidFractionResult(None, None, None, tuple(flags), tuple(notes + [str(exc)]))
    if r0 == 0.0:
        alpha = 0.0
    elif r1 == 0.0:
        alpha = 1.0
    elif r0 * r1 > 0.0:
        return VoidFractionResult(
            None,
            None,
            None,
            tuple(flags),
            tuple(notes + ["Chexal-Lellouche void residual did not change sign on (0, 1)"]),
            {"residual_low": r0, "residual_high": r1, "j_f": j_f, "j_g": j_g},
        )
    else:
        lo, hi = 1.0e-8, 1.0 - 1.0e-8
        alpha = 0.5
        for _ in range(80):
            alpha = 0.5 * (lo + hi)
            rm = residual(alpha)
            if r0 * rm <= 0.0:
                hi = alpha
            else:
                lo = alpha
                r0 = rm
            if hi - lo < 1.0e-10:
                break
    c0, v_gj, details = _chexal_parameters(
        alpha,
        pressure_Pa=pressure_Pa,
        p_crit_Pa=p_crit_Pa,
        diameter_m=d_h,
        j_f=j_f,
        j_g=j_g,
        rho_f=rho_f,
        rho_g=rho_g,
        mu_f=mu_f,
        mu_g=mu_g,
        sigma=sigma,
    )
    details.update({"j_f_m_s": j_f, "j_g_m_s": j_g, "alpha": alpha})
    return VoidFractionResult(alpha, c0, v_gj, tuple(flags), tuple(notes), details)


def superficial_velocities_from_quality(
    mass_flux_kg_m2_s: float,
    quality: float,
    rho_f: float,
    rho_g: float,
) -> tuple[float, float]:
    """j_f = G (1 - x) / rho_f, j_g = G x / rho_g."""
    g = float(mass_flux_kg_m2_s)
    x = float(quality)
    return g * (1.0 - x) / rho_f, g * x / rho_g


@dataclass(frozen=True)
class FriedelResult:
    phi_lo_squared: float | None
    dp_dz_lo_Pa_m: float | None
    dp_dz_tp_Pa_m: float | None
    flags: tuple[ValidityFlag, ...]
    notes: tuple[str, ...]
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def usable_for_final_margins(self) -> bool:
        return self.phi_lo_squared is not None and not self.flags

    def as_dict(self) -> dict[str, Any]:
        return {
            "phi_lo_squared": self.phi_lo_squared,
            "dp_dz_lo_Pa_m": self.dp_dz_lo_Pa_m,
            "dp_dz_tp_Pa_m": self.dp_dz_tp_Pa_m,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "details": dict(self.details),
        }


def _friction_factor(
    reynolds: float,
    *,
    geometry: str,
    relative_roughness: float | None,
    pitch_over_diameter: float | None,
    lattice_type: str | None,
) -> tuple[float, tuple[ValidityFlag, ...]]:
    if geometry == "pipe":
        if relative_roughness is None:
            raise TwoPhaseInputError("pipe Friedel friction requires explicit relative_roughness")
        res = churchill_friction_factor(reynolds, relative_roughness)
        return res.friction_factor, res.flags
    if geometry == "bare_rod_bundle":
        if pitch_over_diameter is None or lattice_type is None:
            raise TwoPhaseInputError(
                "bare_rod_bundle Friedel friction requires pitch_over_diameter and lattice_type"
            )
        res = bare_rod_bundle_friction_factor(reynolds, pitch_over_diameter, lattice_type)
        return res.friction_factor, res.flags
    raise TwoPhaseInputError(f"geometry must be 'pipe' or 'bare_rod_bundle', got {geometry!r}")


def friedel_two_phase_multiplier(
    *,
    quality: float,
    mass_flux_kg_m2_s: float,
    hydraulic_diameter_m: float,
    rho_f: float,
    rho_g: float,
    mu_f: float,
    mu_g: float,
    sigma: float,
    geometry: str = "pipe",
    relative_roughness: float | None = None,
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    vertical_upflow: bool = True,
) -> FriedelResult:
    """Friedel (1979) phi_lo^2 and frictional pressure gradient."""
    x = float(quality)
    g = _pos("mass_flux_kg_m2_s", mass_flux_kg_m2_s)
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    flags: list[ValidityFlag] = []
    notes = [
        "Friedel Eqs. (571)-(575) as given in IAEA (2024) Sodium Coolant Handbook, Section 4.2.1.11; friction factors from the M4-T05 approved correlations",
    ]
    mu_ratio = mu_f / mu_g
    if not (mu_ratio < FRIEDEL_MU_RATIO_MAX):
        flags.append(ValidityFlag(FRIEDEL_ID, "mu_l_over_mu_g", mu_ratio, "< 1000"))
    if not vertical_upflow:
        flags.append(
            ValidityFlag(FRIEDEL_ID, "orientation", 0.0, "horizontal or vertical upward flow")
        )
    if not (0.0 <= x <= 1.0):
        flags.append(ValidityFlag(FRIEDEL_ID, "quality", x, (0.0, 1.0)))
        return FriedelResult(None, None, None, tuple(flags), tuple(notes), {"quality": x})

    re_lo = g * d_h / mu_f
    re_go = g * d_h / mu_g
    f_lo, f_lo_flags = _friction_factor(
        re_lo,
        geometry=geometry,
        relative_roughness=relative_roughness,
        pitch_over_diameter=pitch_over_diameter,
        lattice_type=lattice_type,
    )
    f_go, f_go_flags = _friction_factor(
        re_go,
        geometry=geometry,
        relative_roughness=relative_roughness,
        pitch_over_diameter=pitch_over_diameter,
        lattice_type=lattice_type,
    )
    flags.extend(f for f in f_lo_flags if f not in flags)
    flags.extend(f for f in f_go_flags if f not in flags)
    rho_2ph = 1.0 / (x / rho_g + (1.0 - x) / rho_f)
    e_term = (1.0 - x) ** 2 + (x**2) * (f_go / f_lo) * (rho_f / rho_g)
    f_term = (x**0.78) * ((1.0 - x) ** 0.224)
    h_term = (rho_f / rho_g) ** 0.91 * (mu_g / mu_f) ** 0.19 * (1.0 - mu_g / mu_f) ** 0.7
    fr = g**2 / (STANDARD_GRAVITY_M_S2 * d_h * rho_2ph**2)
    we = g**2 * d_h / (rho_2ph * sigma)
    # At the single-phase limits the Friedel expression returns the single-phase multiplier.
    if x == 0.0:
        phi = 1.0
    elif x == 1.0:
        phi = (f_go / f_lo) * (rho_f / rho_g)
    else:
        phi = e_term + 3.24 * f_term * h_term / (fr**0.045 * we**0.035)
    dp_lo = f_lo * g**2 / (2.0 * rho_f * d_h)
    details = {
        "quality": x,
        "E": e_term,
        "F": f_term,
        "H": h_term,
        "Fr": fr,
        "We": we,
        "rho_2ph": rho_2ph,
        "f_lo": f_lo,
        "f_go": f_go,
        "Re_lo": re_lo,
        "Re_go": re_go,
        "mu_l_over_mu_g": mu_ratio,
    }
    return FriedelResult(phi, dp_lo, phi * dp_lo, tuple(flags), tuple(notes), details)


def two_phase_mixture_density(void_fraction: float, rho_f: float, rho_g: float) -> float:
    """Void-weighted density alpha*rho_g + (1-alpha)*rho_f. Not the homogeneous density."""
    a = float(void_fraction)
    return a * rho_g + (1.0 - a) * rho_f


@dataclass(frozen=True)
class BoilingChannelResult:
    channel_id: str
    coolant_id: str
    mass_flow_kg_s: float
    zones: tuple[BoilingZoneResult, ...]
    regime_map: tuple[str, ...]
    flags: tuple[ValidityFlag, ...]
    notes: tuple[str, ...]
    usable_for_final_margins: bool
    details: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "channel_id": self.channel_id,
            "coolant_id": self.coolant_id,
            "mass_flow_kg_s": self.mass_flow_kg_s,
            "zones": [z.as_dict() for z in self.zones],
            "regime_map": list(self.regime_map),
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "details": dict(self.details),
        }


def solve_channel_boiling(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    *,
    coolant_id: str,
    mass_flow_kg_s: float,
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    geometry: str = "rod_bundle",
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    relative_roughness: float | None = None,
    chf_W_m2_by_zone: Mapping[int, float] | None = None,
    post_chf_by_zone: Mapping[int, bool] | None = None,
    elevation_scale: float = 1.0,
    vertical: bool = True,
) -> BoilingChannelResult:
    """Axial boiling solution of one channel: regime, wall temperature, quality, void, dP."""
    m_dot = _pos("mass_flow_kg_s", mass_flow_kg_s)
    t_in = _pos("inlet_temperature_K", inlet_temperature_K)
    p_in = _pos("inlet_pressure_Pa", inlet_pressure_Pa)
    elev_scale = require_elevation_scale(elevation_scale)
    cells = sorted((c for c in mesh.cells if c.channel_id == channel_id), key=lambda c: c.axial_zone)
    if not cells:
        raise KeyError(f"channel_id {channel_id!r} has no cells in the TH mesh")
    lookup = power.cell_lookup()
    geo = channel_geometry_from_mesh(mesh, channel_id)
    if geometry == "rod_bundle":
        if pitch_over_diameter is None:
            pitch_over_diameter = geo["pitch_over_diameter"]
        if lattice_type is None:
            lattice_type = geo["lattice_type"]
    fr_geo = "bare_rod_bundle" if geometry == "rod_bundle" else "pipe"
    flow_area = cells[0].flow_area_m2
    g = m_dot / flow_area

    inlet = evaluate_coolant_state(coolant_id, t_in, p_in)
    if inlet.h is None:
        raise TwoPhaseInputError(f"inlet enthalpy undefined for {coolant_id}")
    h_cursor = inlet.h
    flags: list[ValidityFlag] = list(inlet.flags)
    notes: list[str] = []
    zones: list[BoilingZoneResult] = []
    zone_details: list[dict[str, Any]] = []
    usable = bool(power.usable_for_final_margins and inlet.usable_for_final_margins)
    if not power.usable_for_final_margins:
        notes.append(f"power mapping not usable for final margins: {power.margin_usability_reason}")

    p_crit = None
    if coolant_id in ("H2O", "D2O"):
        from CoolProp.CoolProp import AbstractState

        backend = "IF97::Water" if coolant_id == "H2O" else "HeavyWater"
        kind, name = (backend.split("::") + [backend])[:2] if "::" in backend else ("HEOS", backend)
        if "::" in backend:
            kind, name = backend.split("::")
        else:
            kind, name = "HEOS", backend
        p_crit = float(AbstractState(kind, name).p_critical())

    for c in cells:
        mp = lookup.get((channel_id, c.axial_zone))
        if mp is None:
            raise KeyError(f"mapped power missing for ({channel_id!r}, axial_zone={c.axial_zone})")
        h_in = h_cursor
        h_out = h_in + mp.Q_W / m_dot
        h_mid = 0.5 * (h_in + h_out)
        h_cursor = h_out
        q_flux = mp.Q_W / c.heated_area_m2 if c.heated_area_m2 > 0 else 0.0
        sat = saturation_properties(coolant_id, p_in) if coolant_id in ("H2O", "D2O") else None
        t_mid = T_from_h(coolant_id, h_mid, p_in)
        tb = t_mid.temp_K
        re = pr = kk = None
        if tb is not None and t_mid.phase != "two_phase":
            st = evaluate_coolant_state(coolant_id, tb, p_in)
            if st.rho and st.mu and st.k and st.Pr:
                re = g * c.hydraulic_diameter_m / st.mu
                pr = st.Pr
                kk = st.k
        x_eq = None
        if sat is not None and sat.value("h_f") is not None and sat.value("h_fg"):
            x_eq = equilibrium_quality(h_mid, sat.value("h_f"), sat.value("h_fg"))
        chf = None if chf_W_m2_by_zone is None else chf_W_m2_by_zone.get(c.axial_zone)
        post = False if post_chf_by_zone is None else bool(post_chf_by_zone.get(c.axial_zone, False))
        zone = evaluate_boiling_zone(
            axial_zone=c.axial_zone,
            coolant_id=coolant_id,
            pressure_Pa=p_in,
            heat_flux_W_m2=q_flux,
            mass_flux_kg_m2_s=g,
            hydraulic_diameter_m=c.hydraulic_diameter_m,
            equilibrium_quality=0.0 if x_eq is None else x_eq,
            bulk_enthalpy_J_kg=h_mid,
            reynolds=re,
            prandtl=pr,
            coolant_k_W_mK=kk,
            bulk_temperature_K=tb if t_mid.phase != "two_phase" else (sat.value("T_sat") if sat else None),
            geometry="rod_bundle" if geometry == "rod_bundle" else "tube",
            pitch_over_diameter=pitch_over_diameter,
            lattice_type=lattice_type,
            chf_W_m2=chf,
            post_chf=post,
        )
        zones.append(zone)
        flags.extend(f for f in zone.flags if f not in flags)
        notes.extend(n for n in zone.notes if n not in notes)
        if not zone.usable_for_final_margins:
            usable = False

        zdetail: dict[str, Any] = {
            "axial_zone": c.axial_zone,
            "h_mid_J_kg": h_mid,
            "equilibrium_quality": zone.equilibrium_quality,
            "flow_quality": None,
            "void_fraction": None,
            "osv": None,
            "friedel": None,
            "dp_fric_Pa": None,
            "dp_grav_Pa": None,
        }
        if coolant_id != "H2O" or sat is None:
            notes.append(f"{coolant_id}: two-phase void and Friedel pressure drop refused")
            usable = False
            zone_details.append(zdetail)
            continue

        rho_f = sat.value("rho_f")
        rho_g = sat.value("rho_g")
        mu_f = sat.value("mu_f")
        mu_g = sat.value("mu_g")
        sigma = sat.value("sigma")
        k_f = sat.value("k_f")
        cp_f = sat.value("cp_f")
        h_fg = sat.value("h_fg")
        t_sat = sat.value("T_sat")
        if None in (rho_f, rho_g, mu_f, mu_g, sigma, k_f, cp_f, h_fg, t_sat, zone.equilibrium_quality):
            notes.append(f"axial zone {c.axial_zone}: saturation properties incomplete")
            usable = False
            zone_details.append(zdetail)
            continue

        x_eq = float(zone.equilibrium_quality)
        t_bulk_for_osv = tb if tb is not None else t_sat
        osv = saha_zuber_osv(
            heat_flux_W_m2=max(q_flux, 0.0),
            mass_flux_kg_m2_s=g,
            hydraulic_diameter_m=c.hydraulic_diameter_m,
            cp_f_J_kgK=cp_f,
            k_f_W_mK=k_f,
            h_fg_J_kg=h_fg,
            t_sat_K=t_sat,
            bulk_temperature_K=t_bulk_for_osv,
            coolant_id=coolant_id,
        )
        zdetail["osv"] = osv.as_dict()
        flags.extend(f for f in osv.flags if f not in flags)
        usable = False  # Saha-Zuber ranges unavailable

        flow_quality = None
        void = None
        if x_eq < 0.0 and not osv.osv_reached:
            flow_quality = 0.0
            void = 0.0
            zdetail["flow_quality_basis"] = "before OSV, significant void is not present"
        elif x_eq < 0.0 and osv.osv_reached:
            notes.append(
                f"axial zone {c.axial_zone}: subcooled flow quality after OSV has no approved "
                "relation; void fraction and Friedel pressure drop are refused"
            )
            usable = False
        elif 0.0 <= x_eq <= 1.0:
            flow_quality = x_eq
            zdetail["flow_quality_basis"] = "saturated equilibrium quality"
        else:
            notes.append(
                f"axial zone {c.axial_zone}: equilibrium quality {x_eq} is outside [0, 1]; "
                "two-phase quality is refused"
            )
            usable = False

        zdetail["flow_quality"] = flow_quality
        if flow_quality is not None and flow_quality > 0.0 and p_crit is not None:
            j_f, j_g = superficial_velocities_from_quality(g, flow_quality, rho_f, rho_g)
            void_res = chexal_lellouche_void_fraction(
                pressure_Pa=p_in,
                hydraulic_diameter_m=c.hydraulic_diameter_m,
                superficial_liquid_velocity_m_s=j_f,
                superficial_vapor_velocity_m_s=j_g,
                rho_f=rho_f,
                rho_g=rho_g,
                mu_f=mu_f,
                mu_g=mu_g,
                sigma=sigma,
                p_crit_Pa=p_crit,
                coolant_id=coolant_id,
                vertical=vertical,
            )
            void = void_res.void_fraction
            zdetail["void"] = void_res.as_dict()
            flags.extend(f for f in void_res.flags if f not in flags)
            if not void_res.usable_for_final_margins:
                usable = False
            friedel = friedel_two_phase_multiplier(
                quality=flow_quality,
                mass_flux_kg_m2_s=g,
                hydraulic_diameter_m=c.hydraulic_diameter_m,
                rho_f=rho_f,
                rho_g=rho_g,
                mu_f=mu_f,
                mu_g=mu_g,
                sigma=sigma,
                geometry=fr_geo,
                relative_roughness=relative_roughness,
                pitch_over_diameter=pitch_over_diameter,
                lattice_type=lattice_type,
                vertical_upflow=elev_scale >= 0.0,
            )
            zdetail["friedel"] = friedel.as_dict()
            flags.extend(f for f in friedel.flags if f not in flags)
            if friedel.dp_dz_tp_Pa_m is not None:
                zdetail["dp_fric_Pa"] = friedel.dp_dz_tp_Pa_m * c.dz_m
            if not friedel.usable_for_final_margins:
                usable = False
        elif flow_quality == 0.0:
            void = 0.0
            t_fric = tb
            if t_fric is None:
                notes.append(
                    f"axial zone {c.axial_zone}: subcooled single-phase friction refused "
                    "because the zone bulk temperature is unavailable"
                )
                usable = False
            else:
                liquid = evaluate_coolant_state(coolant_id, t_fric, p_in)
                flags.extend(f for f in liquid.flags if f not in flags)
                if liquid.rho is None or liquid.mu is None:
                    notes.append(
                        f"axial zone {c.axial_zone}: subcooled single-phase friction refused "
                        "because liquid density or viscosity is unavailable"
                    )
                    usable = False
                else:
                    re_f = g * c.hydraulic_diameter_m / float(liquid.mu)
                    if fr_geo == "pipe":
                        if relative_roughness is None:
                            raise TwoPhaseInputError(
                                "pipe single-phase friction requires explicit relative_roughness"
                            )
                        fr = churchill_friction_factor(re_f, relative_roughness)
                    else:
                        if pitch_over_diameter is None or lattice_type is None:
                            raise TwoPhaseInputError(
                                "bare_rod_bundle single-phase friction requires "
                                "pitch_over_diameter and lattice_type"
                            )
                        fr = bare_rod_bundle_friction_factor(
                            re_f, pitch_over_diameter, lattice_type
                        )
                    flags.extend(f for f in fr.flags if f not in flags)
                    if fr.friction_factor is None:
                        notes.append(
                            f"axial zone {c.axial_zone}: subcooled single-phase friction "
                            "factor unavailable"
                        )
                        usable = False
                    else:
                        zdetail["dp_fric_Pa"] = friction_pressure_drop_Pa(
                            float(fr.friction_factor),
                            c.dz_m,
                            c.hydraulic_diameter_m,
                            g,
                            float(liquid.rho),
                        )
                        zdetail["friction_basis"] = (
                            "single-phase friction before onset of significant void"
                        )
                        zdetail["single_phase_reynolds"] = re_f
                        if not liquid.usable_for_final_margins:
                            usable = False

        zdetail["void_fraction"] = void
        if void is not None:
            rho_m = two_phase_mixture_density(void, rho_f, rho_g)
            zdetail["mixture_density_kg_m3"] = rho_m
            zdetail["dp_grav_Pa"] = (
                rho_m
                * STANDARD_GRAVITY_M_S2
                * ((c.z_top_cm - c.z_bottom_cm) / 100.0)
                * elev_scale
            )
            zdetail["elevation_density_basis"] = "void-weighted, not HEM"
        zone_details.append(zdetail)

    if flags:
        usable = False
    return BoilingChannelResult(
        channel_id=channel_id,
        coolant_id=coolant_id,
        mass_flow_kg_s=m_dot,
        zones=tuple(zones),
        regime_map=tuple(z.regime for z in zones),
        flags=tuple(flags),
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
        details={"zones": zone_details, "mass_flux_kg_m2_s": g, "inlet_pressure_Pa": p_in},
    )
