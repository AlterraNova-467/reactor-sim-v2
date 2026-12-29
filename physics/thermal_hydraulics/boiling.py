"""Boiling heat transfer and the axial boiling-regime map (M4-T08).

Approved correlations (data/thermal_hydraulics/approved_correlations.json):
- B1 Bergles-Rohsenow (1964) onset of nucleate boiling, H2O:
    q''_ONB [W/m^2] = 1082 * P[bar]^1.156 * (1.8 * dT_sat[K])^(2.16 / P[bar]^0.0234)
  0.1 <= P <= 13.8 MPa. The SI units of this form (q'' in W/m^2, P in bar,
  dT_sat in K) are stated in Liu, Lee and Garimella (2005), Int. J. Heat Mass
  Transfer 48:5134-5149, Eq. (3), citing Bergles and Rohsenow (1964).
- B2 Thom (1965) subcooled boiling, SI form approved by Nuclear engineer item 9:
    q'' [W/m^2] = 1.0e6 * (dT_sat[K] / 22.65)^2 * exp(2 * P[MPa] / 8.7)
  5.2 <= P <= 13.8 MPa. Wall temperature is the inversion of this relation.
- B3 Chen (1966) saturated flow boiling, h = h_fc + h_nb. Original range
  0.055 <= P <= 3.48 MPa. The approval-record extension 7-15.5 MPa was not
  found as a printed range in the retrieved CTF Theory Manual Version 4.4
  Sections 12.7.3 and 12.8.1. RELAP5/MOD3 notes a Chen database maximum of
  7.0 MPa for saturated water. Pressures above 7.0 MPa carry
  unverified_range_extension and are not usable for final margins. The Reynolds-number factor F and the
  suppression factor S were graphical in Chen (1966); the curve fits used here
  are those coded in CTF Eqs. (507), (508), (525) and (527), with the
  Forster-Zuber microscopic coefficient 0.00122 of CTF Eq. (506). The pressure
  difference P_sat(T_w) - P is evaluated with the M4-T04 saturation backend
  rather than the English-unit approximation in CTF Eq. (509).

D2O: records B1, B2 and B3 apply to H2O only. No approved D2O boiling
heat-transfer correlation is staged. D2O boiling evaluation is refused.

CHF is M4-T11. Post-CHF identification uses an explicit CHF value or a
post_chf flag; no CHF correlation is evaluated here.

Out-of-range rule: evaluate the cited expression, flag out_of_validity_range
with correlation, variable, value and cited range, and set
usable_for_final_margins False. No silent clamping.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import ValidityFlag
from physics.thermal_hydraulics.coolant_properties import (
    saturation_pressure_Pa,
    saturation_properties,
)
from physics.thermal_hydraulics.forced_convection import (
    ForcedConvectionInputError,
    single_phase_nusselt,
)

B1_ID = "B1-BERGLES-ROHSENOW-1964-ONB"
B2_ID = "B2-THOM-1965-SUBCOOLED"
B3_ID = "B3-CHEN-1966-SATURATED"

B1_P_MPA = (0.1, 13.8)
B2_P_MPA = (5.2, 13.8)
B3_P_ORIGINAL_MPA = (0.055, 3.48)
B3_P_EXTENDED_MPA = (7.0, 15.5)

REGIME_SINGLE_PHASE = "single_phase_liquid"
REGIME_SUBCOOLED = "subcooled_boiling"
REGIME_SATURATED = "saturated_boiling"
REGIME_POST_CHF = "post_CHF"

WATER_BOILING_COOLANT = "H2O"


class BoilingInputError(ValueError):
    """Raised when boiling inputs are missing or physically invalid."""


class BoilingCorrelationUnavailableError(RuntimeError):
    """Raised when a boiling evaluation is refused because no approved correlation applies."""


def _pos(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise BoilingInputError(f"{name} must be positive and finite, got {value}")
    return value


def _finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise BoilingInputError(f"{name} must be finite, got {value}")
    return value


def _flag_range(cid: str, var: str, value: float, lo: float, hi: float) -> ValidityFlag | None:
    if value < lo or value > hi:
        return ValidityFlag(cid, var, value, (lo, hi))
    return None


def _require_h2o(coolant_id: str, correlation_id: str) -> None:
    if coolant_id != WATER_BOILING_COOLANT:
        raise BoilingCorrelationUnavailableError(
            f"{correlation_id} is approved for H2O only; {coolant_id} boiling heat transfer "
            "has no approved correlation and is refused"
        )


@dataclass(frozen=True)
class CorrelationResult:
    """One correlation evaluation with validity flags."""

    correlation_id: str
    value: float | None
    unit: str
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def out_of_validity_range(self) -> bool:
        return len(self.flags) > 0

    @property
    def usable_for_final_margins(self) -> bool:
        return self.value is not None and not self.flags

    def as_dict(self) -> dict[str, Any]:
        return {
            "correlation_id": self.correlation_id,
            "value": self.value,
            "unit": self.unit,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
            "details": dict(self.details),
        }


def bergles_rohsenow_onb_heat_flux(
    pressure_Pa: float,
    delta_T_sat_K: float,
    *,
    coolant_id: str = "H2O",
) -> CorrelationResult:
    """B1 Bergles-Rohsenow ONB heat flux [W/m^2] at a wall superheat."""
    _require_h2o(coolant_id, B1_ID)
    p_bar = _pos("pressure_Pa", pressure_Pa) / 1.0e5
    dt = _finite("delta_T_sat_K", delta_T_sat_K)
    flags: list[ValidityFlag] = []
    fl = _flag_range(B1_ID, "pressure_MPa", pressure_Pa / 1.0e6, *B1_P_MPA)
    if fl is not None:
        flags.append(fl)
    if dt <= 0.0:
        return CorrelationResult(
            B1_ID,
            0.0,
            "W/m^2",
            tuple(flags),
            ("wall superheat is not positive; ONB heat flux is not positive",),
            {"pressure_bar": p_bar, "delta_T_sat_K": dt},
        )
    exponent = 2.16 / (p_bar**0.0234)
    q = 1082.0 * (p_bar**1.156) * ((1.8 * dt) ** exponent)
    return CorrelationResult(
        B1_ID,
        q,
        "W/m^2",
        tuple(flags),
        (),
        {"pressure_bar": p_bar, "delta_T_sat_K": dt, "exponent": exponent},
    )


def bergles_rohsenow_onb_superheat_K(
    pressure_Pa: float,
    heat_flux_W_m2: float,
    *,
    coolant_id: str = "H2O",
) -> CorrelationResult:
    """Invert B1 for the wall superheat at a stated heat flux."""
    _require_h2o(coolant_id, B1_ID)
    q = _pos("heat_flux_W_m2", heat_flux_W_m2)
    p_bar = _pos("pressure_Pa", pressure_Pa) / 1.0e5
    flags: list[ValidityFlag] = []
    fl = _flag_range(B1_ID, "pressure_MPa", pressure_Pa / 1.0e6, *B1_P_MPA)
    if fl is not None:
        flags.append(fl)
    exponent = 2.16 / (p_bar**0.0234)
    # q = 1082 * P^1.156 * (1.8 * dT)^exponent
    inner = q / (1082.0 * (p_bar**1.156))
    dt = (inner ** (1.0 / exponent)) / 1.8
    return CorrelationResult(
        B1_ID,
        dt,
        "K",
        tuple(flags),
        (),
        {"pressure_bar": p_bar, "heat_flux_W_m2": q, "exponent": exponent},
    )


def thom_subcooled_heat_flux(
    pressure_Pa: float,
    delta_T_sat_K: float,
    *,
    coolant_id: str = "H2O",
) -> CorrelationResult:
    """B2 Thom (1965) boiling heat flux [W/m^2] in the approved SI form."""
    _require_h2o(coolant_id, B2_ID)
    p_mpa = _pos("pressure_Pa", pressure_Pa) / 1.0e6
    dt = _finite("delta_T_sat_K", delta_T_sat_K)
    flags: list[ValidityFlag] = []
    fl = _flag_range(B2_ID, "pressure_MPa", p_mpa, *B2_P_MPA)
    if fl is not None:
        flags.append(fl)
    if dt <= 0.0:
        return CorrelationResult(
            B2_ID,
            0.0,
            "W/m^2",
            tuple(flags),
            ("wall superheat is not positive; Thom heat flux is not positive",),
            {"pressure_MPa": p_mpa, "delta_T_sat_K": dt},
        )
    q = 1.0e6 * (dt / 22.65) ** 2 * math.exp(2.0 * p_mpa / 8.7)
    return CorrelationResult(
        B2_ID,
        q,
        "W/m^2",
        tuple(flags),
        ("Thom treats nucleate boiling as dominant and does not add a separate forced-convection term",),
        {"pressure_MPa": p_mpa, "delta_T_sat_K": dt},
    )


def thom_wall_superheat_K(
    pressure_Pa: float,
    heat_flux_W_m2: float,
    *,
    coolant_id: str = "H2O",
) -> CorrelationResult:
    """Invert the approved Thom SI form for wall superheat [K]."""
    _require_h2o(coolant_id, B2_ID)
    q = _pos("heat_flux_W_m2", heat_flux_W_m2)
    p_mpa = _pos("pressure_Pa", pressure_Pa) / 1.0e6
    flags: list[ValidityFlag] = []
    fl = _flag_range(B2_ID, "pressure_MPa", p_mpa, *B2_P_MPA)
    if fl is not None:
        flags.append(fl)
    dt = 22.65 * math.sqrt(q / 1.0e6) * math.exp(-p_mpa / 8.7)
    return CorrelationResult(
        B2_ID,
        dt,
        "K",
        tuple(flags),
        ("Thom treats nucleate boiling as dominant and does not add a separate forced-convection term",),
        {"pressure_MPa": p_mpa, "heat_flux_W_m2": q},
    )


def _chen_pressure_flags(pressure_MPa: float) -> tuple[list[ValidityFlag], list[str]]:
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    in_original = B3_P_ORIGINAL_MPA[0] <= pressure_MPa <= B3_P_ORIGINAL_MPA[1]
    if in_original:
        return flags, notes
    if pressure_MPa > 7.0:
        flags.append(
            ValidityFlag(
                B3_ID,
                "pressure_MPa",
                pressure_MPa,
                "original 0.055-3.48 MPa; approval-record 7-15.5 MPa extension unverified",
                flag="unverified_range_extension",
            )
        )
        notes.append(
            "Chen pressure is above 7.0 MPa; the 7-15.5 MPa extension printed page was not "
            "verified in retrieved CTF 4.4 text, so the evaluation is unverified_range_extension "
            "and not usable for final margins"
        )
        return flags, notes
    flags.append(
        ValidityFlag(
            B3_ID,
            "pressure_MPa",
            pressure_MPa,
            "0.055-3.48 MPa original Chen range",
        )
    )
    notes.append(
        "Chen pressure is outside the original 0.055-3.48 MPa range; RELAP5/MOD3 notes a "
        "saturated-water database maximum of 7.0 MPa, and the approval-record 7-15.5 MPa "
        "printed page was not verified"
    )
    return flags, notes


def chen_reynolds_factor_F(inverse_Xtt: float) -> float:
    """Chen F from CTF Eq. (525). 1/Xtt is not capped."""
    inv = float(inverse_Xtt)
    if inv < 0.1:
        return 1.0
    return 2.34 * (inv + 0.213) ** 0.736


def chen_suppression_factor_S(reynolds_two_phase: float) -> float:
    """Chen S from CTF Eq. (507). Boundaries close the equalities left open in the manual."""
    re = float(reynolds_two_phase)
    if re <= 32.5:
        return 1.0 / (1.0 + 0.12 * (re**1.14))
    if re <= 50.9:
        return 1.0 / (1.0 + 0.42 * (re**0.78))
    return 0.1


def chen_inverse_martinelli(
    quality: float,
    rho_f: float,
    rho_g: float,
    mu_f: float,
    mu_g: float,
) -> float:
    """1/X_tt from CTF Eq. (527). Quality must be inside (0, 1)."""
    x = float(quality)
    if not (0.0 < x < 1.0):
        raise BoilingInputError(f"Chen saturated quality must be inside (0, 1), got {x}")
    return (x / (1.0 - x)) ** 0.9 * (rho_f / rho_g) ** 0.5 * (mu_g / mu_f) ** 0.1


def chen_saturated_boiling(
    *,
    pressure_Pa: float,
    heat_flux_W_m2: float,
    mass_flux_kg_m2_s: float,
    hydraulic_diameter_m: float,
    quality: float,
    coolant_id: str = "H2O",
) -> CorrelationResult:
    """B3 Chen saturated boiling wall temperature [K].

    Solves q'' = h_fc (T_w - T_sat) + h_nb(T_w) for T_w. Saturated liquid
    properties come from saturation_properties. The liquid Reynolds number uses
    the liquid mass flux G (1 - x), CTF Eq. (524).
    """
    _require_h2o(coolant_id, B3_ID)
    p = _pos("pressure_Pa", pressure_Pa)
    q = _pos("heat_flux_W_m2", heat_flux_W_m2)
    g = _pos("mass_flux_kg_m2_s", mass_flux_kg_m2_s)
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    x = _finite("quality", quality)
    p_mpa = p / 1.0e6
    flags, notes = _chen_pressure_flags(p_mpa)
    notes.append(
        "Chen F uses CTF Eq. (525) coefficient 2.34; RELAP5/MOD3 Eq. (4.2-12) prints 2.35. "
        "CTF is the source named on the approved Chen record for the pressure extension."
    )
    notes.append(
        "CTF caps 1/X_tt at 100 and floors S at 0.1 above Re_2phi = 50.9; the Chen factors "
        "here are the CTF curve fits without the 1/X_tt cap."
    )
    if not (0.0 < x < 1.0):
        flags.append(ValidityFlag(B3_ID, "quality", x, "(0, 1)"))
        return CorrelationResult(
            B3_ID,
            None,
            "K",
            tuple(flags),
            tuple(notes + ["Chen saturated evaluation requires quality inside (0, 1)"]),
            {"quality": x, "pressure_MPa": p_mpa},
        )

    sat = saturation_properties(coolant_id, p)
    needed = ("T_sat", "rho_f", "rho_g", "mu_f", "mu_g", "k_f", "cp_f", "h_fg", "sigma")
    vals = {name: sat.value(name) for name in needed}
    if any(vals[name] is None for name in needed):
        flags.extend(sat.flags)
        return CorrelationResult(
            B3_ID,
            None,
            "K",
            tuple(flags),
            tuple(notes + ["saturation properties unavailable"]),
            {"pressure_MPa": p_mpa},
        )
    flags.extend(f for f in sat.flags if f not in flags)

    t_sat = float(vals["T_sat"])
    rho_f = float(vals["rho_f"])
    rho_g = float(vals["rho_g"])
    mu_f = float(vals["mu_f"])
    mu_g = float(vals["mu_g"])
    k_f = float(vals["k_f"])
    cp_f = float(vals["cp_f"])
    h_fg = float(vals["h_fg"])
    sigma = float(vals["sigma"])
    pr_f = cp_f * mu_f / k_f
    g_l = g * (1.0 - x)
    re_l = g_l * d_h / mu_f
    inv_xtt = chen_inverse_martinelli(x, rho_f, rho_g, mu_f, mu_g)
    f_chen = chen_reynolds_factor_F(inv_xtt)
    # CTF Eq. (505)/(524): Dittus-Boelter with saturated liquid properties, times F.
    h_fc = 0.023 * (k_f / d_h) * (re_l**0.8) * (pr_f**0.4) * f_chen
    re_2phi = 1.0e-4 * re_l * (f_chen**1.25)
    s_chen = chen_suppression_factor_S(re_2phi)

    def h_nb(t_w: float) -> float | None:
        if t_w <= t_sat:
            return 0.0
        p_w = saturation_pressure_Pa(coolant_id, t_w)
        if p_w.value is None:
            return None
        dp = p_w.value - p
        if dp <= 0.0:
            return 0.0
        dt = t_w - t_sat
        coeff = (
            0.00122
            * (k_f**0.79)
            * (cp_f**0.45)
            * (rho_f**0.49)
            / ((sigma**0.5) * (mu_f**0.29) * (h_fg**0.24) * (rho_g**0.24))
        )
        return coeff * (dt**0.24) * (dp**0.75) * s_chen

    def heat_flux_at(t_w: float) -> float | None:
        hb = h_nb(t_w)
        if hb is None:
            return None
        return h_fc * (t_w - t_sat) + hb * (t_w - t_sat)

    lo = t_sat + 1.0e-6
    hi = t_sat + 5.0
    q_hi = heat_flux_at(hi)
    expands = 0
    while q_hi is not None and q_hi < q and expands < 40:
        hi = t_sat + (hi - t_sat) * 2.0
        q_hi = heat_flux_at(hi)
        expands += 1
    if q_hi is None or q_hi < q:
        return CorrelationResult(
            B3_ID,
            None,
            "K",
            tuple(flags),
            tuple(notes + ["Chen wall temperature did not bracket the imposed heat flux"]),
            {"pressure_MPa": p_mpa, "quality": x},
        )
    t_w = hi
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        q_mid = heat_flux_at(mid)
        if q_mid is None:
            return CorrelationResult(
                B3_ID,
                None,
                "K",
                tuple(flags),
                tuple(notes + ["P_sat(T_w) unavailable during the Chen wall-temperature solve"]),
                {"pressure_MPa": p_mpa},
            )
        if q_mid < q:
            lo = mid
        else:
            hi = mid
        t_w = mid
        if hi - lo < 1.0e-8:
            break
    details = {
        "pressure_MPa": p_mpa,
        "quality": x,
        "T_sat_K": t_sat,
        "T_wall_K": t_w,
        "delta_T_sat_K": t_w - t_sat,
        "h_fc_W_m2K": h_fc,
        "F": f_chen,
        "S": s_chen,
        "inverse_Xtt": inv_xtt,
        "Re_liquid": re_l,
        "Re_two_phase": re_2phi,
        "Pr_liquid": pr_f,
        "heat_flux_W_m2": q,
    }
    return CorrelationResult(B3_ID, t_w, "K", tuple(flags), tuple(notes), details)


def onb_reached(
    *,
    heat_flux_W_m2: float,
    t_wall_single_phase_K: float,
    t_sat_K: float,
    pressure_Pa: float,
    coolant_id: str = "H2O",
) -> tuple[bool, CorrelationResult]:
    """True when the single-phase wall superheat meets or exceeds the B1 ONB superheat."""
    dt_wall = t_wall_single_phase_K - t_sat_K
    onb = bergles_rohsenow_onb_superheat_K(pressure_Pa, heat_flux_W_m2, coolant_id=coolant_id)
    if dt_wall <= 0.0 or onb.value is None:
        return False, onb
    return dt_wall >= onb.value, onb


@dataclass(frozen=True)
class BoilingZoneResult:
    axial_zone: int
    regime: str
    equilibrium_quality: float | None
    heat_flux_W_m2: float
    pressure_Pa: float
    T_bulk_K: float | None
    T_sat_K: float | None
    T_wall_K: float | None
    heat_transfer_coefficient_W_m2K: float | None
    correlations: tuple[str, ...]
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def usable_for_final_margins(self) -> bool:
        return self.T_wall_K is not None and not self.flags and self.regime != REGIME_POST_CHF

    def as_dict(self) -> dict[str, Any]:
        return {
            "axial_zone": self.axial_zone,
            "regime": self.regime,
            "equilibrium_quality": self.equilibrium_quality,
            "heat_flux_W_m2": self.heat_flux_W_m2,
            "pressure_Pa": self.pressure_Pa,
            "T_bulk_K": self.T_bulk_K,
            "T_sat_K": self.T_sat_K,
            "T_wall_K": self.T_wall_K,
            "heat_transfer_coefficient_W_m2K": self.heat_transfer_coefficient_W_m2K,
            "correlations": list(self.correlations),
            "out_of_validity_range": len(self.flags) > 0,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
            "details": dict(self.details),
        }


def identify_boiling_regime(
    *,
    equilibrium_quality: float,
    onb: bool,
    heat_flux_W_m2: float,
    chf_W_m2: float | None = None,
    post_chf: bool = False,
) -> str:
    """Regime map: single-phase liquid, subcooled boiling, saturated boiling, post-CHF.

    Post-CHF is identified only from an explicit CHF value or post_chf flag.
    """
    if post_chf or (chf_W_m2 is not None and heat_flux_W_m2 >= chf_W_m2):
        return REGIME_POST_CHF
    if equilibrium_quality >= 0.0:
        return REGIME_SATURATED
    if onb:
        return REGIME_SUBCOOLED
    return REGIME_SINGLE_PHASE


def evaluate_boiling_zone(
    *,
    axial_zone: int,
    coolant_id: str,
    pressure_Pa: float,
    heat_flux_W_m2: float,
    mass_flux_kg_m2_s: float,
    hydraulic_diameter_m: float,
    equilibrium_quality: float,
    bulk_enthalpy_J_kg: float,
    reynolds: float | None = None,
    prandtl: float | None = None,
    coolant_k_W_mK: float | None = None,
    bulk_temperature_K: float | None = None,
    geometry: str = "tube",
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    chf_W_m2: float | None = None,
    post_chf: bool = False,
) -> BoilingZoneResult:
    """Wall temperature and regime of one axial zone."""
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    correlations: list[str] = []
    details: dict[str, Any] = {}
    if coolant_id != WATER_BOILING_COOLANT:
        notes.append(
            f"{coolant_id} boiling heat transfer is refused: B1, B2 and B3 apply to H2O only"
        )
        return BoilingZoneResult(
            axial_zone,
            "unavailable",
            equilibrium_quality,
            heat_flux_W_m2,
            pressure_Pa,
            bulk_temperature_K,
            None,
            None,
            None,
            (),
            (),
            tuple(notes),
            {"unavailable": True},
        )

    sat = saturation_properties(coolant_id, pressure_Pa)
    t_sat = sat.value("T_sat")
    h_f = sat.value("h_f")
    h_fg = sat.value("h_fg")
    flags.extend(sat.flags)
    x_eq = equilibrium_quality
    if h_f is not None and h_fg is not None and h_fg != 0.0:
        x_eq = (bulk_enthalpy_J_kg - h_f) / h_fg

    t_wall = None
    htc = None
    onb = False
    # Single-phase wall temperature, used for the ONB test and for the single-phase regime.
    if (
        reynolds is not None
        and prandtl is not None
        and coolant_k_W_mK is not None
        and bulk_temperature_K is not None
    ):
        try:
            nu = single_phase_nusselt(
                reynolds,
                prandtl,
                geometry=geometry,
                pitch_over_diameter=pitch_over_diameter,
                lattice_type=lattice_type,
            )
        except ForcedConvectionInputError as exc:
            notes.append(str(exc))
            nu = None
        if nu is not None:
            flags.extend(f for f in nu.flags if f not in flags)
            h_sp = nu.nusselt * coolant_k_W_mK / hydraulic_diameter_m
            t_wall_sp = bulk_temperature_K + heat_flux_W_m2 / h_sp
            details["T_wall_single_phase_K"] = t_wall_sp
            details["h_single_phase_W_m2K"] = h_sp
            if t_sat is not None and heat_flux_W_m2 > 0.0:
                onb, onb_res = onb_reached(
                    heat_flux_W_m2=heat_flux_W_m2,
                    t_wall_single_phase_K=t_wall_sp,
                    t_sat_K=t_sat,
                    pressure_Pa=pressure_Pa,
                    coolant_id=coolant_id,
                )
                flags.extend(f for f in onb_res.flags if f not in flags)
                correlations.append(B1_ID)
                details["delta_T_sat_ONB_K"] = onb_res.value
                details["onb"] = onb
            if not onb and x_eq < 0.0:
                t_wall = t_wall_sp
                htc = h_sp
    elif x_eq < 0.0:
        notes.append(
            "single-phase Reynolds number, Prandtl number, conductivity and bulk temperature "
            "are required to test ONB"
        )

    regime = identify_boiling_regime(
        equilibrium_quality=x_eq,
        onb=onb or x_eq >= 0.0,
        heat_flux_W_m2=heat_flux_W_m2,
        chf_W_m2=chf_W_m2,
        post_chf=post_chf,
    )
    if chf_W_m2 is None and not post_chf:
        notes.append(
            "CHF correlation is M4-T11; post-CHF was not identified because no CHF value or "
            "post_chf flag was supplied"
        )
    details["chf_W_m2"] = chf_W_m2
    details["post_chf_flag"] = post_chf

    if regime == REGIME_POST_CHF:
        notes.append(
            "post-CHF wall temperature is not evaluated: no post-CHF heat-transfer correlation "
            "is in the M4-T08 scope"
        )
        t_wall = None
        htc = None
    elif regime == REGIME_SUBCOOLED:
        thom = thom_wall_superheat_K(pressure_Pa, heat_flux_W_m2, coolant_id=coolant_id)
        flags.extend(f for f in thom.flags if f not in flags)
        notes.extend(thom.notes)
        correlations.append(B2_ID)
        if thom.value is not None and t_sat is not None:
            t_wall = t_sat + thom.value
            htc = heat_flux_W_m2 / thom.value if thom.value > 0.0 else None
            details["delta_T_sat_K"] = thom.value
    elif regime == REGIME_SATURATED:
        if not (0.0 < x_eq < 1.0):
            flags.append(ValidityFlag(B3_ID, "equilibrium_quality", x_eq, "(0, 1) for Chen"))
            t_wall = None
            htc = None
            notes.append("saturated Chen wall temperature requires equilibrium quality inside (0, 1)")
            correlations.append(B3_ID)
        else:
            chen = chen_saturated_boiling(
                pressure_Pa=pressure_Pa,
                heat_flux_W_m2=heat_flux_W_m2,
                mass_flux_kg_m2_s=mass_flux_kg_m2_s,
                hydraulic_diameter_m=hydraulic_diameter_m,
                quality=x_eq,
                coolant_id=coolant_id,
            )
            flags.extend(f for f in chen.flags if f not in flags)
            notes.extend(n for n in chen.notes if n not in notes)
            correlations.append(B3_ID)
            t_wall = chen.value
            if t_wall is not None and t_sat is not None and t_wall > t_sat:
                htc = heat_flux_W_m2 / (t_wall - t_sat)
            details.update(dict(chen.details))

    if regime == REGIME_SINGLE_PHASE and t_wall is None:
        notes.append("single-phase wall temperature was not evaluated")

    return BoilingZoneResult(
        axial_zone=axial_zone,
        regime=regime,
        equilibrium_quality=x_eq,
        heat_flux_W_m2=heat_flux_W_m2,
        pressure_Pa=pressure_Pa,
        T_bulk_K=bulk_temperature_K,
        T_sat_K=t_sat,
        T_wall_K=t_wall,
        heat_transfer_coefficient_W_m2K=htc,
        correlations=tuple(dict.fromkeys(correlations)),
        flags=tuple(flags),
        notes=tuple(dict.fromkeys(notes)),
        details=details,
    )


def boiling_regime_map(zones: Sequence[BoilingZoneResult]) -> tuple[str, ...]:
    """Regime name of each axial zone, in the order supplied."""
    return tuple(z.regime for z in zones)
