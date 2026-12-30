"""Natural and mixed circulation: closed-loop buoyancy balance and mixed convection (M4-T09).

Approved records (data/thermal_hydraulics/approved_correlations.json, Nuclear engineer
pre-M4 sign-off item 8):
- NC-LOOP-MOMENTUM-BALANCE: steady closed-loop integral of rho g dz balanced by
  friction and local form losses, with local densities. Missing loop geometry blocks
  the calculation. Parallel channels share equal pressure drop.
- NC-CHURCHILL-CHU-1975: Churchill and Chu (1975) natural-convection Nusselt number
  for Nu_N when Ri > 10.0 and in the mixed-convection combination. Secondary
  transcription: the original 1975 paper was not retrieved.
- MC-CHURCHILL-1977-COMBINATION: Ri = Gr / Re^2; forced Ri < 0.1 -> Nu_F;
  mixed 0.1 <= Ri <= 10.0 -> Churchill (1977) n = 3 combination; natural Ri > 10.0
  -> Nu_N. Churchill (1977) is a secondary transcription; the original paper was
  not retrieved. Assisting (Nu_F^3 + Nu_N^3)^(1/3); opposing (|Nu_F^3 - Nu_N^3|)^(1/3)
  floored at max(Nu_laminar, 0.5 Nu_N) with an opposing-buoyancy degradation warning.
- F3 Churchill (1977) and F8 Idelchik form losses, reused from M4-T05.
- Two-phase natural circulation uses M4-T08 Friedel (1979) friction, Chexal-Lellouche
  void fraction and void-weighted elevation density. HEM is not used for buoyancy.

Churchill and Chu (1975) original paper was not retrieved. The all-Rayleigh form
implemented here is the transcription in the retrieved Chapter 9 free-convection notes
(vertical plate, Eq. 9.6), which attributes the relation to Churchill and Chu:
    Nu = {0.825 + 0.387 Ra^(1/6) / [1 + (0.492/Pr)^(9/16)]^(8/27)}^2
Those notes state that the Churchill and Chu relation is most accurate for
10^-1 < Ra_L < 10^9. Gr_L = g beta (T_s - T_inf) L_c^3 / nu^2 and Ra_L = Gr_L Pr are
the definitions in the same notes (Eqs. 9.1 and 9.3). For liquids, beta is computed
from density, beta = -(1/rho) d rho / dT, not from a tabulated expansion coefficient.

Friction, form-loss, elevation and parallel-channel solvers are reused from
physics/thermal_hydraulics/friction.py. Forced-convection Nu_F reuses M4-T05
single_phase_nusselt for H2O and D2O and M4-T06 liquid_metal_nusselt for Na, Pb, LBE
and NaK-78. Gas Nu_F reuses M4-T07 gas_nusselt for He and CO2/sCO2. Molten-salt Nu_F
reuses M4-T07 molten_salt_nusselt for FLiBe and FLiNaK. FLiBe-UF4 keeps the T07
property refusal.

Out-of-range rule: evaluate the cited expression, flag out_of_validity_range with
correlation, variable, value and cited range, and set usable_for_final_margins False.
Missing explicit inputs raise MissingTHInputError. Nothing is defaulted.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import ValidityFlag
from physics.thermal_hydraulics.coolant_properties import (
    coolant_validity_ranges,
    evaluate_coolant_state,
    resolve_coolant_id,
    saturation_properties,
    saturation_temperature_K,
)
from physics.thermal_hydraulics.forced_convection import (
    UNIFORM_HEAT_FLUX,
    laminar_tube_nusselt,
    single_phase_nusselt,
)
from physics.thermal_hydraulics.friction import (
    DEFAULT_GRAVITY_DIRECTION,
    STANDARD_GRAVITY_M_S2,
    ChannelPressureDrop,
    ParallelChannelFlowDistribution,
    bare_rod_bundle_friction_factor,
    channel_is_vertical_to_gravity,
    churchill_friction_factor,
    elevation_scale_factor,
    form_loss_pressure_drop_Pa,
    friction_pressure_drop_Pa,
    normalize_gravity_direction,
    solve_parallel_channel_flow,
    validate_inclination_from_vertical_deg,
)
from physics.thermal_hydraulics.gas_regime import gas_nusselt
from physics.thermal_hydraulics.inputs import (
    MissingTHInputError,
    require_form_loss_coefficients,
    require_natural_circulation_loop,
    require_surface_roughness_m,
)
from physics.thermal_hydraulics.liquid_metal import (
    LIQUID_METAL_COOLANTS,
    liquid_metal_nusselt,
)
from physics.thermal_hydraulics.molten_salt import molten_salt_nusselt
from physics.thermal_hydraulics.two_phase import (
    TwoPhaseUnavailableError,
    chexal_lellouche_void_fraction,
    friedel_two_phase_multiplier,
    superficial_velocities_from_quality,
    two_phase_mixture_density,
)

LOOP_ID = "NC-LOOP-MOMENTUM-BALANCE"
CHURCHILL_CHU_ID = "NC-CHURCHILL-CHU-1975"
MIXED_ID = "MC-CHURCHILL-1977-COMBINATION"

RI_FORCED_UPPER = 0.1
RI_NATURAL_LOWER = 10.0
COMBINATION_EXPONENT_N = 3
OPPOSING_NATURAL_FRACTION = 0.5

# Retrieved Chapter 9 notes: Churchill and Chu form most accurate for 1e-1 < Ra_L < 1e9.
CHURCHILL_CHU_RA_MOST_ACCURATE = (1.0e-1, 1.0e9)

WATER_COOLANTS = ("H2O", "D2O")
GAS_COOLANTS = ("He", "CO2")
SALT_COOLANTS = ("FLiBe", "FLiNaK")
UNVALIDATED_LOOP_SOLVER_FLAG = "unvalidated loop solver"

# Astra formal approval, 29 December 2026: Nuclear engineer scoped criterion.
# Single-phase uniform-diameter loops inside the IAEA-TECDOC-1474 Annex 13
# uniform-diameter database, wholly laminar or wholly turbulent, agree with
# Eqs. (20)/(21) within 2 percent. The 2 percent bound is the approved
# criterion; it is not a published Annex 13 or BARC tolerance.
ANNEX13_DATABASE_DIAMETER_M = (0.006, 0.040)
ANNEX13_DATABASE_HEIGHT_M = (0.38, 2.3)
ANNEX13_LAMINAR_RE_MAX = 2300.0
ANNEX13_TURBULENT_RE_MIN = 4000.0
ANNEX13_SCOPED_AGREEMENT_RELATIVE = 0.02
ANNEX13_SCOPED_CRITERION = (
    "Astra approved 2026-12-29: for single-phase uniform-diameter loops inside "
    "the IAEA-TECDOC-1474 Annex 13 uniform-diameter database "
    "(D = 6-40 mm, H = 0.38-2.3 m), wholly laminar (every segment Re <= 2300) "
    "or wholly turbulent (every segment Re >= 4000), the coupled solver Reynolds "
    "number agrees with Annex 13 Eq. (20) or Eq. (21) within 2 percent, with N_G "
    "from Eq. (23) and the friction factor evaluated at the correlation Reynolds "
    "number. Transition-regime, two-phase, non-uniform-diameter, and "
    "out-of-database loops remain unvalidated_loop_solver and not usable for "
    "final margins. BARC/2001/E/034 Table A-3.4 scatter is reported separately "
    "and is not the pass/fail set."
)

CLOSED_LOOP_ELEVATION_TOLERANCE_M = 1.0e-9
DEFAULT_BISECTION_RELATIVE_TOLERANCE = 1.0e-10
DEFAULT_BISECTION_MAX_ITERATIONS = 80


class NaturalCirculationInputError(ValueError):
    """Raised when natural-circulation inputs are physically invalid."""


class NaturalCirculationUnavailableError(RuntimeError):
    """Raised when a natural-circulation evaluation is refused."""


def _pos(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise NaturalCirculationInputError(f"{name} must be positive and finite, got {value}")
    return value


def _finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise NaturalCirculationInputError(f"{name} must be finite, got {value}")
    return value


def _flag_range(
    correlation: str, variable: str, value: float, lo: float, hi: float
) -> ValidityFlag | None:
    if value < lo or value > hi:
        return ValidityFlag(correlation, variable, value, (lo, hi))
    return None


# --------------------------------------------------------------------------------------
# Natural convection and mixed convection
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class NaturalConvectionNusseltResult:
    nusselt: float
    rayleigh: float
    prandtl: float
    correlation_id: str
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def out_of_validity_range(self) -> bool:
        return len(self.flags) > 0

    @property
    def usable_for_final_margins(self) -> bool:
        return not self.flags

    def as_dict(self) -> dict[str, Any]:
        return {
            "nusselt": self.nusselt,
            "rayleigh": self.rayleigh,
            "prandtl": self.prandtl,
            "correlation_id": self.correlation_id,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


def churchill_chu_nusselt(rayleigh: float, prandtl: float) -> NaturalConvectionNusseltResult:
    """Churchill and Chu (1975) vertical-plate Nusselt number, all-Rayleigh form."""
    ra = _pos("rayleigh", rayleigh)
    pr = _pos("prandtl", prandtl)
    nu = (
        0.825
        + 0.387 * ra ** (1.0 / 6.0) / (1.0 + (0.492 / pr) ** (9.0 / 16.0)) ** (8.0 / 27.0)
    ) ** 2
    flags: list[ValidityFlag] = []
    fl = _flag_range(CHURCHILL_CHU_ID, "Ra", ra, *CHURCHILL_CHU_RA_MOST_ACCURATE)
    if fl is not None:
        flags.append(fl)
    notes = (
        "Churchill and Chu (1975) all-Rayleigh form as a secondary transcription in retrieved Chapter 9 free-convection notes, Eq. (9.6); original 1975 paper not retrieved",
        "retrieved Chapter 9 notes state the Churchill and Chu form is most accurate for 1e-1 < Ra_L < 1e9",
    )
    return NaturalConvectionNusseltResult(
        nusselt=nu,
        rayleigh=ra,
        prandtl=pr,
        correlation_id=CHURCHILL_CHU_ID,
        flags=tuple(flags),
        notes=notes,
    )


def volumetric_expansion_coefficient(
    coolant_id: str, temp_K: float, pressure_Pa: float, delta_T_K: float = 0.5
) -> tuple[float, tuple[ValidityFlag, ...], bool]:
    """beta = -(1/rho) d rho / dT from M4-T04 densities at T +/- delta_T_K."""
    cid = resolve_coolant_id(coolant_id)
    t = _pos("temp_K", temp_K)
    p = _pos("pressure_Pa", pressure_Pa)
    dt = _pos("delta_T_K", delta_T_K)
    if t - dt <= 0.0:
        raise NaturalCirculationInputError("temp_K - delta_T_K must stay positive")
    mid = evaluate_coolant_state(cid, t, p)
    lo = evaluate_coolant_state(cid, t - dt, p)
    hi = evaluate_coolant_state(cid, t + dt, p)
    if mid.rho is None or lo.rho is None or hi.rho is None:
        raise NaturalCirculationUnavailableError(
            f"density unavailable for {cid} at T={t} K, P={p} Pa; beta not evaluated"
        )
    beta = -(hi.rho - lo.rho) / (2.0 * dt * mid.rho)
    flags = tuple(dict.fromkeys([*mid.flags, *lo.flags, *hi.flags]))
    usable = mid.usable_for_final_margins and lo.usable_for_final_margins and hi.usable_for_final_margins
    return beta, flags, usable


def grashof_number(
    *,
    beta_per_K: float,
    delta_T_K: float,
    characteristic_length_m: float,
    kinematic_viscosity_m2_s: float,
    gravity_m_s2: float = STANDARD_GRAVITY_M_S2,
) -> float:
    """Gr = g beta |dT| L^3 / nu^2 (retrieved Chapter 9 notes, Eq. 9.1)."""
    beta = _finite("beta_per_K", beta_per_K)
    dt = abs(_finite("delta_T_K", delta_T_K))
    length = _pos("characteristic_length_m", characteristic_length_m)
    nu = _pos("kinematic_viscosity_m2_s", kinematic_viscosity_m2_s)
    g = _pos("gravity_m_s2", gravity_m_s2)
    return g * abs(beta) * dt * length**3 / (nu * nu)


def richardson_number(grashof: float, reynolds: float) -> float:
    """Ri = Gr / Re^2 (approved record MC-CHURCHILL-1977-COMBINATION)."""
    gr = _finite("grashof", grashof)
    re = _pos("reynolds", reynolds)
    return gr / (re * re)


@dataclass(frozen=True)
class MixedConvectionResult:
    nusselt: float
    regime: str
    richardson: float
    nu_forced: float
    nu_natural: float
    assisting: bool
    opposing_buoyancy_degradation: bool
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    usable_for_final_margins: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "nusselt": self.nusselt,
            "regime": self.regime,
            "richardson": self.richardson,
            "nu_forced": self.nu_forced,
            "nu_natural": self.nu_natural,
            "assisting": self.assisting,
            "opposing_buoyancy_degradation": self.opposing_buoyancy_degradation,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
        }


def mixed_convection_nusselt(
    *,
    richardson: float,
    nu_forced: float,
    nu_natural: float,
    assisting: bool,
    nu_laminar: float,
    flags: Sequence[ValidityFlag] = (),
    notes: Sequence[str] = (),
    usable_for_final_margins: bool = True,
) -> MixedConvectionResult:
    """Approved Ri classification and Churchill (1977) n = 3 combination.

    Churchill (1977) is a secondary transcription from the approved record; the
    original AIChE J. 23(1):10-16 paper was not retrieved.
    """
    ri = _finite("richardson", richardson)
    nu_f = _pos("nu_forced", nu_forced)
    nu_n = _pos("nu_natural", nu_natural)
    nu_lam = _pos("nu_laminar", nu_laminar)
    extra_notes = list(notes)
    extra_flags = list(flags)
    opposing_warn = False
    if ri < RI_FORCED_UPPER:
        nu = nu_f
        regime = "forced"
    elif ri > RI_NATURAL_LOWER:
        nu = nu_n
        regime = "natural"
    else:
        regime = "mixed"
        if assisting:
            nu = (nu_f**COMBINATION_EXPONENT_N + nu_n**COMBINATION_EXPONENT_N) ** (
                1.0 / COMBINATION_EXPONENT_N
            )
        else:
            combined = abs(nu_f**COMBINATION_EXPONENT_N - nu_n**COMBINATION_EXPONENT_N) ** (
                1.0 / COMBINATION_EXPONENT_N
            )
            floor = max(nu_lam, OPPOSING_NATURAL_FRACTION * nu_n)
            if combined < floor:
                nu = floor
                extra_notes.append(
                    "opposing mixed convection floored at max(Nu_laminar, 0.5*Nu_N)"
                )
            else:
                nu = combined
            opposing_warn = True
            extra_notes.append("opposing-buoyancy degradation warning")
    usable = usable_for_final_margins and not extra_flags
    return MixedConvectionResult(
        nusselt=nu,
        regime=regime,
        richardson=ri,
        nu_forced=nu_f,
        nu_natural=nu_n,
        assisting=bool(assisting),
        opposing_buoyancy_degradation=opposing_warn,
        flags=tuple(extra_flags),
        notes=tuple(dict.fromkeys(extra_notes)),
        usable_for_final_margins=usable,
    )


def forced_nusselt_for_coolant(
    coolant_id: str,
    *,
    reynolds: float,
    prandtl: float,
    geometry: str = "tube",
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    peclet: float | None = None,
    boundary_condition: str = UNIFORM_HEAT_FLUX,
    t_bulk_K: float | None = None,
    t_wall_K: float | None = None,
    pressure_Pa: float | None = None,
) -> tuple[float, tuple[ValidityFlag, ...], tuple[str, ...], bool]:
    """Nu_F from the approved M4-T05, M4-T06 or M4-T07 correlation for the coolant."""
    cid = resolve_coolant_id(coolant_id)
    if cid in WATER_COOLANTS:
        geo = "rod_bundle" if geometry in ("rod_bundle", "bare_rod_bundle") else "tube"
        res = single_phase_nusselt(
            reynolds,
            prandtl,
            boundary_condition=boundary_condition,
            geometry=geo,
            pitch_over_diameter=pitch_over_diameter,
            lattice_type=lattice_type,
        )
        return res.nusselt, res.flags, res.notes, res.usable_for_final_margins
    if cid in LIQUID_METAL_COOLANTS:
        geo = "rod_bundle" if geometry in ("rod_bundle", "bare_rod_bundle") else "tube"
        res = liquid_metal_nusselt(
            geo,
            peclet=peclet if peclet is not None else reynolds * prandtl,
            reynolds=reynolds,
            prandtl=prandtl,
            pitch_over_diameter=pitch_over_diameter,
            lattice_type=lattice_type or "triangular",
        )
        return res.nusselt, res.flags, res.notes, res.usable_for_final_margins
    if cid in GAS_COOLANTS:
        if t_bulk_K is None:
            raise NaturalCirculationInputError(f"Nu_F for {cid} requires t_bulk_K")
        geo = "rod_bundle" if geometry in ("rod_bundle", "bare_rod_bundle") else "tube"
        res = gas_nusselt(
            reynolds,
            prandtl,
            coolant_id=cid,
            t_bulk_K=t_bulk_K,
            t_wall_K=t_wall_K,
            pressure_Pa=pressure_Pa,
            boundary_condition=boundary_condition,
            geometry=geo,
            pitch_over_diameter=pitch_over_diameter,
            lattice_type=lattice_type,
        )
        return res.nusselt, res.flags, res.notes, res.usable_for_final_margins
    if cid in SALT_COOLANTS:
        if t_bulk_K is None or pressure_Pa is None:
            raise NaturalCirculationInputError(f"Nu_F for {cid} requires t_bulk_K and pressure_Pa")
        salt_geometry = "circular_tube" if geometry in ("tube", "circular_tube") else geometry
        res = molten_salt_nusselt(
            reynolds,
            prandtl,
            coolant_id=cid,
            t_bulk_K=t_bulk_K,
            t_wall_K=t_wall_K,
            pressure_Pa=pressure_Pa,
            boundary_condition=boundary_condition,
            geometry=salt_geometry,
        )
        return res.nusselt, res.flags, res.notes, res.usable_for_final_margins
    raise NaturalCirculationInputError(f"no approved Nu_F path for coolant {cid!r}")


def evaluate_mixed_convection(
    *,
    coolant_id: str,
    reynolds: float,
    prandtl: float,
    wall_temperature_K: float,
    bulk_temperature_K: float,
    pressure_Pa: float,
    characteristic_length_m: float,
    hydraulic_diameter_m: float,
    assisting: bool,
    geometry: str = "tube",
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    boundary_condition: str = UNIFORM_HEAT_FLUX,
    gravity_m_s2: float = STANDARD_GRAVITY_M_S2,
) -> MixedConvectionResult:
    """Classify Ri and return the approved mixed-convection Nusselt number."""
    cid = resolve_coolant_id(coolant_id)
    t_film = 0.5 * (_pos("wall_temperature_K", wall_temperature_K) + _pos("bulk_temperature_K", bulk_temperature_K))
    state = evaluate_coolant_state(cid, t_film, _pos("pressure_Pa", pressure_Pa))
    if None in (state.rho, state.mu, state.k, state.Pr):
        raise NaturalCirculationUnavailableError(
            f"coolant properties unavailable for {cid} at film T={t_film} K"
        )
    beta, beta_flags, beta_usable = volumetric_expansion_coefficient(cid, t_film, pressure_Pa)
    nu_kin = state.mu / state.rho
    delta_t = wall_temperature_K - bulk_temperature_K
    gr = grashof_number(
        beta_per_K=beta,
        delta_T_K=delta_t,
        characteristic_length_m=characteristic_length_m,
        kinematic_viscosity_m2_s=nu_kin,
        gravity_m_s2=gravity_m_s2,
    )
    ri = richardson_number(gr, reynolds)
    ra = gr * state.Pr
    nu_n_res = churchill_chu_nusselt(ra, state.Pr)
    nu_f, f_flags, f_notes, f_usable = forced_nusselt_for_coolant(
        cid,
        reynolds=reynolds,
        prandtl=prandtl,
        geometry=geometry,
        pitch_over_diameter=pitch_over_diameter,
        lattice_type=lattice_type,
        peclet=reynolds * prandtl,
        boundary_condition=boundary_condition,
        t_bulk_K=bulk_temperature_K,
        t_wall_K=wall_temperature_K,
        pressure_Pa=pressure_Pa,
    )
    nu_lam = laminar_tube_nusselt(boundary_condition)
    flags = list(state.flags) + list(beta_flags) + list(nu_n_res.flags) + list(f_flags)
    notes = list(state.notes) + list(nu_n_res.notes) + list(f_notes)
    notes.append(
        f"Grashof evaluated at film temperature {t_film} K with L_c = {characteristic_length_m} m; "
        f"Re uses hydraulic diameter {hydraulic_diameter_m} m"
    )
    usable = (
        state.usable_for_final_margins
        and beta_usable
        and nu_n_res.usable_for_final_margins
        and f_usable
    )
    return mixed_convection_nusselt(
        richardson=ri,
        nu_forced=nu_f,
        nu_natural=nu_n_res.nusselt,
        assisting=assisting,
        nu_laminar=nu_lam,
        flags=tuple(dict.fromkeys(flags)),
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
    )


# --------------------------------------------------------------------------------------
# Loop segments and closed-loop balance
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LoopSegment:
    """One loop segment with geometry and local thermal state."""

    segment_id: str
    length_m: float
    hydraulic_diameter_m: float
    flow_area_m2: float
    elevation_change_m: float
    pressure_Pa: float
    temperature_K: float | None = None
    quality: float | None = None
    void_fraction: float | None = None
    relative_roughness: float | None = None
    geometry: str = "pipe"
    pitch_over_diameter: float | None = None
    lattice_type: str | None = None
    form_losses: tuple[Mapping[str, Any], ...] = ()
    role: str | None = None


@dataclass(frozen=True)
class LoopBalanceResult:
    mass_flow_kg_s: float
    buoyancy_pressure_Pa: float
    friction_pressure_Pa: float
    form_loss_pressure_Pa: float
    acceleration_pressure_Pa: float
    pump_pressure_rise_Pa: float
    residual_Pa: float
    iterations: int
    converged: bool
    two_phase: bool
    segment_reynolds: tuple[float, ...]
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    usable_for_final_margins: bool = True
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def unvalidated_loop_solver(self) -> bool:
        return any(f.flag == UNVALIDATED_LOOP_SOLVER_FLAG for f in self.flags)

    def as_dict(self) -> dict[str, Any]:
        return {
            "mass_flow_kg_s": self.mass_flow_kg_s,
            "buoyancy_pressure_Pa": self.buoyancy_pressure_Pa,
            "friction_pressure_Pa": self.friction_pressure_Pa,
            "form_loss_pressure_Pa": self.form_loss_pressure_Pa,
            "acceleration_pressure_Pa": self.acceleration_pressure_Pa,
            "pump_pressure_rise_Pa": self.pump_pressure_rise_Pa,
            "residual_Pa": self.residual_Pa,
            "iterations": self.iterations,
            "converged": self.converged,
            "two_phase": self.two_phase,
            "segment_reynolds": list(self.segment_reynolds),
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "unvalidated_loop_solver": self.unvalidated_loop_solver,
            "details": dict(self.details),
        }


def _require_loop_segments_closed(segments: Sequence[LoopSegment]) -> None:
    if not segments:
        raise NaturalCirculationInputError("at least one loop segment is required")
    elev = sum(s.elevation_change_m for s in segments)
    if abs(elev) > CLOSED_LOOP_ELEVATION_TOLERANCE_M:
        raise NaturalCirculationInputError(
            f"loop segments are not closed: sum of elevation_change_m = {elev} m, "
            f"tolerance {CLOSED_LOOP_ELEVATION_TOLERANCE_M} m"
        )


def _segment_single_phase_state(coolant_id: str, segment: LoopSegment):
    if segment.temperature_K is None:
        raise MissingTHInputError(
            "natural_circulation_loop_balance",
            [f"segment {segment.segment_id} temperature_K"],
        )
    state = evaluate_coolant_state(coolant_id, segment.temperature_K, segment.pressure_Pa)
    if None in (state.rho, state.mu):
        raise NaturalCirculationUnavailableError(
            f"segment {segment.segment_id}: density or viscosity unavailable"
        )
    return state


def _two_phase_segment_hydraulics(
    coolant_id: str,
    segment: LoopSegment,
    mass_flow_kg_s: float,
    *,
    vertical: bool = True,
    elevation_scale: float = 1.0,
) -> tuple[float, float, float, tuple[ValidityFlag, ...], tuple[str, ...], bool]:
    """Return rho_elev, dp_fric, Re_lo, flags, notes, usable for a two-phase segment."""
    if coolant_id != "H2O":
        raise TwoPhaseUnavailableError(
            f"two-phase natural circulation is implemented for H2O; {coolant_id} is refused"
        )
    if segment.quality is None:
        raise MissingTHInputError(
            "natural_circulation_loop_balance",
            [f"segment {segment.segment_id} quality"],
        )
    sat = saturation_properties("H2O", segment.pressure_Pa)
    rho_f = sat.value("rho_f")
    rho_g = sat.value("rho_g")
    mu_f = sat.value("mu_f")
    mu_g = sat.value("mu_g")
    sigma = sat.value("sigma")
    if None in (rho_f, rho_g, mu_f, mu_g, sigma):
        raise NaturalCirculationUnavailableError(
            f"segment {segment.segment_id}: saturation properties incomplete"
        )
    g = mass_flow_kg_s / segment.flow_area_m2
    notes: list[str] = ["two-phase elevation density is void-weighted, not HEM"]
    flags: list[ValidityFlag] = list(sat.flags)
    usable = sat.usable_for_final_margins
    void = segment.void_fraction
    if void is None:
        if segment.quality <= 0.0:
            void = 0.0
        else:
            from CoolProp.CoolProp import AbstractState

            p_crit = float(AbstractState("IF97", "Water").p_critical())
            j_f, j_g = superficial_velocities_from_quality(g, segment.quality, rho_f, rho_g)
            void_res = chexal_lellouche_void_fraction(
                pressure_Pa=segment.pressure_Pa,
                hydraulic_diameter_m=segment.hydraulic_diameter_m,
                superficial_liquid_velocity_m_s=j_f,
                superficial_vapor_velocity_m_s=j_g,
                rho_f=rho_f,
                rho_g=rho_g,
                mu_f=mu_f,
                mu_g=mu_g,
                sigma=sigma,
                p_crit_Pa=p_crit,
                coolant_id="H2O",
                vertical=vertical,
            )
            void = void_res.void_fraction
            flags.extend(void_res.flags)
            notes.extend(void_res.notes)
            usable = usable and void_res.usable_for_final_margins
    rho_elev = two_phase_mixture_density(void, rho_f, rho_g)
    friedel = friedel_two_phase_multiplier(
        quality=max(segment.quality, 0.0),
        mass_flux_kg_m2_s=g,
        hydraulic_diameter_m=segment.hydraulic_diameter_m,
        rho_f=rho_f,
        rho_g=rho_g,
        mu_f=mu_f,
        mu_g=mu_g,
        sigma=sigma,
        geometry="bare_rod_bundle" if segment.geometry == "bare_rod_bundle" else "pipe",
        relative_roughness=segment.relative_roughness,
        pitch_over_diameter=segment.pitch_over_diameter,
        lattice_type=segment.lattice_type,
        vertical_upflow=elevation_scale >= 0.0,
    )
    flags.extend(friedel.flags)
    notes.extend(friedel.notes)
    usable = usable and friedel.usable_for_final_margins
    if friedel.dp_dz_tp_Pa_m is None:
        raise NaturalCirculationUnavailableError(
            f"segment {segment.segment_id}: Friedel two-phase friction unavailable"
        )
    dp_fric = friedel.dp_dz_tp_Pa_m * segment.length_m
    re_lo = g * segment.hydraulic_diameter_m / mu_f
    return rho_elev, dp_fric, re_lo, tuple(flags), tuple(notes), usable


def evaluate_loop_pressure_balance(
    coolant_id: str,
    segments: Sequence[LoopSegment],
    mass_flow_kg_s: float,
    *,
    pump_pressure_rise_Pa: float = 0.0,
    gravity_direction: Sequence[float] = DEFAULT_GRAVITY_DIRECTION,
    inclination_from_vertical_deg: float = 0.0,
) -> LoopBalanceResult:
    """Evaluate buoyancy drive and losses at a trial loop mass flow."""
    cid = resolve_coolant_id(coolant_id)
    m_dot = _pos("mass_flow_kg_s", mass_flow_kg_s)
    pump = _finite("pump_pressure_rise_Pa", pump_pressure_rise_Pa)
    g_hat = normalize_gravity_direction(gravity_direction)
    inclination = validate_inclination_from_vertical_deg(inclination_from_vertical_deg)
    elev_scale = elevation_scale_factor(g_hat, inclination)
    _require_loop_segments_closed(segments)
    flags: list[ValidityFlag] = []
    notes: list[str] = [
        "closed-loop integral of rho g dz balanced by friction and local form losses",
        (
            "gravity_direction="
            f"({g_hat[0]}, {g_hat[1]}, {g_hat[2]}), "
            f"inclination_from_vertical_deg={inclination}, "
            f"elevation_scale={elev_scale}"
        ),
        "local densities from M4-T04; pipe friction from F3 Churchill (1977)",
        "unvalidated loop solver: no retrieved cited loop case was reproduced from published inputs",
    ]
    usable = False
    flags.append(
        ValidityFlag(
            LOOP_ID,
            "loop_solver_validation",
            0.0,
            "cited loop case reproduced from published inputs",
            flag=UNVALIDATED_LOOP_SOLVER_FLAG,
        )
    )
    two_phase = False
    buoyancy_drive = 0.0
    dp_fric = 0.0
    dp_form = 0.0
    re_list: list[float] = []
    rho_in = None
    rho_out = None
    g_ref = None
    for seg in segments:
        area = _pos(f"{seg.segment_id} flow_area_m2", seg.flow_area_m2)
        g = m_dot / area
        if g_ref is None:
            g_ref = g
        is_two_phase = seg.quality is not None and seg.quality > 0.0
        if is_two_phase:
            two_phase = True
            rho, dp_f, re, sflags, snotes, susable = _two_phase_segment_hydraulics(
                cid,
                seg,
                m_dot,
                vertical=channel_is_vertical_to_gravity(g_hat, inclination),
                elevation_scale=elev_scale,
            )
            dp_fric += dp_f
            flags.extend(sflags)
            notes.extend(snotes)
            usable = usable and susable
        else:
            state = _segment_single_phase_state(cid, seg)
            rho = float(state.rho)
            mu = float(state.mu)
            flags.extend(state.flags)
            usable = usable and state.usable_for_final_margins
            re = g * seg.hydraulic_diameter_m / mu
            if seg.geometry == "pipe":
                if seg.relative_roughness is None:
                    raise MissingTHInputError(
                        "rough_wall_friction",
                        [f"segment {seg.segment_id} relative_roughness"],
                    )
                fr = churchill_friction_factor(re, seg.relative_roughness)
            elif seg.geometry == "bare_rod_bundle":
                if seg.pitch_over_diameter is None or seg.lattice_type is None:
                    raise NaturalCirculationInputError(
                        f"segment {seg.segment_id}: bare_rod_bundle requires pitch_over_diameter and lattice_type"
                    )
                fr = bare_rod_bundle_friction_factor(re, seg.pitch_over_diameter, seg.lattice_type)
            else:
                raise NaturalCirculationInputError(
                    f"segment {seg.segment_id}: geometry must be 'pipe' or 'bare_rod_bundle'"
                )
            assert fr.friction_factor is not None
            dp_fric += friction_pressure_drop_Pa(
                fr.friction_factor, seg.length_m, seg.hydraulic_diameter_m, g, rho
            )
            flags.extend(fr.flags)
            notes.extend(fr.notes)
            usable = usable and fr.usable_for_final_margins
        re_list.append(re)
        buoyancy_drive -= rho * STANDARD_GRAVITY_M_S2 * seg.elevation_change_m * elev_scale
        form = form_loss_pressure_drop_Pa(g, rho, losses=list(seg.form_losses))
        dp_form += form.pressure_drop_Pa
        notes.extend(form.notes)
        if rho_in is None:
            rho_in = rho
        rho_out = rho
    dp_acc = 0.0
    if rho_in is not None and rho_out is not None and g_ref is not None:
        dp_acc = g_ref * g_ref * (1.0 / rho_out - 1.0 / rho_in)
    residual = buoyancy_drive + pump - dp_fric - dp_form - dp_acc
    return LoopBalanceResult(
        mass_flow_kg_s=m_dot,
        buoyancy_pressure_Pa=buoyancy_drive,
        friction_pressure_Pa=dp_fric,
        form_loss_pressure_Pa=dp_form,
        acceleration_pressure_Pa=dp_acc,
        pump_pressure_rise_Pa=pump,
        residual_Pa=residual,
        iterations=0,
        converged=False,
        two_phase=two_phase,
        segment_reynolds=tuple(re_list),
        flags=tuple(dict.fromkeys(flags)),
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
        details={
            "n_segments": len(segments),
            "gravity_direction": list(g_hat),
            "inclination_from_vertical_deg": inclination,
            "elevation_scale": elev_scale,
        },
    )


def solve_natural_circulation_mass_flow(
    coolant_id: str,
    segments: Sequence[LoopSegment],
    *,
    pump_pressure_rise_Pa: float = 0.0,
    mass_flow_bracket_kg_s: tuple[float, float] | None = None,
    relative_tolerance: float = DEFAULT_BISECTION_RELATIVE_TOLERANCE,
    max_iterations: int = DEFAULT_BISECTION_MAX_ITERATIONS,
    gravity_direction: Sequence[float] = DEFAULT_GRAVITY_DIRECTION,
    inclination_from_vertical_deg: float = 0.0,
) -> LoopBalanceResult:
    """Solve loop mass flow by bisection on the closed-loop momentum residual."""
    gravity_kwargs = {
        "gravity_direction": gravity_direction,
        "inclination_from_vertical_deg": inclination_from_vertical_deg,
    }
    if mass_flow_bracket_kg_s is None:
        lo, hi = 1.0e-8, 1.0
    else:
        lo, hi = mass_flow_bracket_kg_s
        lo = _pos("mass_flow_bracket_low", lo)
        hi = _pos("mass_flow_bracket_high", hi)
        if hi <= lo:
            raise NaturalCirculationInputError("mass_flow_bracket_kg_s high must exceed low")
    r_lo = evaluate_loop_pressure_balance(
        coolant_id, segments, lo, pump_pressure_rise_Pa=pump_pressure_rise_Pa, **gravity_kwargs
    )
    r_hi = evaluate_loop_pressure_balance(
        coolant_id, segments, hi, pump_pressure_rise_Pa=pump_pressure_rise_Pa, **gravity_kwargs
    )
    expand = 0
    while r_hi.residual_Pa > 0.0 and expand < 40:
        hi *= 2.0
        r_hi = evaluate_loop_pressure_balance(
            coolant_id, segments, hi, pump_pressure_rise_Pa=pump_pressure_rise_Pa, **gravity_kwargs
        )
        expand += 1
    if r_lo.residual_Pa < 0.0:
        raise NaturalCirculationUnavailableError(
            "loop residual is already negative at the lower mass-flow bracket; "
            "buoyancy does not drive forward flow for the supplied segment states"
        )
    if r_hi.residual_Pa > 0.0:
        raise NaturalCirculationUnavailableError(
            "could not bracket a loop mass flow at which friction balances buoyancy"
        )
    converged = False
    result = r_hi
    iterations = 0
    for iterations in range(1, max_iterations + 1):
        mid = 0.5 * (lo + hi)
        result = evaluate_loop_pressure_balance(
            coolant_id, segments, mid, pump_pressure_rise_Pa=pump_pressure_rise_Pa, **gravity_kwargs
        )
        if abs(result.residual_Pa) <= relative_tolerance * max(
            abs(result.buoyancy_pressure_Pa), abs(result.friction_pressure_Pa), 1.0e-12
        ):
            converged = True
            break
        if result.residual_Pa > 0.0:
            lo = mid
        else:
            hi = mid
        if (hi - lo) <= relative_tolerance * max(mid, 1.0e-16):
            converged = True
            break
    usable = result.usable_for_final_margins and converged
    notes = list(result.notes)
    notes.append("loop mass flow solved by bisection on the closed-loop momentum residual")
    if not converged:
        notes.append("bisection did not reach the residual tolerance")
        usable = False
    solved = LoopBalanceResult(
        mass_flow_kg_s=result.mass_flow_kg_s,
        buoyancy_pressure_Pa=result.buoyancy_pressure_Pa,
        friction_pressure_Pa=result.friction_pressure_Pa,
        form_loss_pressure_Pa=result.form_loss_pressure_Pa,
        acceleration_pressure_Pa=result.acceleration_pressure_Pa,
        pump_pressure_rise_Pa=result.pump_pressure_rise_Pa,
        residual_Pa=result.residual_Pa,
        iterations=iterations,
        converged=converged,
        two_phase=result.two_phase,
        segment_reynolds=result.segment_reynolds,
        flags=result.flags,
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
        details=result.details,
    )
    pressure = segments[0].pressure_Pa if segments else None
    temps = [s.temperature_K for s in segments if s.temperature_K is not None]
    t_avg = (sum(temps) / len(temps)) if temps else None
    return apply_approved_annex13_scoped_criterion(
        solved,
        segments,
        coolant_id=coolant_id,
        heater_power_W=None,
        loop_average_temperature_K=t_avg,
        pressure_Pa=pressure,
    )


def loop_segments_from_design(
    design: Mapping[str, Any],
    segment_states: Mapping[str, Mapping[str, Any]],
    *,
    coolant_id: str,
    pressure_Pa: float,
) -> list[LoopSegment]:
    """Build loop segments from the explicit design loop and per-segment thermal states."""
    loop = require_natural_circulation_loop(design)
    resolve_coolant_id(coolant_id)
    roughness = None
    try:
        roughness = require_surface_roughness_m(design)
    except MissingTHInputError:
        roughness = None
    losses = []
    try:
        losses = require_form_loss_coefficients(design)
    except MissingTHInputError as exc:
        raise MissingTHInputError(
            "natural_circulation_loop_balance",
            list(exc.missing_fields),
        ) from exc
    segments: list[LoopSegment] = []
    missing: list[str] = []
    for raw in loop["segments"]:
        sid = str(raw["segment_id"])
        state = segment_states.get(sid)
        if state is None:
            missing.append(f"segment_states[{sid}]")
            continue
        quality = state.get("quality")
        temp = state.get("temperature_K")
        if quality is None and temp is None:
            missing.append(f"segment_states[{sid}].temperature_K (or quality)")
        d_h = float(raw["hydraulic_diameter_m"])
        rr = state.get("relative_roughness")
        if rr is None and roughness is not None:
            rr = roughness / d_h
        geom = str(state.get("geometry", "pipe"))
        if geom == "pipe" and rr is None:
            missing.append(
                f"segment_states[{sid}].relative_roughness (or thermal_hydraulics.surface_roughness_m)"
            )
        seg_losses = state.get("form_losses")
        if seg_losses is None:
            # Design form-loss K values apply to the loop as a whole. Attach the cited
            # list to the first segment so each K is counted once in the closed-loop sum.
            if sid == str(loop["segments"][0]["segment_id"]):
                seg_losses = losses
            else:
                seg_losses = []
        segments.append(
            LoopSegment(
                segment_id=sid,
                length_m=float(raw["length_m"]),
                hydraulic_diameter_m=d_h,
                flow_area_m2=float(raw["flow_area_m2"]),
                elevation_change_m=float(raw["elevation_change_m"]),
                pressure_Pa=float(state.get("pressure_Pa", pressure_Pa)),
                temperature_K=None if temp is None else float(temp),
                quality=None if quality is None else float(quality),
                void_fraction=None if state.get("void_fraction") is None else float(state["void_fraction"]),
                relative_roughness=None if rr is None else float(rr),
                geometry=geom,
                pitch_over_diameter=state.get("pitch_over_diameter"),
                lattice_type=state.get("lattice_type"),
                form_losses=tuple(dict(x) for x in seg_losses),
                role=raw.get("role"),
            )
        )
    if missing:
        raise MissingTHInputError("natural_circulation_loop_balance", missing)
    return segments


def solve_natural_circulation_from_design(
    design: Mapping[str, Any],
    segment_states: Mapping[str, Mapping[str, Any]],
    *,
    coolant_id: str,
    pressure_Pa: float,
    pump_pressure_rise_Pa: float = 0.0,
    gravity_direction: Sequence[float] = DEFAULT_GRAVITY_DIRECTION,
    inclination_from_vertical_deg: float = 0.0,
) -> LoopBalanceResult:
    """Require explicit loop inputs, then solve the closed-loop mass flow."""
    require_natural_circulation_loop(design)
    segments = loop_segments_from_design(
        design, segment_states, coolant_id=coolant_id, pressure_Pa=pressure_Pa
    )
    return solve_natural_circulation_mass_flow(
        coolant_id,
        segments,
        pump_pressure_rise_Pa=pump_pressure_rise_Pa,
        gravity_direction=gravity_direction,
        inclination_from_vertical_deg=inclination_from_vertical_deg,
    )


def distribute_parallel_core_channels(
    channel_ids: Sequence[str],
    pressure_drop_functions: Sequence[Callable[[float], ChannelPressureDrop]],
    total_mass_flow_kg_s: float,
) -> ParallelChannelFlowDistribution:
    """Distribute the solved loop flow among parallel core channels at equal dP."""
    return solve_parallel_channel_flow(channel_ids, pressure_drop_functions, total_mass_flow_kg_s)


def rectangular_loop_segments(
    *,
    height_m: float,
    width_m: float,
    hydraulic_diameter_m: float,
    hot_leg_temperature_K: float,
    cold_leg_temperature_K: float,
    pressure_Pa: float,
    relative_roughness: float,
    form_losses: Sequence[Mapping[str, Any]] = (),
    n_vertical_nodes: int = 1,
) -> list[LoopSegment]:
    """Closed rectangular loop: hot upflow leg, cold downflow leg, horizontal connectors."""
    h = _pos("height_m", height_m)
    w = _pos("width_m", width_m)
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    area = math.pi * d_h * d_h / 4.0
    n = int(n_vertical_nodes)
    if n < 1:
        raise NaturalCirculationInputError("n_vertical_nodes must be >= 1")
    dz = h / n
    segs: list[LoopSegment] = []
    for i in range(n):
        segs.append(
            LoopSegment(
                segment_id=f"hot_{i}",
                length_m=dz,
                hydraulic_diameter_m=d_h,
                flow_area_m2=area,
                elevation_change_m=dz,
                pressure_Pa=pressure_Pa,
                temperature_K=hot_leg_temperature_K,
                relative_roughness=relative_roughness,
                form_losses=tuple(form_losses) if i == 0 else (),
                role="hot_leg",
            )
        )
    segs.append(
        LoopSegment(
            segment_id="top",
            length_m=w,
            hydraulic_diameter_m=d_h,
            flow_area_m2=area,
            elevation_change_m=0.0,
            pressure_Pa=pressure_Pa,
            temperature_K=hot_leg_temperature_K,
            relative_roughness=relative_roughness,
            role="hot_leg",
        )
    )
    for i in range(n):
        segs.append(
            LoopSegment(
                segment_id=f"cold_{i}",
                length_m=dz,
                hydraulic_diameter_m=d_h,
                flow_area_m2=area,
                elevation_change_m=-dz,
                pressure_Pa=pressure_Pa,
                temperature_K=cold_leg_temperature_K,
                relative_roughness=relative_roughness,
                role="cold_leg",
            )
        )
    segs.append(
        LoopSegment(
            segment_id="bottom",
            length_m=w,
            hydraulic_diameter_m=d_h,
            flow_area_m2=area,
            elevation_change_m=0.0,
            pressure_Pa=pressure_Pa,
            temperature_K=cold_leg_temperature_K,
            relative_roughness=relative_roughness,
            role="cold_leg",
        )
    )
    return segs


# BARC/2001/E/034 VHVC published geometry. Fig. A-1.4 numeric coordinates were not
# readable in the retrieved transcription, so heater and cooler axial offsets along
# the vertical limbs are a logged placement assumption, not a fitted driving height.
BARC_VHVC_D_M = 0.0269
BARC_VHVC_H_M = 2.2
BARC_VHVC_LT_M = 7.23
BARC_VHVC_DZC_M = 0.9025
BARC_VHVC_HEATER_LENGTH_M = 0.735
BARC_VHVC_COOLER_LENGTH_M = 0.800
BARC_VHVC_K_TOTAL = 4.8
BARC_VHVC_P_PA = 101325.0
BARC_VHVC_RELATIVE_ROUGHNESS = 0.0

IAEA_1474_LAMINAR_C = 0.1768
IAEA_1474_TURBULENT_C = 1.96
IAEA_1474_LAMINAR_EXPONENT = 0.5
IAEA_1474_TURBULENT_EXPONENT = 1.0 / 2.75


def _loop_segment(
    *,
    segment_id: str,
    length_m: float,
    elevation_change_m: float,
    temperature_K: float,
    pressure_Pa: float,
    hydraulic_diameter_m: float,
    relative_roughness: float,
    form_losses: Sequence[Mapping[str, Any]] = (),
    role: str,
) -> LoopSegment:
    area = math.pi * hydraulic_diameter_m * hydraulic_diameter_m / 4.0
    return LoopSegment(
        segment_id=segment_id,
        length_m=length_m,
        hydraulic_diameter_m=hydraulic_diameter_m,
        flow_area_m2=area,
        elevation_change_m=elevation_change_m,
        pressure_Pa=pressure_Pa,
        temperature_K=temperature_K,
        relative_roughness=relative_roughness,
        form_losses=tuple(form_losses),
        role=role,
    )


def barc_vhvc_loop_segments(
    *,
    loop_average_temperature_K: float,
    heater_delta_T_K: float,
    pressure_Pa: float = BARC_VHVC_P_PA,
    relative_roughness: float = BARC_VHVC_RELATIVE_ROUGHNESS,
    n_heater_nodes: int = 8,
    n_cooler_nodes: int = 8,
) -> list[LoopSegment]:
    """Closed VHVC rectangle from published BARC/2001/E/034 dimensions.

    Height H = 2.2 m and length Lt = 7.23 m are Table 12. Heater length 0.735 m
    and cooler length 0.800 m are Section 3.1. VHVC centre-line elevation
    difference Delta zc = 0.9025 m is Table 1. Fig. A-1.4 coordinates were not
    readable, so the heater and cooler are centred on the published thermal-centre
    elevations H/2 - Delta zc/2 and H/2 + Delta zc/2. That placement is logged
    and is not adjusted to fit Table A-3.4. K_total = 4.8 is not tuned.
    """
    t_avg = _pos("loop_average_temperature_K", loop_average_temperature_K)
    d_t = _finite("heater_delta_T_K", heater_delta_T_K)
    if d_t <= 0.0:
        raise NaturalCirculationInputError("heater_delta_T_K must be positive")
    t_hot = t_avg + 0.5 * d_t
    t_cold = t_avg - 0.5 * d_t
    if t_cold <= 0.0:
        raise NaturalCirculationInputError("cold-leg temperature must stay positive")
    h = BARC_VHVC_H_M
    d_h = BARC_VHVC_D_M
    width = 0.5 * (BARC_VHVC_LT_M - 2.0 * h)
    heater_l = BARC_VHVC_HEATER_LENGTH_M
    cooler_l = BARC_VHVC_COOLER_LENGTH_M
    if heater_l >= h or cooler_l >= h:
        raise NaturalCirculationInputError("heater or cooler length exceeds loop height")
    n_h = int(n_heater_nodes)
    n_c = int(n_cooler_nodes)
    if n_h < 1 or n_c < 1:
        raise NaturalCirculationInputError("heater and cooler node counts must be >= 1")
    dzc = BARC_VHVC_DZC_M
    heater_start = 0.5 * h - 0.5 * dzc - 0.5 * heater_l
    heater_end = heater_start + heater_l
    cooler_centre = 0.5 * h + 0.5 * dzc
    cooler_top = cooler_centre + 0.5 * cooler_l
    cooler_bottom = cooler_centre - 0.5 * cooler_l
    if heater_start <= 0.0 or heater_end >= h or cooler_bottom <= 0.0 or cooler_top >= h:
        raise NaturalCirculationInputError(
            "published heater, cooler and Delta zc do not fit inside loop height H"
        )
    losses = (
        {
            "location": "fitting",
            "K": BARC_VHVC_K_TOTAL,
            "citation": (
                "BARC/2001/E/034 Section 4.1, K_total = 4.8 from Streeter and Wylie (1983)"
            ),
        },
    )
    segs: list[LoopSegment] = []
    segs.append(
        _loop_segment(
            segment_id="hot_inlet_riser",
            length_m=heater_start,
            elevation_change_m=heater_start,
            temperature_K=t_cold,
            pressure_Pa=pressure_Pa,
            hydraulic_diameter_m=d_h,
            relative_roughness=relative_roughness,
            form_losses=losses,
            role="cold_leg",
        )
    )
    dz_h = heater_l / n_h
    for i in range(n_h):
        frac = (i + 0.5) / n_h
        segs.append(
            _loop_segment(
                segment_id=f"heater_{i}",
                length_m=dz_h,
                elevation_change_m=dz_h,
                temperature_K=t_cold + frac * d_t,
                pressure_Pa=pressure_Pa,
                hydraulic_diameter_m=d_h,
                relative_roughness=relative_roughness,
                role="heater",
            )
        )
    hot_remainder = h - heater_end
    segs.append(
        _loop_segment(
            segment_id="hot_riser",
            length_m=hot_remainder,
            elevation_change_m=hot_remainder,
            temperature_K=t_hot,
            pressure_Pa=pressure_Pa,
            hydraulic_diameter_m=d_h,
            relative_roughness=relative_roughness,
            role="hot_leg",
        )
    )
    segs.append(
        _loop_segment(
            segment_id="top",
            length_m=width,
            elevation_change_m=0.0,
            temperature_K=t_hot,
            pressure_Pa=pressure_Pa,
            hydraulic_diameter_m=d_h,
            relative_roughness=relative_roughness,
            role="hot_leg",
        )
    )
    cold_upper = h - cooler_top
    segs.append(
        _loop_segment(
            segment_id="cold_upper",
            length_m=cold_upper,
            elevation_change_m=-cold_upper,
            temperature_K=t_hot,
            pressure_Pa=pressure_Pa,
            hydraulic_diameter_m=d_h,
            relative_roughness=relative_roughness,
            role="hot_leg",
        )
    )
    dz_c = cooler_l / n_c
    for i in range(n_c):
        frac = (i + 0.5) / n_c
        segs.append(
            _loop_segment(
                segment_id=f"cooler_{i}",
                length_m=dz_c,
                elevation_change_m=-dz_c,
                temperature_K=t_hot - frac * d_t,
                pressure_Pa=pressure_Pa,
                hydraulic_diameter_m=d_h,
                relative_roughness=relative_roughness,
                role="cooler",
            )
        )
    segs.append(
        _loop_segment(
            segment_id="cold_downcomer",
            length_m=cooler_bottom,
            elevation_change_m=-cooler_bottom,
            temperature_K=t_cold,
            pressure_Pa=pressure_Pa,
            hydraulic_diameter_m=d_h,
            relative_roughness=relative_roughness,
            role="cold_leg",
        )
    )
    segs.append(
        _loop_segment(
            segment_id="bottom",
            length_m=width,
            elevation_change_m=0.0,
            temperature_K=t_cold,
            pressure_Pa=pressure_Pa,
            hydraulic_diameter_m=d_h,
            relative_roughness=relative_roughness,
            role="cold_leg",
        )
    )
    return segs


def solve_natural_circulation_power_imposed(
    coolant_id: str,
    *,
    heater_power_W: float,
    loop_average_temperature_K: float,
    pressure_Pa: float,
    segment_builder: Callable[[float], Sequence[LoopSegment]],
    relative_tolerance: float = DEFAULT_BISECTION_RELATIVE_TOLERANCE,
    max_iterations: int = 40,
    gravity_direction: Sequence[float] = DEFAULT_GRAVITY_DIRECTION,
    inclination_from_vertical_deg: float = 0.0,
) -> LoopBalanceResult:
    """Coupled steady-state power and flow: Delta T = Q / (m_dot * cp).

    The heater temperature rise is not held at a measured value. At each
    iteration cp is taken from M4-T04 at the declared loop-average temperature
    and pressure, the segment temperatures are rebuilt from the current Delta T,
    and the closed-loop momentum residual is solved for mass flow. K and driving
    height are caller-declared and are not adjusted.
    """
    cid = resolve_coolant_id(coolant_id)
    q = _pos("heater_power_W", heater_power_W)
    t_avg = _pos("loop_average_temperature_K", loop_average_temperature_K)
    p = _pos("pressure_Pa", pressure_Pa)
    state = evaluate_coolant_state(cid, t_avg, p)
    if state.cp is None:
        raise NaturalCirculationUnavailableError(
            f"cp unavailable for {cid} at T={t_avg} K, P={p} Pa"
        )
    cp = float(state.cp)

    def _residual_at(mass_flow_kg_s: float) -> tuple[LoopBalanceResult, float]:
        delta = q / (mass_flow_kg_s * cp)
        segments = list(segment_builder(delta))
        balance = evaluate_loop_pressure_balance(
            cid,
            segments,
            mass_flow_kg_s,
            gravity_direction=gravity_direction,
            inclination_from_vertical_deg=inclination_from_vertical_deg,
        )
        return balance, delta

    # Lower bracket keeps T_cold and T_hot inside the cited catalog liquid window.
    # For H2O and D2O the hot-leg limit is also below M4-T04 saturation temperature.
    t_lo_cat, t_hi_cat = coolant_validity_ranges(cid)["catalog_temp_range_K"]
    t_cold_min = float(t_lo_cat)
    t_hot_max = float(t_hi_cat)
    if cid in ("H2O", "D2O"):
        t_sat = saturation_temperature_K(cid, p)
        if t_sat.value is None:
            raise NaturalCirculationUnavailableError(
                f"saturation temperature unavailable for {cid} at P={p} Pa"
            )
        t_hot_max = min(t_hot_max, float(t_sat.value))
        # T_sat itself is a two-phase state in M4-T04. Walk the hot-leg cap down
        # until liquid rho and mu are defined; the cap is not a fitted offset.
        probe = t_hot_max
        while probe > t_avg:
            probe_state = evaluate_coolant_state(cid, probe, p)
            if probe_state.rho is not None and probe_state.mu is not None:
                t_hot_max = probe
                break
            probe = t_avg + 0.5 * (probe - t_avg)
        else:
            raise NaturalCirculationUnavailableError(
                "no liquid hot-leg temperature is available below saturation"
            )
    if not (t_cold_min < t_avg < t_hot_max):
        raise NaturalCirculationUnavailableError(
            "loop-average temperature is outside the single-phase liquid window; "
            "coupled power-imposed solve is refused"
        )
    d_t_max = 2.0 * min(t_avg - t_cold_min, t_hot_max - t_avg)
    lo = q / (cp * d_t_max) * (1.0 + 1.0e-6)
    hi = max(1.0, 10.0 * lo)
    r_lo, _ = _residual_at(lo)
    r_hi, _ = _residual_at(hi)
    expand = 0
    while r_hi.residual_Pa > 0.0 and expand < 40:
        hi *= 2.0
        r_hi, _ = _residual_at(hi)
        expand += 1
    if r_lo.residual_Pa < 0.0:
        raise NaturalCirculationUnavailableError(
            "coupled residual is already negative at the lower mass-flow bracket"
        )
    if r_hi.residual_Pa > 0.0:
        raise NaturalCirculationUnavailableError(
            "could not bracket a coupled power-imposed mass flow"
        )
    result: LoopBalanceResult | None = None
    delta_t = 0.0
    iterations = 0
    converged = False
    for iterations in range(1, max(max_iterations, DEFAULT_BISECTION_MAX_ITERATIONS) + 1):
        mid = 0.5 * (lo + hi)
        result, delta_t = _residual_at(mid)
        scale = max(abs(result.buoyancy_pressure_Pa), abs(result.friction_pressure_Pa), 1.0e-12)
        if abs(result.residual_Pa) <= relative_tolerance * scale:
            converged = True
            break
        if result.residual_Pa > 0.0:
            lo = mid
        else:
            hi = mid
        if (hi - lo) <= relative_tolerance * max(mid, 1.0e-16):
            converged = True
            break
    if result is None:
        raise NaturalCirculationUnavailableError("coupled power-imposed solve produced no residual")
    notes = list(result.notes)
    notes.append(
        "coupled power-imposed steady state: Delta T = Q / (m_dot * cp) iterated with M4-T04 cp"
    )
    notes.append("measured heater Delta T is not held fixed")
    if not converged:
        notes.append("coupled power-imposed iteration did not reach the mass-flow tolerance")
    details = dict(result.details)
    details.update(
        {
            "heater_power_W": q,
            "heater_delta_T_K": delta_t,
            "cp_J_kgK": cp,
            "loop_average_temperature_K": t_avg,
            "coupled_iterations": iterations,
            "coupled_converged": converged,
        }
    )
    usable = False
    coupled = LoopBalanceResult(
        mass_flow_kg_s=result.mass_flow_kg_s,
        buoyancy_pressure_Pa=result.buoyancy_pressure_Pa,
        friction_pressure_Pa=result.friction_pressure_Pa,
        form_loss_pressure_Pa=result.form_loss_pressure_Pa,
        acceleration_pressure_Pa=result.acceleration_pressure_Pa,
        pump_pressure_rise_Pa=result.pump_pressure_rise_Pa,
        residual_Pa=result.residual_Pa,
        iterations=iterations,
        converged=converged,
        two_phase=result.two_phase,
        segment_reynolds=result.segment_reynolds,
        flags=result.flags,
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
        details=details,
    )
    solved_segments = list(segment_builder(delta_t))
    return apply_approved_annex13_scoped_criterion(
        coupled,
        solved_segments,
        coolant_id=cid,
        heater_power_W=q,
        loop_average_temperature_K=t_avg,
        pressure_Pa=p,
    )


def iaea_tecdoc_1474_modified_grashof(
    *,
    heater_power_W: float,
    loop_height_m: float,
    hydraulic_diameter_m: float,
    flow_area_m2: float,
    rho_kg_m3: float,
    mu_Pa_s: float,
    cp_J_kgK: float,
    beta_per_K: float,
    gravity_m_s2: float = STANDARD_GRAVITY_M_S2,
) -> dict[str, float]:
    """IAEA-TECDOC-1474 nomenclature: Gr_m = D^3 rho^2 beta g Delta T_r / mu^2.

    Delta T_r = Q_h H / (A mu Cp).
    """
    q = _pos("heater_power_W", heater_power_W)
    h = _pos("loop_height_m", loop_height_m)
    d = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    area = _pos("flow_area_m2", flow_area_m2)
    rho = _pos("rho_kg_m3", rho_kg_m3)
    mu = _pos("mu_Pa_s", mu_Pa_s)
    cp = _pos("cp_J_kgK", cp_J_kgK)
    beta = _finite("beta_per_K", beta_per_K)
    g = _pos("gravity_m_s2", gravity_m_s2)
    delta_t_r = q * h / (area * mu * cp)
    gr_m = (d**3) * (rho**2) * beta * g * delta_t_r / (mu**2)
    return {"delta_T_r_K": delta_t_r, "Gr_m": gr_m}


def iaea_tecdoc_1474_annex13_reynolds(
    *,
    gr_m: float,
    n_g: float,
    delta_zc_m: float,
    loop_height_m: float,
    regime: str,
) -> dict[str, Any]:
    """IAEA-TECDOC-1474 Annex 13 Eqs. (20) and (21).

    (Gr_m)_Delta zc = Gr_m * Delta zc / H, because Delta T_r is defined with H.
    Eq. (20) laminar: Re = 0.1768 * [(Gr_m)_Delta zc / N_G]^0.5
    Eq. (21) turbulent: Re = 1.96 * [(Gr_m)_Delta zc / N_G]^(1/2.75)
    These equations apply only when the whole loop is laminar or wholly turbulent.
    """
    gr = _pos("gr_m", gr_m)
    ng = _pos("n_g", n_g)
    dzc = _pos("delta_zc_m", delta_zc_m)
    h = _pos("loop_height_m", loop_height_m)
    gr_dzc = gr * dzc / h
    group = gr_dzc / ng
    if regime == "laminar":
        re = IAEA_1474_LAMINAR_C * group**IAEA_1474_LAMINAR_EXPONENT
        equation = "IAEA-TECDOC-1474 Annex 13 Eq. (20)"
    elif regime == "turbulent":
        re = IAEA_1474_TURBULENT_C * group**IAEA_1474_TURBULENT_EXPONENT
        equation = "IAEA-TECDOC-1474 Annex 13 Eq. (21)"
    else:
        raise NaturalCirculationInputError("regime must be 'laminar' or 'turbulent'")
    return {
        "reynolds": re,
        "Gr_m_delta_zc": gr_dzc,
        "N_G": ng,
        "equation": equation,
        "regime": regime,
    }


def uniform_loop_geometric_number(
    *,
    total_length_m: float,
    hydraulic_diameter_m: float,
    k_total: float,
    friction_factor: float,
) -> float:
    """IAEA-TECDOC-1474 Eq. (23) with Le = K D / f from Eq. (10)."""
    lt = _pos("total_length_m", total_length_m)
    d = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    k = _finite("k_total", k_total)
    f = _pos("friction_factor", friction_factor)
    if k < 0.0:
        raise NaturalCirculationInputError("k_total must be >= 0")
    leff = lt + k * d / f
    return leff / d


def annex13_self_consistent_reynolds(
    *,
    heater_power_W: float,
    loop_height_m: float,
    hydraulic_diameter_m: float,
    flow_area_m2: float,
    rho_kg_m3: float,
    mu_Pa_s: float,
    cp_J_kgK: float,
    beta_per_K: float,
    total_length_m: float,
    k_total: float,
    delta_zc_m: float,
    relative_roughness: float,
    regime: str,
    gravity_m_s2: float = STANDARD_GRAVITY_M_S2,
) -> dict[str, Any]:
    """Annex 13 Eq. (20) or (21) with N_G from Eq. (23) and f at the correlation Re.

    The friction factor is Churchill (1977) evaluated at the correlation Reynolds
    number and iterated until Re is self-consistent.
    """
    if regime not in {"laminar", "turbulent"}:
        raise NaturalCirculationInputError("regime must be 'laminar' or 'turbulent'")
    gr = iaea_tecdoc_1474_modified_grashof(
        heater_power_W=heater_power_W,
        loop_height_m=loop_height_m,
        hydraulic_diameter_m=hydraulic_diameter_m,
        flow_area_m2=flow_area_m2,
        rho_kg_m3=rho_kg_m3,
        mu_Pa_s=mu_Pa_s,
        cp_J_kgK=cp_J_kgK,
        beta_per_K=beta_per_K,
        gravity_m_s2=gravity_m_s2,
    )
    reynolds = 1000.0 if regime == "laminar" else 5000.0
    friction_factor = None
    n_g = None
    annex = None
    for _ in range(60):
        friction = churchill_friction_factor(reynolds, relative_roughness)
        if friction.friction_factor is None:
            raise NaturalCirculationUnavailableError(
                "Churchill friction factor unavailable at the Annex 13 correlation Reynolds number"
            )
        friction_factor = float(friction.friction_factor)
        n_g = uniform_loop_geometric_number(
            total_length_m=total_length_m,
            hydraulic_diameter_m=hydraulic_diameter_m,
            k_total=k_total,
            friction_factor=friction_factor,
        )
        annex = iaea_tecdoc_1474_annex13_reynolds(
            gr_m=gr["Gr_m"],
            n_g=n_g,
            delta_zc_m=delta_zc_m,
            loop_height_m=loop_height_m,
            regime=regime,
        )
        re_new = float(annex["reynolds"])
        if abs(re_new - reynolds) <= 1.0e-12 * max(re_new, 1.0):
            reynolds = re_new
            break
        reynolds = re_new
    if annex is None or friction_factor is None or n_g is None:
        raise NaturalCirculationUnavailableError("Annex 13 self-consistent Reynolds iteration failed")
    return {
        "reynolds": float(annex["reynolds"]),
        "equation": annex["equation"],
        "regime": regime,
        "Gr_m": gr["Gr_m"],
        "delta_T_r_K": gr["delta_T_r_K"],
        "Gr_m_delta_zc": annex["Gr_m_delta_zc"],
        "N_G": n_g,
        "friction_factor": friction_factor,
        "friction_factor_basis": "Churchill (1977) at the correlation Reynolds number",
    }


def _loop_elevation_span_m(segments: Sequence[LoopSegment]) -> float:
    elevation = 0.0
    samples = [0.0]
    for segment in segments:
        elevation += float(segment.elevation_change_m)
        samples.append(elevation)
    return max(samples) - min(samples)


def _segment_midpoint_elevations_m(segments: Sequence[LoopSegment]) -> list[float]:
    elevation = 0.0
    mids: list[float] = []
    for segment in segments:
        start = elevation
        elevation += float(segment.elevation_change_m)
        mids.append(0.5 * (start + elevation))
    return mids


def _thermal_centre_elevation_m(
    segments: Sequence[LoopSegment], roles: set[str]
) -> float | None:
    mids = _segment_midpoint_elevations_m(segments)
    weight = 0.0
    moment = 0.0
    for segment, mid in zip(segments, mids, strict=True):
        if segment.role in roles:
            length = float(segment.length_m)
            weight += length
            moment += length * mid
    if weight <= 0.0:
        return None
    return moment / weight


def classify_annex13_loop_regime(segment_reynolds: Sequence[float]) -> str:
    if not segment_reynolds:
        return "unavailable"
    if all(re <= ANNEX13_LAMINAR_RE_MAX for re in segment_reynolds):
        return "laminar"
    if all(re >= ANNEX13_TURBULENT_RE_MIN for re in segment_reynolds):
        return "turbulent"
    return "transition"


def apply_approved_annex13_scoped_criterion(
    result: LoopBalanceResult,
    segments: Sequence[LoopSegment],
    *,
    coolant_id: str,
    heater_power_W: float | None,
    loop_average_temperature_K: float | None,
    pressure_Pa: float | None,
) -> LoopBalanceResult:
    """Apply the 29 December 2026 approved Annex 13 scoped acceptance criterion.

    Inside the approved scope, and only when the coupled solver agrees with
    Annex 13 Eqs. (20)/(21) within 2 percent, unvalidated_loop_solver is lifted.
    Outside that scope the loop remains fenced.
    """
    notes = list(result.notes)
    details = dict(result.details)
    reasons: list[str] = []
    diameters = [float(s.hydraulic_diameter_m) for s in segments]
    areas = [float(s.flow_area_m2) for s in segments]
    d_h = diameters[0] if diameters else None
    area = areas[0] if areas else None
    uniform_diameter = bool(diameters) and all(
        abs(d - diameters[0]) <= 1.0e-12 * max(abs(diameters[0]), 1.0) for d in diameters
    )
    height_m = _loop_elevation_span_m(segments) if segments else None
    total_length_m = sum(float(s.length_m) for s in segments)
    k_total = 0.0
    roughness_values: list[float] = []
    for segment in segments:
        for loss in segment.form_losses:
            k_total += float(loss["K"])
        if segment.relative_roughness is not None:
            roughness_values.append(float(segment.relative_roughness))
    heater_z = _thermal_centre_elevation_m(segments, {"heater"})
    cooler_z = _thermal_centre_elevation_m(segments, {"cooler"})
    delta_zc_m = None if heater_z is None or cooler_z is None else abs(cooler_z - heater_z)
    regime = classify_annex13_loop_regime(result.segment_reynolds)
    record: dict[str, Any] = {
        "criterion": ANNEX13_SCOPED_CRITERION,
        "approval_date": "2026-12-29",
        "approver": "Astra",
        "agreement_relative_limit": ANNEX13_SCOPED_AGREEMENT_RELATIVE,
        "database_diameter_m": list(ANNEX13_DATABASE_DIAMETER_M),
        "database_height_m": list(ANNEX13_DATABASE_HEIGHT_M),
        "uniform_diameter": uniform_diameter,
        "hydraulic_diameter_m": d_h,
        "loop_height_m": height_m,
        "delta_zc_m": delta_zc_m,
        "k_total": k_total,
        "regime": regime,
        "heater_power_W": heater_power_W,
        "in_approved_scope": False,
        "criterion_satisfied": False,
    }

    if result.two_phase:
        reasons.append("two-phase natural circulation is outside the approved Annex 13 scope")
    if not uniform_diameter:
        reasons.append("non-uniform-diameter loops are outside the approved Annex 13 scope")
    if d_h is None or not (ANNEX13_DATABASE_DIAMETER_M[0] <= d_h <= ANNEX13_DATABASE_DIAMETER_M[1]):
        reasons.append(
            f"hydraulic diameter {d_h} m is outside the Annex 13 database D = 6-40 mm"
        )
    if height_m is None or not (
        ANNEX13_DATABASE_HEIGHT_M[0] <= height_m <= ANNEX13_DATABASE_HEIGHT_M[1]
    ):
        reasons.append(
            f"loop height {height_m} m is outside the Annex 13 database H = 0.38-2.3 m"
        )
    if regime == "transition":
        reasons.append(
            "transition-regime loops are outside Annex 13 Eqs. (20)/(21) applicability"
        )
    if regime == "unavailable":
        reasons.append("segment Reynolds numbers are unavailable")
    if heater_power_W is None or loop_average_temperature_K is None or pressure_Pa is None:
        reasons.append(
            "coupled heater power, loop-average temperature and pressure are required "
            "to evaluate the Annex 13 scoped criterion"
        )
    if delta_zc_m is None or delta_zc_m <= 0.0:
        reasons.append("heater and cooler thermal-centre elevations are required for Delta zc")
    if not roughness_values:
        reasons.append("relative roughness is required for the Annex 13 N_G friction factor")
    elif any(abs(rr - roughness_values[0]) > 1.0e-15 for rr in roughness_values):
        reasons.append("Annex 13 N_G uses one loop friction factor; relative roughness is not uniform")
    if any(s.geometry != "pipe" for s in segments):
        reasons.append("Annex 13 Eqs. (20)/(21) apply to uniform-diameter pipe loops")

    in_scope = not reasons
    record["in_approved_scope"] = in_scope
    record["scope_reasons"] = list(reasons)

    lifted = False
    if in_scope and result.converged:
        cid = resolve_coolant_id(coolant_id)
        t_avg = float(loop_average_temperature_K)
        p = float(pressure_Pa)
        state = evaluate_coolant_state(cid, t_avg, p)
        if None in (state.rho, state.mu, state.cp) or area is None or d_h is None:
            reasons.append("loop-average density, viscosity or cp unavailable for Annex 13")
            record["scope_reasons"] = list(reasons)
            record["in_approved_scope"] = False
        else:
            beta, _beta_flags, _beta_usable = volumetric_expansion_coefficient(cid, t_avg, p)
            annex = annex13_self_consistent_reynolds(
                heater_power_W=float(heater_power_W),
                loop_height_m=float(height_m),
                hydraulic_diameter_m=float(d_h),
                flow_area_m2=float(area),
                rho_kg_m3=float(state.rho),
                mu_Pa_s=float(state.mu),
                cp_J_kgK=float(state.cp),
                beta_per_K=beta,
                total_length_m=total_length_m,
                k_total=k_total,
                delta_zc_m=float(delta_zc_m),
                relative_roughness=roughness_values[0],
                regime=regime,
            )
            re_solver = (result.mass_flow_kg_s / float(area)) * float(d_h) / float(state.mu)
            re_annex = float(annex["reynolds"])
            relative = abs(re_solver - re_annex) / re_annex
            record.update(
                {
                    "solver_reynolds": re_solver,
                    "annex13_reynolds": re_annex,
                    "relative_difference": (re_solver - re_annex) / re_annex,
                    "absolute_relative_difference": relative,
                    "annex13": annex,
                }
            )
            if relative <= ANNEX13_SCOPED_AGREEMENT_RELATIVE:
                lifted = True
                record["criterion_satisfied"] = True
            else:
                reasons.append(
                    "coupled solver Reynolds number differs from Annex 13 by more than 2 percent"
                )
                record["scope_reasons"] = list(reasons)

    details["annex13_scoped_acceptance"] = record
    flags = list(result.flags)
    usable = result.usable_for_final_margins
    if lifted:
        flags = [f for f in flags if f.flag != UNVALIDATED_LOOP_SOLVER_FLAG]
        notes = [
            n
            for n in notes
            if n
            != "unvalidated loop solver: no retrieved cited loop case was reproduced from published inputs"
        ]
        notes.append(ANNEX13_SCOPED_CRITERION)
        notes.append(
            "unvalidated_loop_solver lifted: coupled solver agrees with Annex 13 "
            f"{record['annex13']['equation']} within 2 percent inside the approved scope"
        )
        usable = bool(result.converged) and not flags
    else:
        notes.append(
            "unvalidated_loop_solver remains set: the approved Annex 13 scoped criterion "
            "is not satisfied or the loop is outside the approved scope"
        )
        if reasons:
            notes.extend(reasons)
        usable = False
        if not any(f.flag == UNVALIDATED_LOOP_SOLVER_FLAG for f in flags):
            flags.append(
                ValidityFlag(
                    LOOP_ID,
                    "loop_solver_validation",
                    0.0,
                    "cited loop case reproduced from published inputs",
                    flag=UNVALIDATED_LOOP_SOLVER_FLAG,
                )
            )
    return LoopBalanceResult(
        mass_flow_kg_s=result.mass_flow_kg_s,
        buoyancy_pressure_Pa=result.buoyancy_pressure_Pa,
        friction_pressure_Pa=result.friction_pressure_Pa,
        form_loss_pressure_Pa=result.form_loss_pressure_Pa,
        acceleration_pressure_Pa=result.acceleration_pressure_Pa,
        pump_pressure_rise_Pa=result.pump_pressure_rise_Pa,
        residual_Pa=result.residual_Pa,
        iterations=result.iterations,
        converged=result.converged,
        two_phase=result.two_phase,
        segment_reynolds=result.segment_reynolds,
        flags=tuple(dict.fromkeys(flags)),
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
        details=details,
    )
