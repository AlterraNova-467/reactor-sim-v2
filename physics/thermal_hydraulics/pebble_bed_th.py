"""Pebble-bed heat transfer and pressure drop (M4-T07).

Approved records (data/thermal_hydraulics/approved_correlations.json):
- P1 Wakao: Nu = 2 + 1.1 Re^0.6 Pr^(1/3), 15 <= Re <= 8500.
- P3 KTA 3102.2: Nu = 1.27 Pr^(1/3) Re^0.36 / eps^1.18 + 0.033 Pr^0.5 Re^0.86 / eps^1.07,
  100 < Re_m < 1e5, 0.36 <= eps <= 0.42. Cross-check, and promoted above Wakao's Re = 8500
  ceiling when inside the KTA range.
- P2 Gnielinski packed bed, promoted when the KTA range does not cover the high-flow point:
  Nu = [1 + 1.5 (1 - eps)] (2 + sqrt(Nu_lam^2 + Nu_turb^2)),
  Nu_lam = 0.664 Re_i^0.5 Pr^(1/3),
  Nu_turb = 0.037 Re_i^0.8 Pr / [1 + 2.443 Re_i^(-0.1) (Pr^(2/3) - 1)],
  Re_i = Re / eps. Yuan et al., ANL/OSTI 2997217, Eq. (8) and Table IV.
  Approved range Re <= 7.7e5, 0.7 <= Pr <= 1e4, 0.26 <= eps <= 0.935.
- F7 KTA 3102.3: dP/L = [320/Re_m + 6/Re_m^0.1] ((1 - eps)/eps^3) (rho u_s^2 / (2 D_p)),
  1 <= Re_m <= 1e5, 0.36 <= eps <= 0.42. Yuan Eq. (12) OCR mu_s^2 is corrected to u_s^2.
- Ergun (1952) comparison, Yuan Eq. (14):
  dP/L = 150 (mu u_s / D_p^2) (1 - eps)^2 / eps^3 + 1.75 (rho u_s^2 / D_p) (1 - eps) / eps^3.

Reynolds number uses superficial velocity: Re = rho u_s D_p / mu, u_s = m_dot / (rho A_bed),
Re_m = Re / (1 - eps). Design packing fraction is the M2 target_packing_fraction (solid
fraction); void fraction eps = 1 - packing fraction. Out-of-range points are evaluated with
the cited expression and flagged; nothing is clamped.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import ValidityFlag
from physics.thermal_hydraulics.coolant_properties import T_from_h, evaluate_coolant_state
from physics.thermal_hydraulics.mesh import PEBBLE_BED, THMesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField

P1_ID = "P1-WAKAO-PEBBLE-BED"
P2_ID = "P2-GNIELINSKI-PACKED-BED"
P3_ID = "P3-KTA-3102-2-PEBBLE-BED"
F7_ID = "F7-KTA-3102-3-PEBBLE-BED-PRESSURE-DROP"
ERGUN_ID = "ERGUN-1952-PEBBLE-BED-PRESSURE-DROP-COMPARISON"

WAKAO_RE_RANGE = (15.0, 8500.0)
KTA_NU_RE_M_RANGE = (100.0, 1.0e5)  # exclusive bounds, approved record
KTA_EPS_RANGE = (0.36, 0.42)
KTA_DP_RE_M_RANGE = (1.0, 1.0e5)
P2_RE_MAX = 7.7e5
P2_PR_RANGE = (0.7, 1.0e4)
P2_EPS_RANGE = (0.26, 0.935)

PEBBLE_BED_COOLANTS = ("He", "CO2", "FLiBe", "FLiNaK")


class PebbleBedTHInputError(ValueError):
    """Raised when pebble-bed thermal-hydraulics inputs are missing or invalid."""


def _pos(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise PebbleBedTHInputError(f"{name} must be positive and finite, got {value}")
    return value


def _eps(void_fraction: float) -> float:
    eps = float(void_fraction)
    if not math.isfinite(eps) or not (0.0 < eps < 1.0):
        raise PebbleBedTHInputError(f"void_fraction eps must be in (0, 1), got {eps}")
    return eps


def packing_and_void_from_design(design: Mapping[str, Any]) -> tuple[float, float]:
    """M2 design packing fraction (solid) and void fraction eps = 1 - packing."""
    config = design.get("archetype_config") or {}
    if "target_packing_fraction" not in config:
        raise PebbleBedTHInputError(
            "pebble-bed design is missing archetype_config.target_packing_fraction"
        )
    packing = float(config["target_packing_fraction"])
    if not math.isfinite(packing) or not (0.0 < packing < 1.0):
        raise PebbleBedTHInputError(f"target_packing_fraction must be in (0, 1), got {packing}")
    return packing, 1.0 - packing


def superficial_velocity_m_s(mass_flow_kg_s: float, rho_kg_m3: float, bed_area_m2: float) -> float:
    """u_s = m_dot / (rho A_bed)."""
    return _pos("mass_flow_kg_s", mass_flow_kg_s) / (
        _pos("rho_kg_m3", rho_kg_m3) * _pos("bed_area_m2", bed_area_m2)
    )


def pebble_reynolds(
    rho_kg_m3: float, superficial_velocity: float, pebble_diameter_m: float, mu_Pa_s: float
) -> float:
    """Re = rho u_s D_p / mu (superficial velocity)."""
    return (
        _pos("rho_kg_m3", rho_kg_m3)
        * _pos("superficial_velocity", superficial_velocity)
        * _pos("pebble_diameter_m", pebble_diameter_m)
        / _pos("mu_Pa_s", mu_Pa_s)
    )


def modified_reynolds(reynolds: float, void_fraction: float) -> float:
    """Re_m = Re / (1 - eps)."""
    return _pos("reynolds", reynolds) / (1.0 - _eps(void_fraction))


@dataclass(frozen=True)
class PebbleNusseltResult:
    nusselt: float
    correlation: str
    reynolds: float
    reynolds_modified: float
    reynolds_interstitial: float
    prandtl: float
    void_fraction: float
    heat_transfer_coefficient_W_m2K: float | None
    wakao_nusselt: float
    kta_nusselt: float
    gnielinski_packed_bed_nusselt: float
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
            "correlation": self.correlation,
            "reynolds": self.reynolds,
            "reynolds_modified": self.reynolds_modified,
            "reynolds_interstitial": self.reynolds_interstitial,
            "prandtl": self.prandtl,
            "void_fraction": self.void_fraction,
            "heat_transfer_coefficient_W_m2K": self.heat_transfer_coefficient_W_m2K,
            "wakao_nusselt": self.wakao_nusselt,
            "kta_nusselt": self.kta_nusselt,
            "gnielinski_packed_bed_nusselt": self.gnielinski_packed_bed_nusselt,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
            "details": dict(self.details),
        }


def wakao_nusselt(reynolds: float, prandtl: float) -> float:
    """P1 Wakao Nu = 2 + 1.1 Re^0.6 Pr^(1/3)."""
    re = _pos("reynolds", reynolds)
    pr = _pos("prandtl", prandtl)
    return 2.0 + 1.1 * re**0.6 * pr ** (1.0 / 3.0)


def kta_pebble_bed_nusselt(reynolds: float, prandtl: float, void_fraction: float) -> float:
    """P3 KTA 3102.2 pebble-bed Nusselt number."""
    re = _pos("reynolds", reynolds)
    pr = _pos("prandtl", prandtl)
    eps = _eps(void_fraction)
    return 1.27 * pr ** (1.0 / 3.0) * re**0.36 / eps**1.18 + 0.033 * pr**0.5 * re**0.86 / eps**1.07


def gnielinski_packed_bed_nusselt(
    reynolds: float, prandtl: float, void_fraction: float
) -> tuple[float, dict[str, float]]:
    """P2 Gnielinski packed-bed Nusselt number, Yuan et al. Eq. (8)."""
    re = _pos("reynolds", reynolds)
    pr = _pos("prandtl", prandtl)
    eps = _eps(void_fraction)
    re_i = re / eps
    nu_lam = 0.664 * re_i**0.5 * pr ** (1.0 / 3.0)
    nu_turb = 0.037 * re_i**0.8 * pr / (1.0 + 2.443 * re_i ** (-0.1) * (pr ** (2.0 / 3.0) - 1.0))
    nu_sphere = 2.0 + math.sqrt(nu_lam * nu_lam + nu_turb * nu_turb)
    fa = 1.0 + 1.5 * (1.0 - eps)
    return fa * nu_sphere, {
        "Re_i": re_i,
        "Nu_lam": nu_lam,
        "Nu_turb": nu_turb,
        "Nu_sphere": nu_sphere,
        "arrangement_factor": fa,
    }


def _kta_nu_in_range(re_m: float, eps: float) -> bool:
    lo, hi = KTA_NU_RE_M_RANGE
    return lo < re_m < hi and KTA_EPS_RANGE[0] <= eps <= KTA_EPS_RANGE[1]


def _p2_in_range(reynolds: float, prandtl: float, eps: float) -> bool:
    return (
        reynolds <= P2_RE_MAX
        and P2_PR_RANGE[0] <= prandtl <= P2_PR_RANGE[1]
        and P2_EPS_RANGE[0] <= eps <= P2_EPS_RANGE[1]
    )


def pebble_bed_nusselt(
    reynolds: float,
    prandtl: float,
    void_fraction: float,
    *,
    coolant_k_W_mK: float | None = None,
    pebble_diameter_m: float | None = None,
) -> PebbleNusseltResult:
    """Primary pebble-bed Nusselt number with Wakao, KTA promotion and P2 promotion."""
    re = _pos("reynolds", reynolds)
    pr = _pos("prandtl", prandtl)
    eps = _eps(void_fraction)
    re_m = re / (1.0 - eps)
    nu_w = wakao_nusselt(re, pr)
    nu_k = kta_pebble_bed_nusselt(re, pr, eps)
    nu_g, gdet = gnielinski_packed_bed_nusselt(re, pr, eps)
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    if WAKAO_RE_RANGE[0] <= re <= WAKAO_RE_RANGE[1]:
        nu = nu_w
        corr = P1_ID
        notes.append("Wakao P1 is primary inside 15 <= Re <= 8500")
    elif re > WAKAO_RE_RANGE[1]:
        notes.append("Re exceeds Wakao ceiling 8500; high-flow promotion applied")
        if _kta_nu_in_range(re_m, eps):
            nu = nu_k
            corr = P3_ID
            notes.append("promoted KTA 3102.2 because 100 < Re_m < 1e5 and 0.36 <= eps <= 0.42")
        elif _p2_in_range(re, pr, eps):
            nu = nu_g
            corr = P2_ID
            notes.append("promoted Gnielinski packed-bed P2; KTA range does not cover this point")
        else:
            nu = nu_k
            corr = P3_ID
            notes.append("neither KTA nor P2 is inside its approved range; KTA value returned flagged")
            flags.append(ValidityFlag(P1_ID, "Re", re, WAKAO_RE_RANGE))
            if not (KTA_NU_RE_M_RANGE[0] < re_m < KTA_NU_RE_M_RANGE[1]):
                flags.append(ValidityFlag(P3_ID, "Re_m", re_m, "100 < Re_m < 1e5"))
            if not (KTA_EPS_RANGE[0] <= eps <= KTA_EPS_RANGE[1]):
                flags.append(ValidityFlag(P3_ID, "eps", eps, KTA_EPS_RANGE))
            if re > P2_RE_MAX:
                flags.append(ValidityFlag(P2_ID, "Re", re, f"<= {P2_RE_MAX}"))
            if not (P2_PR_RANGE[0] <= pr <= P2_PR_RANGE[1]):
                flags.append(ValidityFlag(P2_ID, "Pr", pr, P2_PR_RANGE))
            if not (P2_EPS_RANGE[0] <= eps <= P2_EPS_RANGE[1]):
                flags.append(ValidityFlag(P2_ID, "eps", eps, P2_EPS_RANGE))
    else:
        nu = nu_w
        corr = P1_ID
        flags.append(ValidityFlag(P1_ID, "Re", re, WAKAO_RE_RANGE))
        notes.append("Re below Wakao lower bound 15; Wakao expression evaluated and flagged")
    if corr == P3_ID:
        if not (KTA_NU_RE_M_RANGE[0] < re_m < KTA_NU_RE_M_RANGE[1]):
            flags.append(ValidityFlag(P3_ID, "Re_m", re_m, "100 < Re_m < 1e5"))
        if not (KTA_EPS_RANGE[0] <= eps <= KTA_EPS_RANGE[1]):
            flags.append(ValidityFlag(P3_ID, "eps", eps, KTA_EPS_RANGE))
    if corr == P2_ID:
        if re > P2_RE_MAX:
            flags.append(ValidityFlag(P2_ID, "Re", re, f"<= {P2_RE_MAX}"))
        if not (P2_PR_RANGE[0] <= pr <= P2_PR_RANGE[1]):
            flags.append(ValidityFlag(P2_ID, "Pr", pr, P2_PR_RANGE))
        if not (P2_EPS_RANGE[0] <= eps <= P2_EPS_RANGE[1]):
            flags.append(ValidityFlag(P2_ID, "eps", eps, P2_EPS_RANGE))
    htc = None
    if coolant_k_W_mK is not None and pebble_diameter_m is not None:
        htc = nu * _pos("coolant_k_W_mK", coolant_k_W_mK) / _pos("pebble_diameter_m", pebble_diameter_m)
    # unique flags
    uniq: list[ValidityFlag] = []
    for fl in flags:
        if fl not in uniq:
            uniq.append(fl)
    return PebbleNusseltResult(
        nusselt=nu,
        correlation=corr,
        reynolds=re,
        reynolds_modified=re_m,
        reynolds_interstitial=re / eps,
        prandtl=pr,
        void_fraction=eps,
        heat_transfer_coefficient_W_m2K=htc,
        wakao_nusselt=nu_w,
        kta_nusselt=nu_k,
        gnielinski_packed_bed_nusselt=nu_g,
        flags=tuple(uniq),
        notes=tuple(notes),
        details={"gnielinski_packed_bed": gdet, "packing_fraction_solid": 1.0 - eps},
    )


@dataclass(frozen=True)
class PebblePressureDropResult:
    pressure_gradient_Pa_m: float
    correlation: str
    reynolds: float
    reynolds_modified: float
    void_fraction: float
    superficial_velocity_m_s: float
    ergun_pressure_gradient_Pa_m: float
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
            "pressure_gradient_Pa_m": self.pressure_gradient_Pa_m,
            "correlation": self.correlation,
            "reynolds": self.reynolds,
            "reynolds_modified": self.reynolds_modified,
            "void_fraction": self.void_fraction,
            "superficial_velocity_m_s": self.superficial_velocity_m_s,
            "ergun_pressure_gradient_Pa_m": self.ergun_pressure_gradient_Pa_m,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


def kta_pebble_bed_pressure_gradient(
    reynolds_modified: float,
    void_fraction: float,
    rho_kg_m3: float,
    superficial_velocity: float,
    pebble_diameter_m: float,
) -> float:
    """F7 KTA 3102.3 dP/L with the approved u_s^2 velocity term."""
    re_m = _pos("reynolds_modified", reynolds_modified)
    eps = _eps(void_fraction)
    rho = _pos("rho_kg_m3", rho_kg_m3)
    us = _pos("superficial_velocity", superficial_velocity)
    dp = _pos("pebble_diameter_m", pebble_diameter_m)
    psi = 320.0 / re_m + 6.0 / re_m**0.1
    return psi * ((1.0 - eps) / eps**3) * (rho * us * us / (2.0 * dp))


def ergun_pressure_gradient(
    mu_Pa_s: float,
    rho_kg_m3: float,
    superficial_velocity: float,
    pebble_diameter_m: float,
    void_fraction: float,
) -> float:
    """Ergun (1952) dP/L comparison, Yuan et al. Eq. (14)."""
    mu = _pos("mu_Pa_s", mu_Pa_s)
    rho = _pos("rho_kg_m3", rho_kg_m3)
    us = _pos("superficial_velocity", superficial_velocity)
    dp = _pos("pebble_diameter_m", pebble_diameter_m)
    eps = _eps(void_fraction)
    return 150.0 * (mu * us / dp**2) * (1.0 - eps) ** 2 / eps**3 + 1.75 * (
        rho * us * us / dp
    ) * (1.0 - eps) / eps**3


def pebble_bed_pressure_drop(
    *,
    rho_kg_m3: float,
    mu_Pa_s: float,
    mass_flow_kg_s: float,
    bed_area_m2: float,
    pebble_diameter_m: float,
    void_fraction: float,
) -> PebblePressureDropResult:
    """Primary KTA 3102.3 pebble-bed pressure gradient with Ergun comparison."""
    rho = _pos("rho_kg_m3", rho_kg_m3)
    mu = _pos("mu_Pa_s", mu_Pa_s)
    us = superficial_velocity_m_s(mass_flow_kg_s, rho, bed_area_m2)
    re = pebble_reynolds(rho, us, pebble_diameter_m, mu)
    eps = _eps(void_fraction)
    re_m = re / (1.0 - eps)
    dpdL = kta_pebble_bed_pressure_gradient(re_m, eps, rho, us, pebble_diameter_m)
    ergun = ergun_pressure_gradient(mu, rho, us, pebble_diameter_m, eps)
    flags: list[ValidityFlag] = []
    if not (KTA_DP_RE_M_RANGE[0] <= re_m <= KTA_DP_RE_M_RANGE[1]):
        flags.append(ValidityFlag(F7_ID, "Re_m", re_m, KTA_DP_RE_M_RANGE))
    if not (KTA_EPS_RANGE[0] <= eps <= KTA_EPS_RANGE[1]):
        flags.append(ValidityFlag(F7_ID, "eps", eps, KTA_EPS_RANGE))
    notes = (
        "Ergun (1952) is reported as a comparison only; the approved record states no Ergun validity range",
        "Yuan et al. Eq. (12) OCR mu_s^2 corrected to superficial velocity u_s^2",
    )
    return PebblePressureDropResult(
        pressure_gradient_Pa_m=dpdL,
        correlation=F7_ID,
        reynolds=re,
        reynolds_modified=re_m,
        void_fraction=eps,
        superficial_velocity_m_s=us,
        ergun_pressure_gradient_Pa_m=ergun,
        flags=tuple(flags),
        notes=notes,
    )


@dataclass(frozen=True)
class PebbleBedCellResult:
    channel_id: str
    axial_zone: int
    Q_W: float
    T_bulk_K: float | None
    reynolds: float | None
    nusselt: float | None
    correlation: str | None
    heat_transfer_coefficient_W_m2K: float | None
    heat_flux_W_m2: float
    T_pebble_surface_K: float | None
    pressure_gradient_Pa_m: float | None
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["flags"] = [f.as_dict() for f in self.flags]
        d["notes"] = list(self.notes)
        return d


@dataclass(frozen=True)
class PebbleBedThermalHydraulicsResult:
    coolant_id: str
    packing_fraction_solid: float
    void_fraction: float
    pebble_diameter_m: float
    mass_flow_kg_s: float
    cells: tuple[PebbleBedCellResult, ...]
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    usable_for_final_margins: bool = True
    margin_usability_reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "coolant_id": self.coolant_id,
            "packing_fraction_solid": self.packing_fraction_solid,
            "void_fraction": self.void_fraction,
            "pebble_diameter_m": self.pebble_diameter_m,
            "mass_flow_kg_s": self.mass_flow_kg_s,
            "cells": [c.as_dict() for c in self.cells],
            "out_of_validity_range": len(self.flags) > 0,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "margin_usability_reasons": list(self.margin_usability_reasons),
        }


def solve_pebble_bed_thermal_hydraulics(
    mesh: THMesh,
    power: MappedPowerField,
    *,
    coolant_id: str,
    mass_flow_kg_s: float,
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    design: Mapping[str, Any] | None = None,
) -> PebbleBedThermalHydraulicsResult:
    """Axial pebble-bed solution using the M2 design packing fraction from the mesh."""
    if mesh.archetype != "pebble_bed" and not any(c.geometry_type == PEBBLE_BED for c in mesh.columns):
        raise PebbleBedTHInputError("mesh is not a pebble-bed TH mesh")
    m_dot = _pos("mass_flow_kg_s", mass_flow_kg_s)
    t_in = _pos("inlet_temperature_K", inlet_temperature_K)
    p_in = _pos("inlet_pressure_Pa", inlet_pressure_Pa)
    col0 = next(c for c in mesh.columns if c.geometry_type == PEBBLE_BED)
    packing = float(col0.extra["packing_fraction_solid"])
    eps = float(col0.extra["void_fraction_eps"])
    if design is not None:
        d_pack, d_eps = packing_and_void_from_design(design)
        if abs(d_pack - packing) > 1e-12 or abs(d_eps - eps) > 1e-12:
            raise PebbleBedTHInputError(
                "mesh packing/void fraction does not match design target_packing_fraction"
            )
    d_p = float(col0.extra["pebble_diameter_cm"]) / 100.0
    a_bed = float(col0.extra["bed_superficial_area_m2"])
    lookup = power.cell_lookup()
    inlet = evaluate_coolant_state(coolant_id, t_in, p_in)
    if inlet.h is None:
        raise PebbleBedTHInputError(f"inlet enthalpy undefined for {coolant_id}")
    flags: list[ValidityFlag] = list(inlet.flags)
    notes: list[str] = [
        "packing fraction taken from M2 target_packing_fraction stored on the M4-T03 mesh",
        "Re uses superficial velocity u_s = m_dot / (rho A_bed)",
    ]
    reasons: list[str] = []
    usable = inlet.usable_for_final_margins and power.usable_for_final_margins
    if not inlet.usable_for_final_margins:
        reasons.append("inlet coolant properties not usable for final margins")
    if not power.usable_for_final_margins:
        reasons.append(f"power mapping not usable for final margins: {power.margin_usability_reason}")

    cells_out: list[PebbleBedCellResult] = []
    # one bulk temperature march on the full-bed mass flow; radial zones share u_s
    zones = sorted({c.axial_zone for c in mesh.cells if c.geometry_type == PEBBLE_BED})
    h_cursor = inlet.h
    for iz in zones:
        zone_cells = [c for c in mesh.cells if c.geometry_type == PEBBLE_BED and c.axial_zone == iz]
        q_zone = 0.0
        heated = 0.0
        for c in zone_cells:
            mp = lookup.get((c.channel_id, c.axial_zone))
            if mp is None:
                raise KeyError(f"mapped power missing for ({c.channel_id!r}, axial_zone={c.axial_zone})")
            q_zone += mp.Q_W
            heated += c.heated_area_m2
        h_in = h_cursor
        h_out = h_in + q_zone / m_dot
        h_mid = 0.5 * (h_in + h_out)
        h_cursor = h_out
        t_mid = T_from_h(coolant_id, h_mid, p_in)
        cflags: list[ValidityFlag] = list(t_mid.flags)
        tb = t_mid.temp_K
        re = nu = htc = t_s = dpdL = None
        corr = None
        q_flux = q_zone / heated if heated > 0.0 else 0.0
        if tb is not None:
            st = evaluate_coolant_state(coolant_id, tb, p_in)
            cflags.extend(f for f in st.flags if f not in cflags)
            if st.rho and st.mu and st.k and st.Pr:
                us = superficial_velocity_m_s(m_dot, st.rho, a_bed)
                re = pebble_reynolds(st.rho, us, d_p, st.mu)
                nr = pebble_bed_nusselt(re, st.Pr, eps, coolant_k_W_mK=st.k, pebble_diameter_m=d_p)
                nu, htc, corr = nr.nusselt, nr.heat_transfer_coefficient_W_m2K, nr.correlation
                cflags.extend(f for f in nr.flags if f not in cflags)
                t_s = tb + q_flux / htc if htc else None
                dp = pebble_bed_pressure_drop(
                    rho_kg_m3=st.rho,
                    mu_Pa_s=st.mu,
                    mass_flow_kg_s=m_dot,
                    bed_area_m2=a_bed,
                    pebble_diameter_m=d_p,
                    void_fraction=eps,
                )
                dpdL = dp.pressure_gradient_Pa_m
                cflags.extend(f for f in dp.flags if f not in cflags)
        for fl in cflags:
            if fl not in flags:
                flags.append(fl)
        if cflags:
            usable = False
            reasons.append(f"axial zone {iz}: out_of_validity_range flags present")
        for c in zone_cells:
            cells_out.append(
                PebbleBedCellResult(
                    channel_id=c.channel_id,
                    axial_zone=iz,
                    Q_W=lookup[(c.channel_id, iz)].Q_W,
                    T_bulk_K=tb,
                    reynolds=re,
                    nusselt=nu,
                    correlation=corr,
                    heat_transfer_coefficient_W_m2K=htc,
                    heat_flux_W_m2=q_flux,
                    T_pebble_surface_K=t_s,
                    pressure_gradient_Pa_m=dpdL,
                    flags=tuple(cflags),
                    notes=(),
                )
            )
    if flags:
        usable = False
    return PebbleBedThermalHydraulicsResult(
        coolant_id=coolant_id,
        packing_fraction_solid=packing,
        void_fraction=eps,
        pebble_diameter_m=d_p,
        mass_flow_kg_s=m_dot,
        cells=tuple(cells_out),
        flags=tuple(flags),
        notes=tuple(notes),
        usable_for_final_margins=usable,
        margin_usability_reasons=tuple(dict.fromkeys(reasons)),
    )
