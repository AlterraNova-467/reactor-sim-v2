"""Single-phase friction factors and channel pressure drops (M4-T05).

Approved correlations (data/thermal_hydraulics/approved_correlations.json, records
F1, F2, F3, F4 and F5; Nuclear engineer pre-M4 sign-off item 4):

- F3 Churchill (1977) Darcy friction factor for all pipe-flow regimes, with the
  original-paper coefficient 2.457:
    f = 8 [(8/Re)^12 + 1/(A + B)^1.5]^(1/12)
    A = [2.457 ln(1/((7/Re)^0.9 + 0.27 eps/D))]^16
    B = (37530/Re)^16
  Churchill, S.W. (1977), Chemical Engineering 84(24):91-92, as given in IAEA (2024),
  Sodium Coolant Handbook: Thermal Hydraulic Correlations, IAEAL 24-01660, Section
  4.1.1.17, Eq. (333). Relative roughness outside 0 <= eps/D <= 0.05 is flagged.
- F1 laminar pipe Darcy f = 64/Re and F2 Colebrook-White (1939)
  1/sqrt(f) = -2 log10[eps/(3.7 D) + 2.51/(Re sqrt(f))], retained as handbook
  references for unit tests (IAEA (2024) Eqs. (307)-(308) and (319)).
- F4 Subbotin et al. (1972) laminar bare-rod bundle friction f = (64/Re) K, with K
  from IAEA (2024) Table 33 (linear interpolation between tabulated P/D nodes, no
  extrapolation) or the approximate fits K = 0.41 + 1.9 (P/D - 1)^(1/3) (triangular)
  and K = 0.41 + 1.9 (P/D - 1)^(1/2) (square), 1.0 <= P/D <= 2.0 (IAEA (2024)
  Section 4.1.3.2, Eqs. (412)-(414)).
- F5 Cheng-Todreas (1986) bare-rod bundle friction, replacing Presser (1967). For the
  interior subchannel of an infinite bare-rod array (the pin-centered subchannel of the
  M4-T03 mesh):
    laminar    (Re <= Re_bL):          f = C_fL / Re
    turbulent  (Re >= Re_bT):          f = C_fT / Re^0.18
    transition (Re_bL < Re < Re_bT):   f = (C_fL/Re) (1 - Psi)^(1/3)
                                           + (C_fT/Re^0.18) Psi^(1/3)
    Psi = (log10 Re - log10 Re_bL) / (log10 Re_bT - log10 Re_bL)
    log10(Re_bL/300) = 1.7 (P/D - 1);  log10(Re_bT/10000) = 0.7 (P/D - 1)
    C_f = a0 + a1 (P/D - 1) + a2 (P/D - 1)^2
  Coefficients from Cheng, S.K. and Todreas, N.E., DOE/ET/37240-109 (MIT, August 1984),
  Tables 4.1 (triangular laminar), 4.6 (triangular turbulent), 4.7 (square laminar) and
  4.8 (square turbulent), the bare-rod basis of Cheng and Todreas (1986), Nucl. Eng.
  Des. 92(2):227-251; transition equations as given in ANL/NSE-21/33 (DASSH Theory
  Manual, 2021) Eqs. (4-10)-(4-15). Approved P/D range 1.0 <= P/D <= 1.42.

Pressure drops (Darcy convention):
- friction    dP_fric = f (L / D_h) G^2 / (2 rho)
- form loss   dP_form = K G^2 / (2 rho), K from explicit cited design inputs
  (F8-IDELCHIK-1994-FORM-LOSSES); never defaulted.
- elevation   dP_grav = rho g dz, g = 9.80665 m/s^2 (standard gravity).
- acceleration dP_acc = G^2 (1/rho_out - 1/rho_in)
- total       dP_total = dP_fric + dP_form + dP_grav + dP_acc

Parallel channels sharing inlet and outlet plena are solved for the flow split that
gives equal total pressure drop and conserves the total core mass flow.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import ValidityFlag
from physics.thermal_hydraulics.inputs import (
    MissingTHInputError,
    require_form_loss_coefficients,
    require_surface_roughness_m,
)

STANDARD_GRAVITY_M_S2 = 9.80665
# Gravity points toward decreasing elevation. Core coordinates use +z upward.
DEFAULT_GRAVITY_DIRECTION = (0.0, 0.0, -1.0)
VERTICAL_CHANNEL_AXIS = (0.0, 0.0, 1.0)
INCLINATION_FROM_VERTICAL_DEG_RANGE = (0.0, 180.0)
VERTICAL_ELEVATION_SCALE_TOLERANCE = 1.0e-12

CHURCHILL_ID = "F3-CHURCHILL-1977"
LAMINAR_PIPE_ID = "F1-LAMINAR-PIPE"
COLEBROOK_ID = "F2-COLEBROOK-WHITE-1939"
SUBBOTIN_ID = "F4-SUBBOTIN-1972-LAMINAR-BUNDLE"
CHENG_TODREAS_ID = "F5-BARE-ROD-BUNDLE-TURBULENT"
FORM_LOSS_ID = "F8-IDELCHIK-1994-FORM-LOSSES"

CHURCHILL_A_COEFFICIENT = 2.457
CHURCHILL_RELATIVE_ROUGHNESS_RANGE = (0.0, 0.05)

SQUARE = "square"
TRIANGULAR = "triangular"
LATTICE_TYPES = (SQUARE, TRIANGULAR)

SUBBOTIN_P_OVER_D_RANGE = (1.0, 2.0)
# IAEA (2024) Sodium Coolant Handbook, Table 33.
SUBBOTIN_TABLE_33: dict[str, tuple[tuple[float, float], ...]] = {
    TRIANGULAR: (
        (1.0, 0.407),
        (1.02, 0.663),
        (1.05, 0.966),
        (1.10, 1.274),
        (1.20, 1.56),
        (1.30, 1.715),
        (1.40, 1.834),
        (1.50, 1.940),
        (2.0, 2.46),
    ),
    SQUARE: (
        (1.0, 0.405),
        (1.02, 0.518),
        (1.05, 0.679),
        (1.10, 0.913),
        (1.20, 1.264),
        (1.30, 1.510),
        (1.40, 1.699),
        (1.50, 1.858),
        (2.0, 2.51),
    ),
}

CHENG_TODREAS_P_OVER_D_RANGE = (1.0, 1.42)
CHENG_TODREAS_FIT_P_OVER_D_MAX = 1.5
CHENG_TODREAS_TURBULENT_EXPONENT = 0.18
# DOE/ET/37240-109 Tables 4.1, 4.6, 4.7, 4.8: interior (infinite array) subchannel.
# (a0, a1, a2) for P/D <= 1.1 and for P/D > 1.1.
CHENG_TODREAS_BARE_ROD_COEFFICIENTS: dict[str, dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]]] = {
    TRIANGULAR: {
        "laminar": ((26.00, 888.2, -3334.0), (62.97, 216.9, -190.2)),
        "turbulent": ((0.09378, 1.398, -8.664), (0.1458, 0.03632, -0.03333)),
    },
    SQUARE: {
        "laminar": ((26.37, 374.2, -493.9), (35.55, 263.7, -190.9)),
        "turbulent": ((0.09423, 0.5806, -1.239), (0.1339, 0.09059, -0.09926)),
    },
}


class FrictionInputError(ValueError):
    """Raised when friction or pressure-drop inputs are physically invalid."""


@dataclass(frozen=True)
class FrictionFactorResult:
    """Darcy friction factor with correlation, regime and validity flags."""

    correlation_id: str
    friction_factor: float | None
    regime: str
    reynolds: float
    parameters: Mapping[str, Any] = field(default_factory=dict)
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def out_of_validity_range(self) -> bool:
        return len(self.flags) > 0

    @property
    def usable_for_final_margins(self) -> bool:
        return self.friction_factor is not None and not self.flags

    def as_dict(self) -> dict[str, Any]:
        return {
            "correlation_id": self.correlation_id,
            "friction_factor": self.friction_factor,
            "regime": self.regime,
            "reynolds": self.reynolds,
            "parameters": dict(self.parameters),
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


def _positive(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise FrictionInputError(f"{name} must be positive and finite, got {value}")
    return value


def _finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise FrictionInputError(f"{name} must be finite, got {value}")
    return value


def _lattice(lattice_type: str) -> str:
    lt = str(lattice_type).lower()
    if lt in ("hexagonal", "hex"):
        lt = TRIANGULAR
    if lt not in LATTICE_TYPES:
        raise FrictionInputError(
            f"lattice_type must be 'square' or 'triangular' (hexagonal), got {lattice_type!r}"
        )
    return lt


def _range_flag(
    correlation: str, variable: str, value: float, lo: float | None, hi: float | None
) -> ValidityFlag | None:
    if lo is not None and value < lo:
        return ValidityFlag(correlation, variable, value, (lo, hi) if hi is not None else f">= {lo}")
    if hi is not None and value > hi:
        return ValidityFlag(correlation, variable, value, (lo, hi) if lo is not None else f"<= {hi}")
    return None


# --------------------------------------------------------------------------------------
# Pipe friction
# --------------------------------------------------------------------------------------


def laminar_pipe_friction_factor(reynolds: float) -> float:
    """F1 laminar pipe Darcy friction factor 64/Re (handbook reference)."""
    return 64.0 / _positive("reynolds", reynolds)


def colebrook_white_friction_factor(
    reynolds: float, relative_roughness: float, tolerance: float = 1e-12
) -> float:
    """F2 Colebrook-White Darcy friction factor, solved by fixed-point iteration."""
    re = _positive("reynolds", reynolds)
    rr = float(relative_roughness)
    if rr < 0.0 or not math.isfinite(rr):
        raise FrictionInputError(f"relative_roughness must be finite and >= 0, got {rr}")
    f = 0.02
    for _ in range(500):
        inv = -2.0 * math.log10(rr / 3.7 + 2.51 / (re * math.sqrt(f)))
        f_new = 1.0 / (inv * inv)
        if abs(f_new - f) <= tolerance * f_new:
            return f_new
        f = f_new
    return f


def churchill_friction_factor(
    reynolds: float,
    relative_roughness: float | None = None,
    *,
    design: Mapping[str, Any] | None = None,
    hydraulic_diameter_m: float | None = None,
) -> FrictionFactorResult:
    """F3 Churchill (1977) Darcy friction factor for laminar, transition and turbulent flow.

    The relative roughness eps/D must be explicit: pass relative_roughness, or pass the
    design (thermal_hydraulics.surface_roughness_m, raising MissingTHInputError when
    absent) together with hydraulic_diameter_m. A smooth wall is eps/D = 0.0 stated
    explicitly; nothing is defaulted.
    """
    re = _positive("reynolds", reynolds)
    notes: list[str] = []
    if relative_roughness is None:
        if design is None or hydraulic_diameter_m is None:
            raise MissingTHInputError(
                "rough_wall_friction",
                ["relative_roughness (or design with thermal_hydraulics.surface_roughness_m and hydraulic_diameter_m)"],
            )
        eps = require_surface_roughness_m(design)
        d_h = _positive("hydraulic_diameter_m", hydraulic_diameter_m)
        rr = eps / d_h
        notes.append(f"relative roughness eps/D = {eps} m / {d_h} m from thermal_hydraulics.surface_roughness_m")
    else:
        rr = float(relative_roughness)
        if not math.isfinite(rr) or rr < 0.0:
            raise FrictionInputError(f"relative_roughness must be finite and >= 0, got {rr}")
    if rr == 0.0:
        notes.append("smooth-wall assumption recorded: relative roughness eps/D = 0 explicitly")
    a = (CHURCHILL_A_COEFFICIENT * math.log(1.0 / ((7.0 / re) ** 0.9 + 0.27 * rr))) ** 16
    b = (37530.0 / re) ** 16
    f = 8.0 * ((8.0 / re) ** 12 + 1.0 / (a + b) ** 1.5) ** (1.0 / 12.0)
    flags: list[ValidityFlag] = []
    fl = _range_flag(CHURCHILL_ID, "relative_roughness", rr, *CHURCHILL_RELATIVE_ROUGHNESS_RANGE)
    if fl is not None:
        flags.append(fl)
    if re <= 2300.0:
        regime = "laminar"
    elif re < 4000.0:
        regime = "transition"
    else:
        regime = "turbulent"
    return FrictionFactorResult(
        correlation_id=CHURCHILL_ID,
        friction_factor=f,
        regime=regime,
        reynolds=re,
        parameters={"relative_roughness": rr},
        flags=tuple(flags),
        notes=tuple(notes),
    )


# --------------------------------------------------------------------------------------
# Bare-rod bundle friction
# --------------------------------------------------------------------------------------


def subbotin_form_factor_K(
    pitch_over_diameter: float, lattice_type: str, method: str = "table_33"
) -> float:
    """Subbotin laminar bundle form factor K (IAEA 2024 Table 33 or Eqs. (413)-(414))."""
    lt = _lattice(lattice_type)
    pd = _positive("pitch_over_diameter", pitch_over_diameter)
    if method == "approximate":
        if lt == TRIANGULAR:
            return 0.41 + 1.9 * (pd - 1.0) ** (1.0 / 3.0) if pd >= 1.0 else 0.41
        return 0.41 + 1.9 * math.sqrt(pd - 1.0) if pd >= 1.0 else 0.41
    if method != "table_33":
        raise FrictionInputError(f"method must be 'table_33' or 'approximate', got {method!r}")
    table = SUBBOTIN_TABLE_33[lt]
    if pd <= table[0][0]:
        return table[0][1]
    if pd >= table[-1][0]:
        return table[-1][1]
    for (x0, y0), (x1, y1) in itertools.pairwise(table):
        if x0 <= pd <= x1:
            if pd == x0:
                return y0
            if pd == x1:
                return y1
            return y0 + (y1 - y0) * (pd - x0) / (x1 - x0)
    raise FrictionInputError("unreachable interpolation state")


def subbotin_laminar_bundle_friction_factor(
    reynolds: float,
    pitch_over_diameter: float,
    lattice_type: str,
    method: str = "table_33",
) -> FrictionFactorResult:
    """F4 Subbotin et al. (1972) laminar bare-rod bundle Darcy friction factor (64/Re) K."""
    re = _positive("reynolds", reynolds)
    pd = _positive("pitch_over_diameter", pitch_over_diameter)
    lt = _lattice(lattice_type)
    k = subbotin_form_factor_K(pd, lt, method)
    flags: list[ValidityFlag] = []
    fl = _range_flag(SUBBOTIN_ID, "P_over_D", pd, *SUBBOTIN_P_OVER_D_RANGE)
    if fl is not None:
        flags.append(fl)
    notes = [f"K from {'IAEA (2024) Table 33 linear interpolation' if method == 'table_33' else 'IAEA (2024) approximate fit Eq. (413)/(414)'}"]
    re_bl, _ = cheng_todreas_regime_boundaries(pd)
    if re > re_bl:
        notes.append(
            "Subbotin et al. (1972) is the approved laminar bundle correlation; Re exceeds the Cheng-Todreas laminar-transition boundary Re_bL"
        )
        flags.append(ValidityFlag(SUBBOTIN_ID, "Re", re, f"laminar bundle flow (Re <= Re_bL = {re_bl:.6g})"))
    return FrictionFactorResult(
        correlation_id=SUBBOTIN_ID,
        friction_factor=64.0 / re * k,
        regime="laminar",
        reynolds=re,
        parameters={"K": k, "P_over_D": pd, "lattice_type": lt, "method": method},
        flags=tuple(flags),
        notes=tuple(notes),
    )


def cheng_todreas_regime_boundaries(pitch_over_diameter: float) -> tuple[float, float]:
    """Cheng-Todreas bundle laminar-transition and transition-turbulent Reynolds numbers."""
    pd = _positive("pitch_over_diameter", pitch_over_diameter)
    re_bl = 300.0 * 10.0 ** (1.7 * (pd - 1.0))
    re_bt = 10000.0 * 10.0 ** (0.7 * (pd - 1.0))
    return re_bl, re_bt


def cheng_todreas_bare_rod_constant(
    pitch_over_diameter: float, lattice_type: str, regime: str
) -> float:
    """Bare-rod interior-subchannel friction constant C_fL or C_fT."""
    lt = _lattice(lattice_type)
    if regime not in ("laminar", "turbulent"):
        raise FrictionInputError(f"regime must be 'laminar' or 'turbulent', got {regime!r}")
    pd = _positive("pitch_over_diameter", pitch_over_diameter)
    low, high = CHENG_TODREAS_BARE_ROD_COEFFICIENTS[lt][regime]
    a0, a1, a2 = low if pd <= 1.1 else high
    x = pd - 1.0
    return a0 + a1 * x + a2 * x * x


def cheng_todreas_bare_rod_bundle_friction_factor(
    reynolds: float, pitch_over_diameter: float, lattice_type: str
) -> FrictionFactorResult:
    """F5 Cheng-Todreas (1986) bare-rod bundle Darcy friction factor (interior subchannel)."""
    re = _positive("reynolds", reynolds)
    pd = _positive("pitch_over_diameter", pitch_over_diameter)
    lt = _lattice(lattice_type)
    c_fl = cheng_todreas_bare_rod_constant(pd, lt, "laminar")
    c_ft = cheng_todreas_bare_rod_constant(pd, lt, "turbulent")
    re_bl, re_bt = cheng_todreas_regime_boundaries(pd)
    params: dict[str, Any] = {
        "C_fL": c_fl,
        "C_fT": c_ft,
        "Re_bL": re_bl,
        "Re_bT": re_bt,
        "P_over_D": pd,
        "lattice_type": lt,
        "subchannel": "interior (infinite bare-rod array)",
    }
    if re <= re_bl:
        f = c_fl / re
        regime = "laminar"
    elif re >= re_bt:
        f = c_ft / re**CHENG_TODREAS_TURBULENT_EXPONENT
        regime = "turbulent"
    else:
        psi = (math.log10(re) - math.log10(re_bl)) / (math.log10(re_bt) - math.log10(re_bl))
        f = (c_fl / re) * (1.0 - psi) ** (1.0 / 3.0) + (
            c_ft / re**CHENG_TODREAS_TURBULENT_EXPONENT
        ) * psi ** (1.0 / 3.0)
        regime = "transition"
        params["intermittency_Psi"] = psi
    flags: list[ValidityFlag] = []
    fl = _range_flag(CHENG_TODREAS_ID, "P_over_D", pd, *CHENG_TODREAS_P_OVER_D_RANGE)
    if fl is not None:
        flags.append(fl)
    notes = [
        "Cheng-Todreas (1986) bare-rod constants for the interior subchannel (DOE/ET/37240-109 Tables 4.1, 4.6, 4.7, 4.8); edge and corner subchannels and duct walls are not represented"
    ]
    return FrictionFactorResult(
        correlation_id=CHENG_TODREAS_ID,
        friction_factor=f,
        regime=regime,
        reynolds=re,
        parameters=params,
        flags=tuple(flags),
        notes=tuple(notes),
    )


def bare_rod_bundle_friction_factor(
    reynolds: float, pitch_over_diameter: float, lattice_type: str
) -> FrictionFactorResult:
    """Approved bare-rod bundle friction: Subbotin (F4) in the laminar bundle regime
    (Re <= Re_bL of Cheng-Todreas) and Cheng-Todreas (F5) in transition and turbulent flow.
    """
    re_bl, _ = cheng_todreas_regime_boundaries(pitch_over_diameter)
    if float(reynolds) <= re_bl:
        res = subbotin_laminar_bundle_friction_factor(reynolds, pitch_over_diameter, lattice_type)
        return res
    return cheng_todreas_bare_rod_bundle_friction_factor(reynolds, pitch_over_diameter, lattice_type)


# --------------------------------------------------------------------------------------
# Pressure-drop components
# --------------------------------------------------------------------------------------


def friction_pressure_drop_Pa(
    friction_factor: float, length_m: float, hydraulic_diameter_m: float, mass_flux: float, rho: float
) -> float:
    """dP_fric = f (L/D_h) G^2 / (2 rho), Darcy friction factor."""
    f = _positive("friction_factor", friction_factor)
    length = _positive("length_m", length_m)
    d_h = _positive("hydraulic_diameter_m", hydraulic_diameter_m)
    g = _finite("mass_flux", mass_flux)
    rho = _positive("rho", rho)
    return f * (length / d_h) * g * g / (2.0 * rho)


@dataclass(frozen=True)
class FormLossResult:
    pressure_drop_Pa: float
    losses: tuple[Mapping[str, Any], ...]
    notes: tuple[str, ...] = ()


def form_loss_pressure_drop_Pa(
    mass_flux: float,
    rho: float,
    *,
    design: Mapping[str, Any] | None = None,
    losses: Sequence[Mapping[str, Any]] | None = None,
    locations: Sequence[str] = (),
) -> FormLossResult:
    """dP_form = sum_i K_i G^2 / (2 rho) from explicit cited K coefficients.

    Provide the design (thermal_hydraulics.form_loss_coefficients) or an explicit list of
    loss entries with location, K and citation (or label). Missing K coefficients raise
    MissingTHInputError; no default K is used.
    """
    g = _finite("mass_flux", mass_flux)
    rho = _positive("rho", rho)
    if losses is None:
        if design is None:
            raise MissingTHInputError("form_losses", ["thermal_hydraulics.form_loss_coefficients"])
        entries = require_form_loss_coefficients(design, locations)
    else:
        entries = [dict(e) for e in losses]
        missing: list[str] = []
        for idx, e in enumerate(entries):
            if "K" not in e or not isinstance(e["K"], int | float) or isinstance(e["K"], bool):
                missing.append(f"form_loss_coefficients[{idx}].K")
            if not (e.get("citation") or e.get("label")):
                missing.append(f"form_loss_coefficients[{idx}].citation (or label)")
        declared = {str(e.get("location")) for e in entries}
        missing.extend(f"form_loss_coefficients[location={loc}]" for loc in locations if loc not in declared)
        if missing:
            raise MissingTHInputError("form_losses", missing)
    k_sum = 0.0
    notes: list[str] = []
    for e in entries:
        k = float(e["K"])
        if k < 0.0:
            raise FrictionInputError(f"form-loss K must be >= 0, got {k} at {e.get('location')!r}")
        k_sum += k
        unverified = not e.get("citation")
        notes.append(
            f"{e.get('location')}: K = {k} ({e.get('citation') or e.get('label')})"
            + (" [no citation: Unverified per Section 0.2]" if unverified else "")
        )
    return FormLossResult(
        pressure_drop_Pa=k_sum * g * g / (2.0 * rho),
        losses=tuple(entries),
        notes=tuple(notes),
    )


def normalize_gravity_direction(direction: Sequence[float]) -> tuple[float, float, float]:
    """Return a unit gravity vector in core coordinates. The zero vector is rejected."""
    if direction is None or len(tuple(direction)) != 3:
        raise FrictionInputError("gravity_direction must be a 3-component vector in core coordinates")
    values = tuple(float(component) for component in direction)
    if not all(math.isfinite(component) for component in values):
        raise FrictionInputError(f"gravity_direction must be finite, got {values}")
    norm = math.sqrt(values[0] * values[0] + values[1] * values[1] + values[2] * values[2])
    if norm == 0.0:
        raise FrictionInputError("gravity_direction must be a non-zero vector")
    return (values[0] / norm, values[1] / norm, values[2] / norm)


def validate_inclination_from_vertical_deg(angle_deg: float) -> float:
    """Inclination from vertical, degrees, in [0, 180]."""
    angle = _finite("inclination_from_vertical_deg", angle_deg)
    lo, hi = INCLINATION_FROM_VERTICAL_DEG_RANGE
    if angle < lo or angle > hi:
        raise FrictionInputError(
            f"inclination_from_vertical_deg must be in [{lo}, {hi}], got {angle}"
        )
    return angle


def channel_axis_from_inclination_deg(angle_deg: float) -> tuple[float, float, float]:
    """Unit channel axis in core coordinates. 0 deg is +z; 90 deg is +x."""
    angle = validate_inclination_from_vertical_deg(angle_deg)
    if angle == 0.0:
        return VERTICAL_CHANNEL_AXIS
    if angle == 90.0:
        return (1.0, 0.0, 0.0)
    if angle == 180.0:
        return (0.0, 0.0, -1.0)
    theta = math.radians(angle)
    return (math.sin(theta), 0.0, math.cos(theta))


def elevation_scale_factor(
    gravity_direction: Sequence[float] = DEFAULT_GRAVITY_DIRECTION,
    inclination_from_vertical_deg: float = 0.0,
) -> float:
    """Hydrostatic scale: -g_hat · channel_axis. Vertical default is 1."""
    g_hat = normalize_gravity_direction(gravity_direction)
    axis = channel_axis_from_inclination_deg(inclination_from_vertical_deg)
    return -(g_hat[0] * axis[0] + g_hat[1] * axis[1] + g_hat[2] * axis[2])


def channel_is_vertical_to_gravity(
    gravity_direction: Sequence[float] = DEFAULT_GRAVITY_DIRECTION,
    inclination_from_vertical_deg: float = 0.0,
) -> bool:
    """True when the channel axis is parallel to gravity."""
    scale = elevation_scale_factor(gravity_direction, inclination_from_vertical_deg)
    return abs(abs(scale) - 1.0) <= VERTICAL_ELEVATION_SCALE_TOLERANCE


def require_elevation_scale(elevation_scale: float) -> float:
    """Finite hydrostatic scale applied to axial elevation."""
    return _finite("elevation_scale", elevation_scale)


def elevation_pressure_drop_Pa(rho: float, dz_m: float) -> float:
    """dP_grav = rho g dz (dz positive for upward flow)."""
    return _positive("rho", rho) * STANDARD_GRAVITY_M_S2 * _finite("dz_m", dz_m)


def acceleration_pressure_drop_Pa(mass_flux: float, rho_in: float, rho_out: float) -> float:
    """dP_acc = G^2 (1/rho_out - 1/rho_in)."""
    g = _finite("mass_flux", mass_flux)
    return g * g * (1.0 / _positive("rho_out", rho_out) - 1.0 / _positive("rho_in", rho_in))


# --------------------------------------------------------------------------------------
# Channel pressure drop
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PressureDropSegment:
    """One axial segment with local properties evaluated at its bulk state."""

    length_m: float
    dz_m: float
    hydraulic_diameter_m: float
    rho: float
    mu: float


@dataclass(frozen=True)
class ChannelPressureDrop:
    channel_id: str
    mass_flow_kg_s: float
    mass_flux: float
    dP_fric_Pa: float
    dP_form_Pa: float
    dP_grav_Pa: float
    dP_acc_Pa: float
    dP_total_Pa: float
    segment_reynolds: tuple[float, ...]
    segment_friction_factors: tuple[float, ...]
    friction_correlations: tuple[str, ...]
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    upstream_usable_for_final_margins: bool = True

    @property
    def out_of_validity_range(self) -> bool:
        return len(self.flags) > 0

    @property
    def usable_for_final_margins(self) -> bool:
        return self.upstream_usable_for_final_margins and not self.flags

    def as_dict(self) -> dict[str, Any]:
        return {
            "channel_id": self.channel_id,
            "mass_flow_kg_s": self.mass_flow_kg_s,
            "mass_flux": self.mass_flux,
            "dP_fric_Pa": self.dP_fric_Pa,
            "dP_form_Pa": self.dP_form_Pa,
            "dP_grav_Pa": self.dP_grav_Pa,
            "dP_acc_Pa": self.dP_acc_Pa,
            "dP_total_Pa": self.dP_total_Pa,
            "segment_reynolds": list(self.segment_reynolds),
            "segment_friction_factors": list(self.segment_friction_factors),
            "friction_correlations": list(self.friction_correlations),
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


def channel_pressure_drop(
    channel_id: str,
    segments: Sequence[PressureDropSegment],
    mass_flow_kg_s: float,
    flow_area_m2: float,
    *,
    geometry: str = "pipe",
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    relative_roughness: float | None = None,
    form_losses: Sequence[Mapping[str, Any]] | None = None,
    rho_in: float | None = None,
    rho_out: float | None = None,
    upstream_usable_for_final_margins: bool = True,
) -> ChannelPressureDrop:
    """Total single-phase channel pressure drop dP_fric + dP_form + dP_grav + dP_acc.

    geometry 'pipe' uses Churchill (F3) with explicit relative_roughness; geometry
    'bare_rod_bundle' uses the approved bundle correlations (F4/F5) with explicit
    pitch_over_diameter and lattice_type. form_losses is an explicit list (may be empty
    only when the caller states there are no local losses by passing an empty list).
    """
    if not segments:
        raise FrictionInputError("at least one pressure-drop segment is required")
    m_dot = _positive("mass_flow_kg_s", mass_flow_kg_s)
    area = _positive("flow_area_m2", flow_area_m2)
    g = m_dot / area
    if form_losses is None:
        raise MissingTHInputError("form_losses", ["form_loss_coefficients (explicit list, empty only if the channel has no local losses)"])
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    dp_fric = 0.0
    dp_grav = 0.0
    res_re: list[float] = []
    res_f: list[float] = []
    corr: list[str] = []
    for seg in segments:
        rho = _positive("segment rho", seg.rho)
        mu = _positive("segment mu", seg.mu)
        re = g * _positive("segment hydraulic_diameter_m", seg.hydraulic_diameter_m) / mu
        if geometry == "pipe":
            if relative_roughness is None:
                raise MissingTHInputError("rough_wall_friction", ["relative_roughness"])
            fr = churchill_friction_factor(re, relative_roughness)
        elif geometry == "bare_rod_bundle":
            if pitch_over_diameter is None or lattice_type is None:
                raise FrictionInputError("bare_rod_bundle requires pitch_over_diameter and lattice_type")
            fr = bare_rod_bundle_friction_factor(re, pitch_over_diameter, lattice_type)
        else:
            raise FrictionInputError(f"geometry must be 'pipe' or 'bare_rod_bundle', got {geometry!r}")
        assert fr.friction_factor is not None
        dp_fric += friction_pressure_drop_Pa(
            fr.friction_factor, seg.length_m, seg.hydraulic_diameter_m, g, rho
        )
        dp_grav += elevation_pressure_drop_Pa(rho, seg.dz_m)
        res_re.append(re)
        res_f.append(fr.friction_factor)
        corr.append(fr.correlation_id)
        for fl in fr.flags:
            if fl not in flags:
                flags.append(fl)
        for n in fr.notes:
            if n not in notes:
                notes.append(n)
    form = form_loss_pressure_drop_Pa(g, segments[0].rho, losses=form_losses)
    notes.extend(form.notes)
    r_in = segments[0].rho if rho_in is None else rho_in
    r_out = segments[-1].rho if rho_out is None else rho_out
    dp_acc = acceleration_pressure_drop_Pa(g, r_in, r_out)
    total = dp_fric + form.pressure_drop_Pa + dp_grav + dp_acc
    return ChannelPressureDrop(
        channel_id=channel_id,
        mass_flow_kg_s=m_dot,
        mass_flux=g,
        dP_fric_Pa=dp_fric,
        dP_form_Pa=form.pressure_drop_Pa,
        dP_grav_Pa=dp_grav,
        dP_acc_Pa=dp_acc,
        dP_total_Pa=total,
        segment_reynolds=tuple(res_re),
        segment_friction_factors=tuple(res_f),
        friction_correlations=tuple(corr),
        flags=tuple(flags),
        notes=tuple(notes),
        upstream_usable_for_final_margins=upstream_usable_for_final_margins,
    )


# --------------------------------------------------------------------------------------
# Parallel-channel flow distribution
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ParallelChannelFlowDistribution:
    channel_ids: tuple[str, ...]
    mass_flow_kg_s: tuple[float, ...]
    total_mass_flow_kg_s: float
    common_pressure_drop_Pa: float
    channel_pressure_drops_Pa: tuple[float, ...]
    max_equal_dp_relative_residual: float
    iterations: int
    converged: bool
    flags: tuple[ValidityFlag, ...] = ()
    usable_for_final_margins: bool = True
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "channel_ids": list(self.channel_ids),
            "mass_flow_kg_s": list(self.mass_flow_kg_s),
            "total_mass_flow_kg_s": self.total_mass_flow_kg_s,
            "common_pressure_drop_Pa": self.common_pressure_drop_Pa,
            "channel_pressure_drops_Pa": list(self.channel_pressure_drops_Pa),
            "max_equal_dp_relative_residual": self.max_equal_dp_relative_residual,
            "iterations": self.iterations,
            "converged": self.converged,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


def solve_parallel_channel_flow(
    channel_ids: Sequence[str],
    pressure_drop_functions: Sequence[Callable[[float], ChannelPressureDrop]],
    total_mass_flow_kg_s: float,
    *,
    relative_tolerance: float = 1e-10,
    max_iterations: int = 200,
) -> ParallelChannelFlowDistribution:
    """Distribute total_mass_flow_kg_s among parallel channels at equal pressure drop.

    Each pressure_drop_functions[i](m_dot) returns the channel total pressure drop for
    channel mass flow m_dot. For a trial common dP, the channel flow is found by
    bisection (dP increases with m_dot for the forced-flow channels treated here), and the
    common dP is found by bisection on the total-flow residual.
    """
    if len(channel_ids) != len(pressure_drop_functions) or not channel_ids:
        raise FrictionInputError("channel_ids and pressure_drop_functions must be non-empty and equal length")
    m_total = _positive("total_mass_flow_kg_s", total_mass_flow_kg_s)
    n = len(channel_ids)
    iterations = 0

    def flow_for_dp(fn: Callable[[float], ChannelPressureDrop], dp: float) -> float:
        nonlocal iterations
        lo = m_total * 1e-9 / n
        hi = m_total * 2.0
        while evaluate(fn, hi).dP_total_Pa < dp:
            hi *= 2.0
            iterations += 1
            if iterations > 10000:
                raise FrictionInputError("could not bracket channel flow for the trial pressure drop")
        for _ in range(300):
            mid = 0.5 * (lo + hi)
            if evaluate(fn, mid).dP_total_Pa < dp:
                lo = mid
            else:
                hi = mid
            iterations += 1
            if hi - lo <= relative_tolerance * mid * 1e-2:
                break
        return 0.5 * (lo + hi)

    def total_flow(dp: float) -> tuple[float, list[float]]:
        flows = [flow_for_dp(fn, dp) for fn in pressure_drop_functions]
        return sum(flows), flows

    def evaluate(fn: Callable[[float], ChannelPressureDrop], m: float) -> ChannelPressureDrop:
        r = fn(m)
        if r is None or r.dP_total_Pa is None:
            raise FrictionInputError(
                f"channel pressure drop unavailable at mass flow {m} kg/s (for example the "
                "single-phase assumption is violated); parallel-channel distribution not solved"
            )
        return r

    # Bracket the common pressure drop around the equal-split operating point.
    equal = m_total / n
    dp_lo = min(evaluate(fn, equal).dP_total_Pa for fn in pressure_drop_functions)
    dp_hi = dp_lo
    for _ in range(60):
        s_lo, _f = total_flow(dp_lo)
        if s_lo <= m_total:
            break
        dp_lo = dp_lo - abs(dp_lo) * 0.5 - 1.0
    for _ in range(60):
        s_hi, _f = total_flow(dp_hi)
        if s_hi >= m_total:
            break
        dp_hi = dp_hi + abs(dp_hi) * 0.5 + 1.0
    if dp_hi <= dp_lo:
        dp_hi = dp_lo + abs(dp_lo) + 1.0
    converged = False
    flows: list[float] = [m_total / n] * n
    for _ in range(max_iterations):
        dp_mid = 0.5 * (dp_lo + dp_hi)
        s, flows = total_flow(dp_mid)
        iterations += 1
        if abs(s - m_total) <= relative_tolerance * m_total:
            converged = True
            break
        if s < m_total:
            dp_lo = dp_mid
        else:
            dp_hi = dp_mid
        if dp_hi - dp_lo <= relative_tolerance * max(abs(dp_mid), 1e-300):
            converged = True
            break
    dp_common = 0.5 * (dp_lo + dp_hi)
    results = [evaluate(fn, m) for fn, m in zip(pressure_drop_functions, flows, strict=True)]
    dps = [r.dP_total_Pa for r in results]
    resid = max(abs(d - dp_common) / max(abs(dp_common), 1e-300) for d in dps)
    flags: list[ValidityFlag] = []
    usable = True
    for r in results:
        for fl in r.flags:
            if fl not in flags:
                flags.append(fl)
        usable = usable and r.usable_for_final_margins
    return ParallelChannelFlowDistribution(
        channel_ids=tuple(channel_ids),
        mass_flow_kg_s=tuple(flows),
        total_mass_flow_kg_s=sum(flows),
        common_pressure_drop_Pa=dp_common,
        channel_pressure_drops_Pa=tuple(dps),
        max_equal_dp_relative_residual=resid,
        iterations=iterations,
        converged=converged,
        flags=tuple(flags),
        usable_for_final_margins=usable and converged,
        notes=("parallel channels solved for equal total pressure drop with conserved total mass flow",),
    )
