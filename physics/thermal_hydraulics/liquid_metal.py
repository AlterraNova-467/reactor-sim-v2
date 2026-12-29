"""Liquid-metal regime: heat transfer, flow, freezing and boiling limits for Na, Pb, LBE
and NaK-78 (M4-T06).

Liquid-metal Nusselt correlations (approved pre-M4 correlations proposal Section 5.2,
L1-L3, as given in the IAEA (2024) Sodium Coolant Handbook: Thermal Hydraulic
Correlations, IAEAL 24-01660):
- L1 Mikityuk (2009), triangular and square rod bundles:
    Nu = 0.047 [1 - exp(-3.8 (P/D - 1))] (Pe^0.77 + 250)
  30 <= Pe <= 5000, 1.1 <= P/D <= 1.95. Mikityuk, K. (2009), Nucl. Eng. Des.
  239(4):680-687; IAEA (2024) Sections 3.2.8.18 Eq. (203) and 3.2.9.5 Eq. (210).
- L2 Skupinski, Tortel and Vautrey (1965), circular tube, uniform heat flux, primary:
    Nu = 4.82 + 0.0185 Pe^0.827
  58 <= Pe <= 1.31e4, 0 <= Pr <= 0.1, 1e4 <= Re <= 5e6. Int. J. Heat Mass Transfer
  8:937; IAEA (2024) Section 3.2.1.22 Eq. (83).
- L3 Seban and Shimazaki (1951), circular tube, uniform wall temperature, cross-check:
    Nu = 5 + 0.025 Pe^0.8
  100 <= Pe <= 2e4, 0 <= Pr <= 0.1, 1e4 <= Re <= 5e6. Trans. ASME 73:803; IAEA (2024)
  Section 3.2.1.3 Eq. (51).

Wire-wrapped bundle friction (approved records F6-CHENG-TODREAS-1986-WIRE-WRAP primary
and F6-REHME-1973-WIRE-WRAP cross-check):
- Upgraded Cheng-Todreas detailed correlation (Cheng and Todreas 1986, upgraded 2018),
  bundle-average Darcy friction factor from interior, edge and corner subchannel
  constants (ANL/NSE-21/33 DASSH theory manual Sections 4.1.4 and 4.1.6; INL/CON-19-55220
  Appendices E and F).
- Rehme (1973) wire-wrapped bundle correlation (IAEA (2024) Section 4.1.4.4 Eqs. (459)
  and (460)).
Bare-rod bundles and pipes reuse physics/thermal_hydraulics/friction.py (F3 Churchill,
F4 Subbotin, F5 Cheng-Todreas bare rod).

Freezing and boiling limits: bulk and clad outer surface temperatures are compared with
each liquid metal's cited melting point (catalog records) and cited normal boiling point
(Na catalog record; Pb OECD-NEA 2015 Eq. (2.7) 2021 +/- 3 K; LBE OECD-NEA 2015
Eq. (2.9) 1927 +/- 16 K; NaK-78 Foust 1972 Chapter 1, 785 degC estimate). Approved
rule LM-MS-BOILING-FLAG: liquid metals stay single-phase below the cited boiling
temperature; crossing it raises an explicit boiling flag and the margin is not usable
for final margins.

Every correlation is evaluated at the supplied state; states outside a cited validity
range carry explicit out_of_validity_range flags (correlation, variable, value,
valid_range) and set usable_for_final_margins False. No clamping, no silent
extrapolation.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from physics.materials.thermophysical_registry import (
    SourceCoefficientsUnavailableError,
    ValidityFlag,
)
from physics.thermal_hydraulics.coolant_properties import (
    T_from_h,
    evaluate_coolant_state,
    resolve_coolant_id,
)
from physics.thermal_hydraulics.forced_convection import (
    channel_geometry_from_mesh,
    clad_inner_surface_temperature,
)
from physics.thermal_hydraulics.friction import (
    SQUARE,
    TRIANGULAR,
    ChannelPressureDrop,
    PressureDropSegment,
    acceleration_pressure_drop_Pa,
    channel_pressure_drop,
    elevation_pressure_drop_Pa,
    form_loss_pressure_drop_Pa,
    friction_pressure_drop_Pa,
    require_elevation_scale,
)
from physics.thermal_hydraulics.inputs import MissingTHInputError
from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField

L1_ID = "L1-MIKITYUK-2009-BUNDLE"
L2_ID = "L2-SKUPINSKI-1965-TUBE"
L3_ID = "L3-SEBAN-SHIMAZAKI-1951-TUBE"
UCTD_ID = "F6-CHENG-TODREAS-1986-WIRE-WRAP"
REHME_ID = "F6-REHME-1973-WIRE-WRAP"
BOILING_RULE_ID = "LM-MS-BOILING-FLAG"
FREEZING_RULE_ID = "LM-FREEZING-FLAG"

LIQUID_METAL_COOLANTS = ("Na", "Pb", "LBE", "NaK-78")

L1_PE_RANGE = (30.0, 5000.0)
L1_P_OVER_D_RANGE = (1.1, 1.95)
L2_PE_RANGE = (58.0, 1.31e4)
L2_PR_RANGE = (0.0, 0.1)
L2_RE_RANGE = (1.0e4, 5.0e6)
L3_PE_RANGE = (100.0, 2.0e4)
L3_PR_RANGE = (0.0, 0.1)
L3_RE_RANGE = (1.0e4, 5.0e6)

UCTD_RE_RANGE = (50.0, 1.0e6)
UCTD_P_OVER_D_RANGE = (1.0, 1.42)
UCTD_H_OVER_D_RANGE = (8.0, 52.0)
UCTD_N_RODS_RANGE = (7, 217)  # DASSH ANL/NSE-21/33 Table 1; UCTD detailed

REHME_RE_RANGE = (1.0e3, 3.0e5)
REHME_P_OVER_D_RANGE = (1.1, 1.42)
REHME_H_OVER_DM_RANGE = (8.0, 50.0)
REHME_N_RODS_RANGE = (7, 217)

ROD_BUNDLE = "rod_bundle"
TUBE = "tube"
BARE_ROD_BUNDLE = "bare_rod_bundle"
WIRE_WRAPPED_BUNDLE = "wire_wrapped_bundle"
PIPE = "pipe"

_MATERIALS_DIR = Path(__file__).resolve().parents[2] / "data" / "materials"
_CATALOG_FILES = {
    "Na": "coolants/sodium.json",
    "Pb": "coolants/lead.json",
    "LBE": "coolants/lbe.json",
    "NaK-78": "coolants/nak_78.json",
}

# Cited normal boiling points not recorded in the M2 catalog records (only Na records one).
CITED_BOILING_POINTS: dict[str, dict[str, Any]] = {
    "Pb": {
        "value": 2021.0,
        "uncertainty_K": 3.0,
        "source_citation": (
            "OECD-NEA (2015), Handbook on Lead-bismuth Eutectic Alloy and Lead Properties, "
            "Materials Compatibility, Thermal-hydraulics and Technologies, NEA No. 7268"
        ),
        "source_page_or_table": (
            "Chapter 2, Section 2.6.1, Eq. (2.7), T_B,0(Pb) = 2021 +/- 3 K at normal pressure"
        ),
    },
    "LBE": {
        "value": 1927.0,
        "uncertainty_K": 16.0,
        "source_citation": (
            "OECD-NEA (2015), Handbook on Lead-bismuth Eutectic Alloy and Lead Properties, "
            "Materials Compatibility, Thermal-hydraulics and Technologies, NEA No. 7268"
        ),
        "source_page_or_table": (
            "Chapter 2, Section 2.6.3, Eq. (2.9), T_B,0(LBE) = 1927 +/- 16 K at normal pressure"
        ),
    },
    "NaK-78": {
        "value": 785.0 + 273.15,
        "uncertainty_K": None,
        "source_citation": "Foust, O.J. (1972), Sodium-NaK Engineering Handbook, Vol. 1",
        "source_page_or_table": (
            "Chapter 1, eutectic NaK-78 boiling point 785 degC (estimate); 785 degC = 1058.15 K"
        ),
    },
}


class LiquidMetalInputError(ValueError):
    """Raised when liquid-metal inputs are missing or physically invalid."""


def _pos(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise LiquidMetalInputError(f"{name} must be positive and finite, got {value}")
    return value


def _range_flag(cid: str, var: str, value: float, lo: float, hi: float) -> ValidityFlag | None:
    if value < lo or value > hi:
        return ValidityFlag(cid, var, float(value), (lo, hi))
    return None


def _lattice(lattice_type: str) -> str:
    lt = str(lattice_type).lower()
    if lt in ("hexagonal", "hex"):
        lt = TRIANGULAR
    if lt not in (SQUARE, TRIANGULAR):
        raise LiquidMetalInputError(
            f"lattice_type must be 'square' or 'triangular' (hexagonal), got {lattice_type!r}"
        )
    return lt


def _liquid_metal(coolant_id: str) -> str:
    cid = resolve_coolant_id(coolant_id)
    if cid not in LIQUID_METAL_COOLANTS:
        raise LiquidMetalInputError(
            f"M4-T06 covers liquid metals {', '.join(LIQUID_METAL_COOLANTS)} only, got {coolant_id!r}"
        )
    return cid


# --------------------------------------------------------------------------------------
# Nusselt correlations
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LiquidMetalNusseltResult:
    """Liquid-metal Nusselt number with correlation, Peclet number and validity flags."""

    nusselt: float
    correlation_id: str
    geometry: str
    peclet: float
    reynolds: float | None
    prandtl: float | None
    pitch_over_diameter: float | None = None
    lattice_type: str | None = None
    heat_transfer_coefficient_W_m2K: float | None = None
    cross_check_nusselt: float | None = None
    cross_check_correlation_id: str | None = None
    cross_check_flags: tuple[ValidityFlag, ...] = ()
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
            "correlation_id": self.correlation_id,
            "geometry": self.geometry,
            "peclet": self.peclet,
            "reynolds": self.reynolds,
            "prandtl": self.prandtl,
            "pitch_over_diameter": self.pitch_over_diameter,
            "lattice_type": self.lattice_type,
            "heat_transfer_coefficient_W_m2K": self.heat_transfer_coefficient_W_m2K,
            "cross_check_nusselt": self.cross_check_nusselt,
            "cross_check_correlation_id": self.cross_check_correlation_id,
            "cross_check_flags": [f.as_dict() for f in self.cross_check_flags],
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


def peclet_number(reynolds: float, prandtl: float) -> float:
    """Pe = Re Pr."""
    return _pos("reynolds", reynolds) * _pos("prandtl", prandtl)


def mikityuk_bundle_nusselt(peclet: float, pitch_over_diameter: float) -> float:
    """L1 Mikityuk (2009) Nu for triangular and square rod bundles (expression only)."""
    pe = _pos("peclet", peclet)
    pd = _pos("pitch_over_diameter", pitch_over_diameter)
    return 0.047 * (1.0 - math.exp(-3.8 * (pd - 1.0))) * (pe**0.77 + 250.0)


def skupinski_tube_nusselt(peclet: float) -> float:
    """L2 Skupinski et al. (1965) Nu for circular tubes, uniform heat flux (expression only)."""
    return 4.82 + 0.0185 * _pos("peclet", peclet) ** 0.827


def seban_shimazaki_tube_nusselt(peclet: float) -> float:
    """L3 Seban-Shimazaki (1951) Nu for circular tubes, uniform wall temperature (expression only)."""
    return 5.0 + 0.025 * _pos("peclet", peclet) ** 0.8


def _split_peclet(
    peclet: float | None, reynolds: float | None, prandtl: float | None
) -> tuple[float, float | None, float | None]:
    if peclet is None:
        if reynolds is None or prandtl is None:
            raise LiquidMetalInputError("supply peclet, or both reynolds and prandtl")
        peclet = peclet_number(reynolds, prandtl)
    return _pos("peclet", peclet), reynolds, prandtl


def liquid_metal_bundle_nusselt(
    pitch_over_diameter: float,
    *,
    peclet: float | None = None,
    reynolds: float | None = None,
    prandtl: float | None = None,
    lattice_type: str = TRIANGULAR,
    hydraulic_diameter_m: float | None = None,
    thermal_conductivity_W_mK: float | None = None,
) -> LiquidMetalNusseltResult:
    """L1 Mikityuk (2009) rod-bundle Nusselt number with Pe and P/D validity checks."""
    pe, re, pr = _split_peclet(peclet, reynolds, prandtl)
    pd = _pos("pitch_over_diameter", pitch_over_diameter)
    lt = _lattice(lattice_type)
    flags = [
        f
        for f in (
            _range_flag(L1_ID, "Pe", pe, *L1_PE_RANGE),
            _range_flag(L1_ID, "P_over_D", pd, *L1_P_OVER_D_RANGE),
        )
        if f is not None
    ]
    notes: list[str] = []
    if pe < L1_PE_RANGE[0]:
        notes.append(
            "Pe < 30 is below the Mikityuk range; no laminar liquid-metal bundle limit is approved"
        )
    nu = mikityuk_bundle_nusselt(pe, pd)
    htc = None
    if hydraulic_diameter_m is not None and thermal_conductivity_W_mK is not None:
        htc = nu * _pos("thermal_conductivity_W_mK", thermal_conductivity_W_mK) / _pos(
            "hydraulic_diameter_m", hydraulic_diameter_m
        )
    return LiquidMetalNusseltResult(
        nusselt=nu,
        correlation_id=L1_ID,
        geometry=ROD_BUNDLE,
        peclet=pe,
        reynolds=re,
        prandtl=pr,
        pitch_over_diameter=pd,
        lattice_type=lt,
        heat_transfer_coefficient_W_m2K=htc,
        flags=tuple(flags),
        notes=tuple(notes),
    )


def liquid_metal_tube_nusselt(
    *,
    peclet: float | None = None,
    reynolds: float | None = None,
    prandtl: float | None = None,
    hydraulic_diameter_m: float | None = None,
    thermal_conductivity_W_mK: float | None = None,
) -> LiquidMetalNusseltResult:
    """L2 Skupinski et al. (1965) tube Nusselt number with L3 Seban-Shimazaki cross-check."""
    pe, re, pr = _split_peclet(peclet, reynolds, prandtl)
    if pr is None and re is not None:
        pr = pe / re
    if re is None and pr is not None:
        re = pe / pr
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    f = _range_flag(L2_ID, "Pe", pe, *L2_PE_RANGE)
    if f is not None:
        flags.append(f)
    if pr is None or re is None:
        notes.append("Re and Pr not supplied; Skupinski Re and Pr validity ranges not checked")
    else:
        for f in (
            _range_flag(L2_ID, "Pr", pr, *L2_PR_RANGE),
            _range_flag(L2_ID, "Re", re, *L2_RE_RANGE),
        ):
            if f is not None:
                flags.append(f)
    cc_flags: list[ValidityFlag] = []
    f = _range_flag(L3_ID, "Pe", pe, *L3_PE_RANGE)
    if f is not None:
        cc_flags.append(f)
    if pr is not None and re is not None:
        for f in (
            _range_flag(L3_ID, "Pr", pr, *L3_PR_RANGE),
            _range_flag(L3_ID, "Re", re, *L3_RE_RANGE),
        ):
            if f is not None:
                cc_flags.append(f)
    nu = skupinski_tube_nusselt(pe)
    htc = None
    if hydraulic_diameter_m is not None and thermal_conductivity_W_mK is not None:
        htc = nu * _pos("thermal_conductivity_W_mK", thermal_conductivity_W_mK) / _pos(
            "hydraulic_diameter_m", hydraulic_diameter_m
        )
    return LiquidMetalNusseltResult(
        nusselt=nu,
        correlation_id=L2_ID,
        geometry=TUBE,
        peclet=pe,
        reynolds=re,
        prandtl=pr,
        heat_transfer_coefficient_W_m2K=htc,
        cross_check_nusselt=seban_shimazaki_tube_nusselt(pe),
        cross_check_correlation_id=L3_ID,
        cross_check_flags=tuple(cc_flags),
        flags=tuple(flags),
        notes=tuple(notes),
    )


def liquid_metal_nusselt(
    geometry: str,
    *,
    peclet: float | None = None,
    reynolds: float | None = None,
    prandtl: float | None = None,
    pitch_over_diameter: float | None = None,
    lattice_type: str = TRIANGULAR,
    hydraulic_diameter_m: float | None = None,
    thermal_conductivity_W_mK: float | None = None,
) -> LiquidMetalNusseltResult:
    """Dispatch: 'rod_bundle' uses L1 Mikityuk; 'tube' uses L2 Skupinski with L3 cross-check."""
    if geometry == ROD_BUNDLE:
        if pitch_over_diameter is None:
            raise LiquidMetalInputError("rod_bundle requires pitch_over_diameter")
        return liquid_metal_bundle_nusselt(
            pitch_over_diameter,
            peclet=peclet,
            reynolds=reynolds,
            prandtl=prandtl,
            lattice_type=lattice_type,
            hydraulic_diameter_m=hydraulic_diameter_m,
            thermal_conductivity_W_mK=thermal_conductivity_W_mK,
        )
    if geometry == TUBE:
        return liquid_metal_tube_nusselt(
            peclet=peclet,
            reynolds=reynolds,
            prandtl=prandtl,
            hydraulic_diameter_m=hydraulic_diameter_m,
            thermal_conductivity_W_mK=thermal_conductivity_W_mK,
        )
    raise LiquidMetalInputError(f"geometry must be 'rod_bundle' or 'tube', got {geometry!r}")


# --------------------------------------------------------------------------------------
# Wire-wrapped bundle geometry and friction
# --------------------------------------------------------------------------------------

# Bare-rod subchannel friction constants (a0, a1, a2), Cf' = a0 + a1 x + a2 x^2, x = P/D - 1
# (interior) or W/D - 1 (edge, corner). INL/CON-19-55220 Appendix E Table A.1; ANL/NSE-21/33 Table 2.
_BARE_SUBCHANNEL_CONSTANTS: dict[str, dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]]] = {
    "interior": {
        "laminar": ((26.00, 888.2, -3334.0), (62.97, 216.9, -190.2)),
        "turbulent": ((0.09378, 1.398, -8.664), (0.1458, 0.03632, -0.03333)),
    },
    "edge": {
        "laminar": ((26.18, 554.5, -1480.0), (44.40, 256.7, -267.6)),
        "turbulent": ((0.09377, 0.8732, -3.341), (0.1430, 0.04199, -0.04428)),
    },
    "corner": {
        "laminar": ((26.98, 1636.0, -10050.0), (87.26, 38.59, -55.12)),
        "turbulent": ((0.1004, 1.625, -11.85), (0.1499, 0.006706, -0.009567)),
    },
}
_EDGE_CORNER_TURBULENT_EXPONENT = 1.41


def hexagonal_bundle_subchannel_counts(n_rods: int) -> tuple[int, int, int, int]:
    """(n_rings, N_interior, N_edge, N_corner) of a hexagonal bundle with n_rods pins."""
    n = int(n_rods)
    if n < 7:
        raise LiquidMetalInputError(f"hexagonal wire-wrapped bundles need at least 7 rods, got {n_rods}")
    rings = (math.isqrt(12 * n - 3) - 3) // 6
    if 3 * rings * (rings + 1) + 1 != n:
        raise LiquidMetalInputError(
            f"n_rods={n_rods} is not a hexagonal bundle count (7, 19, 37, 61, 91, 127, 169, 217, ...)"
        )
    # rings is the number of pin rings around the centre rod. Interior (type 1)
    # subchannels: 6 * rings^2; edge: 6 * rings; corner: 6. 7-pin: 6, 6, 6;
    # 19-pin: 24, 12, 6; 37-pin: 54, 18, 6.
    return rings, 6 * rings * rings, 6 * rings, 6


@dataclass(frozen=True)
class WireWrapGeometry:
    """Subchannel geometry of a hexagonal wire-wrapped bundle (axial averages)."""

    rod_diameter_m: float
    rod_pitch_m: float
    wire_diameter_m: float
    wire_lead_length_m: float
    duct_to_rod_gap_m: float
    n_rods: int
    n_rings: int
    pitch_over_diameter: float
    wire_lead_over_rod_diameter: float
    wire_angle_from_vertical_rad: float
    subchannel_counts: tuple[int, int, int]
    flow_area_m2: tuple[float, float, float]
    bare_flow_area_m2: tuple[float, float, float]
    wetted_perimeter_m: tuple[float, float, float]
    bare_interior_wetted_perimeter_m: float
    hydraulic_diameter_m: tuple[float, float, float]
    projected_wire_area_m2: tuple[float, float, float]
    bundle_flow_area_m2: float
    bundle_wetted_perimeter_m: float
    bundle_hydraulic_diameter_m: float
    rod_and_wire_wetted_perimeter_m: float
    total_wetted_perimeter_m: float
    duct_inner_flat_to_flat_m: float

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        for k, v in d.items():
            if isinstance(v, tuple):
                d[k] = list(v)
        return d


def wire_wrap_geometry(
    *,
    rod_diameter_m: float,
    rod_pitch_m: float,
    wire_diameter_m: float,
    wire_lead_length_m: float,
    duct_to_rod_gap_m: float,
    n_rods: int,
) -> WireWrapGeometry:
    """Axial-average subchannel areas, wetted perimeters and hydraulic diameters.

    Wire cross-sections normal to the bundle axis are ellipses (area pi Dw^2 / (4 cos theta)
    per wire), theta being the wire angle from the vertical, cos theta = H / sqrt(H^2 +
    (pi (D + Dw))^2). Interior (between three rods), edge (two rods and duct wall) and corner
    (one rod and two duct walls) subchannels follow the standard hexagonal bundle
    definitions used by the Cheng-Todreas detailed correlation.
    """
    d = _pos("rod_diameter_m", rod_diameter_m)
    p = _pos("rod_pitch_m", rod_pitch_m)
    dw = _pos("wire_diameter_m", wire_diameter_m)
    h = _pos("wire_lead_length_m", wire_lead_length_m)
    gap = float(duct_to_rod_gap_m)
    if not math.isfinite(gap) or gap < 0.0:
        raise LiquidMetalInputError(f"duct_to_rod_gap_m must be finite and >= 0, got {duct_to_rod_gap_m}")
    if p < d + dw - 1e-12 * d:
        raise LiquidMetalInputError(
            f"rod_pitch_m {p} is smaller than rod_diameter_m + wire_diameter_m {d + dw}"
        )
    rings, n1, n2, n3 = hexagonal_bundle_subchannel_counts(n_rods)
    theta = math.acos(h / math.sqrt(h * h + (math.pi * (d + dw)) ** 2))
    ct = math.cos(theta)
    a1 = math.sqrt(3.0) / 4.0 * p * p - math.pi * d * d / 8.0 - math.pi * dw * dw / (8.0 * ct)
    a2 = p * (d / 2.0 + gap) - math.pi * d * d / 8.0 - math.pi * dw * dw / (8.0 * ct)
    a3 = (d / 2.0 + gap) ** 2 / math.sqrt(3.0) - math.pi * d * d / 24.0 - math.pi * dw * dw / (24.0 * ct)
    a1b = a1 + math.pi * dw * dw / (8.0 * ct)
    a2b = a2 + math.pi * dw * dw / (8.0 * ct)
    a3b = a3 + math.pi * dw * dw / (24.0 * ct)
    pw1 = 0.5 * math.pi * d + 0.5 * math.pi * dw / ct
    pw2 = pw1 + p
    pw3 = (math.pi * d + math.pi * dw / ct) / 6.0 + 2.0 / math.sqrt(3.0) * (d / 2.0 + gap)
    for name, a in (("interior", a1), ("edge", a2), ("corner", a3)):
        if a <= 0.0:
            raise LiquidMetalInputError(f"{name} subchannel flow area is not positive ({a})")
    de = tuple(4.0 * a / pw for a, pw in zip((a1, a2, a3), (pw1, pw2, pw3), strict=True))
    ar1 = math.pi * (d + dw) * dw / 6.0
    ar2 = math.pi * (d + dw) * dw / 4.0
    ar3 = ar1
    ab = n1 * a1 + n2 * a2 + n3 * a3
    pb_total = n1 * pw1 + n2 * pw2 + n3 * pw3
    ftf = math.sqrt(3.0) * rings * p + d + 2.0 * gap
    rod_wire = n_rods * math.pi * (d + dw)
    wrapper = 2.0 * math.sqrt(3.0) * ftf
    return WireWrapGeometry(
        rod_diameter_m=d,
        rod_pitch_m=p,
        wire_diameter_m=dw,
        wire_lead_length_m=h,
        duct_to_rod_gap_m=gap,
        n_rods=int(n_rods),
        n_rings=rings,
        pitch_over_diameter=p / d,
        wire_lead_over_rod_diameter=h / d,
        wire_angle_from_vertical_rad=theta,
        subchannel_counts=(n1, n2, n3),
        flow_area_m2=(a1, a2, a3),
        bare_flow_area_m2=(a1b, a2b, a3b),
        wetted_perimeter_m=(pw1, pw2, pw3),
        bare_interior_wetted_perimeter_m=0.5 * math.pi * d,
        hydraulic_diameter_m=de,  # type: ignore[arg-type]
        projected_wire_area_m2=(ar1, ar2, ar3),
        bundle_flow_area_m2=ab,
        bundle_wetted_perimeter_m=pb_total,
        bundle_hydraulic_diameter_m=4.0 * ab / pb_total,
        rod_and_wire_wetted_perimeter_m=rod_wire,
        total_wetted_perimeter_m=rod_wire + wrapper,
        duct_inner_flat_to_flat_m=ftf,
    )


def _bare_constant(kind: str, regime: str, ratio: float) -> float:
    low, high = _BARE_SUBCHANNEL_CONSTANTS[kind][regime]
    a0, a1, a2 = low if ratio <= 1.1 else high
    x = ratio - 1.0
    return a0 + a1 * x + a2 * x * x


@dataclass(frozen=True)
class WireWrapFrictionResult:
    correlation_id: str
    friction_factor: float | None
    regime: str
    reynolds: float
    geometry: WireWrapGeometry | None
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
            "geometry": None if self.geometry is None else self.geometry.as_dict(),
            "parameters": dict(self.parameters),
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


def upgraded_cheng_todreas_regime_boundaries(pitch_over_diameter: float) -> tuple[float, float]:
    """Upgraded Cheng-Todreas (2018): Re_bL = 320 10^(P/D - 1), Re_bT = 10000 10^(0.7 (P/D - 1))."""
    pd = _pos("pitch_over_diameter", pitch_over_diameter)
    return 320.0 * 10.0 ** (pd - 1.0), 10000.0 * 10.0 ** (0.7 * (pd - 1.0))


def _bundle_constant(
    geo: WireWrapGeometry, cf: tuple[float, float, float], m: float, deb: float
) -> float:
    n1, n2, n3 = geo.subchannel_counts
    ab = geo.bundle_flow_area_m2
    s = 0.0
    for n_i, a_i, de_i, cf_i in zip(
        (n1, n2, n3), geo.flow_area_m2, geo.hydraulic_diameter_m, cf, strict=True
    ):
        s += (n_i * a_i / ab) * (de_i / deb) ** ((1.0 + m) / (2.0 - m)) * cf_i ** (-1.0 / (2.0 - m))
    return s ** (-(2.0 - m))


def upgraded_cheng_todreas_wire_wrap_friction_factor(
    reynolds: float,
    *,
    rod_diameter_m: float,
    rod_pitch_m: float,
    wire_diameter_m: float,
    wire_lead_length_m: float,
    duct_to_rod_gap_m: float,
    n_rods: int,
) -> WireWrapFrictionResult:
    """F6 Upgraded Cheng-Todreas (2018) detailed wire-wrapped bundle Darcy friction factor."""
    re = _pos("reynolds", reynolds)
    geo = wire_wrap_geometry(
        rod_diameter_m=rod_diameter_m,
        rod_pitch_m=rod_pitch_m,
        wire_diameter_m=wire_diameter_m,
        wire_lead_length_m=wire_lead_length_m,
        duct_to_rod_gap_m=duct_to_rod_gap_m,
        n_rods=n_rods,
    )
    d, dw, h = geo.rod_diameter_m, geo.wire_diameter_m, geo.wire_lead_length_m
    pd = geo.pitch_over_diameter
    wd_ratio = (d + geo.duct_to_rod_gap_m) / d
    theta = geo.wire_angle_from_vertical_rad
    tan2 = math.tan(theta) ** 2
    hd = h / d
    wd_t = (19.56 - 98.71 * (dw / d) + 303.47 * (dw / d) ** 2) * hd ** (-0.541)
    wd_l = 1.4 * wd_t
    ws_t = -11.0 * math.log10(hd) + 19.0
    ws_l = ws_t
    (de1, _, _) = geo.hydraulic_diameter_m
    (a1b, a2b, a3b) = geo.bare_flow_area_m2
    (ar1, ar2, ar3) = geo.projected_wire_area_m2
    pw1 = geo.wetted_perimeter_m[0]
    pw1b = geo.bare_interior_wetted_perimeter_m

    cf1l_b = _bare_constant("interior", "laminar", pd)
    cf1t_b = _bare_constant("interior", "turbulent", pd)
    cf2l_b = _bare_constant("edge", "laminar", wd_ratio)
    cf2t_b = _bare_constant("edge", "turbulent", wd_ratio)
    cf3l_b = _bare_constant("corner", "laminar", wd_ratio)
    cf3t_b = _bare_constant("corner", "turbulent", wd_ratio)

    cf1l = cf1l_b * (pw1b / pw1) + wd_l * (3.0 * ar1 / a1b) * (de1 / h) * (de1 / dw)
    cf1t = cf1t_b * (pw1b / pw1) + wd_t * (3.0 * ar1 / a1b) * (de1 / h) * (de1 / dw) ** 0.18
    corr2_l = 1.0 + ws_l * (ar2 / a2b) * tan2
    corr2_t = 1.0 + ws_t * (ar2 / a2b) * tan2
    corr3_l = 1.0 + ws_l * (ar3 / a3b) * tan2
    corr3_t = 1.0 + ws_t * (ar3 / a3b) * tan2
    notes: list[str] = []
    flags: list[ValidityFlag] = []
    if min(corr2_l, corr2_t, corr3_l, corr3_t) < 0.0:
        notes.append("wire sweeping correction term negative; friction factor not evaluated")
        return WireWrapFrictionResult(UCTD_ID, None, "undefined", re, geo, {}, (), tuple(notes))
    cf2l = cf2l_b * corr2_l
    cf2t = cf2t_b * corr2_t**_EDGE_CORNER_TURBULENT_EXPONENT
    cf3l = cf3l_b * corr3_l
    cf3t = cf3t_b * corr3_t**_EDGE_CORNER_TURBULENT_EXPONENT

    deb = geo.bundle_hydraulic_diameter_m
    cf_bl = _bundle_constant(geo, (cf1l, cf2l, cf3l), 1.0, deb)
    cf_bt = _bundle_constant(geo, (cf1t, cf2t, cf3t), 0.18, deb)
    re_bl, re_bt = upgraded_cheng_todreas_regime_boundaries(pd)
    f_l = cf_bl / re
    f_t = cf_bt / re**0.18
    params: dict[str, Any] = {
        "C_fbL": cf_bl,
        "C_fbT": cf_bt,
        "Re_bL": re_bl,
        "Re_bT": re_bt,
        "W_dT": wd_t,
        "W_dL": wd_l,
        "W_sT": ws_t,
        "W_sL": ws_l,
        "C_f_interior": {"laminar": cf1l, "turbulent": cf1t},
        "C_f_edge": {"laminar": cf2l, "turbulent": cf2t},
        "C_f_corner": {"laminar": cf3l, "turbulent": cf3t},
        "W_over_D": wd_ratio,
        "bundle_hydraulic_diameter_m": deb,
        "correlation_form": "upgraded Cheng-Todreas detailed (2018)",
    }
    if re <= re_bl:
        f, regime = f_l, "laminar"
    elif re >= re_bt:
        f, regime = f_t, "turbulent"
    else:
        psi = (math.log10(re) - math.log10(re_bl)) / (math.log10(re_bt) - math.log10(re_bl))
        f = f_t * psi ** (1.0 / 3.0) + f_l * (1.0 - psi) ** (1.0 / 3.0) * (1.0 - psi**7)
        regime = "transition"
        params["intermittency_Psi"] = psi
    for fl in (
        _range_flag(UCTD_ID, "Re", re, *UCTD_RE_RANGE),
        _range_flag(UCTD_ID, "P_over_D", pd, *UCTD_P_OVER_D_RANGE),
        _range_flag(UCTD_ID, "H_over_D", hd, *UCTD_H_OVER_D_RANGE),
        _range_flag(UCTD_ID, "n_rods", float(n_rods), *UCTD_N_RODS_RANGE),
    ):
        if fl is not None:
            flags.append(fl)
    notes.append(
        "bundle-average friction factor from interior, edge and corner subchannel constants; "
        "edge and corner constants use W/D = (D + duct_to_rod_gap) / D"
    )
    return WireWrapFrictionResult(
        UCTD_ID, f, regime, re, geo, params, tuple(flags), tuple(notes)
    )


def rehme_wire_wrap_friction_factor(
    reynolds: float,
    *,
    rod_diameter_m: float,
    rod_pitch_m: float,
    wire_diameter_m: float,
    wire_lead_length_m: float,
    duct_to_rod_gap_m: float,
    n_rods: int,
) -> WireWrapFrictionResult:
    """F6 Rehme (1973) wire-wrapped bundle Darcy friction factor (cross-check)."""
    re = _pos("reynolds", reynolds)
    geo = wire_wrap_geometry(
        rod_diameter_m=rod_diameter_m,
        rod_pitch_m=rod_pitch_m,
        wire_diameter_m=wire_diameter_m,
        wire_lead_length_m=wire_lead_length_m,
        duct_to_rod_gap_m=duct_to_rod_gap_m,
        n_rods=n_rods,
    )
    pd = geo.pitch_over_diameter
    dm = geo.rod_diameter_m + geo.wire_diameter_m
    h_dm = geo.wire_lead_length_m / dm
    sqrt_f = math.sqrt(pd) + (7.6 * (dm / geo.wire_lead_length_m) * pd * pd) ** 2.16
    ratio = geo.rod_and_wire_wetted_perimeter_m / geo.total_wetted_perimeter_m
    # IAEA (2024) Eq. (459) prints 0.9335; DASSH ANL/NSE-21/33 Eq. (4-1) prints 0.93335.
    # The IAEA handbook value is used because M4-T06 cites that handbook.
    f = (64.0 * math.sqrt(sqrt_f) / re + 0.0816 * sqrt_f**0.9335 / re**0.133) * ratio
    flags = [
        fl
        for fl in (
            _range_flag(REHME_ID, "Re", re, *REHME_RE_RANGE),
            _range_flag(REHME_ID, "P_over_D", pd, *REHME_P_OVER_D_RANGE),
            _range_flag(REHME_ID, "H_over_dm", h_dm, *REHME_H_OVER_DM_RANGE),
            _range_flag(REHME_ID, "n_rods", float(n_rods), *REHME_N_RODS_RANGE),
        )
        if fl is not None
    ]
    params = {
        "F": sqrt_f,
        "sqrt_F": math.sqrt(sqrt_f),
        "P_b_over_P_tot": ratio,
        "H_over_dm": h_dm,
        "dm_m": dm,
        "dm_definition": "rod diameter plus wire diameter",
    }
    notes = (
        "Rehme correlation has no laminar model; validity starts at Re = 1000",
        (
            "hydraulic diameter for the Rehme pressure drop is the bundle hydraulic diameter "
            "including wires and duct wall"
        ),
    )
    return WireWrapFrictionResult(
        REHME_ID, f, "transition_or_turbulent", re, geo, params, tuple(flags), notes
    )


def wire_wrapped_channel_pressure_drop(
    channel_id: str,
    segments: Sequence[PressureDropSegment],
    mass_flow_kg_s: float,
    flow_area_m2: float,
    *,
    rod_diameter_m: float,
    rod_pitch_m: float,
    wire_diameter_m: float,
    wire_lead_length_m: float,
    duct_to_rod_gap_m: float,
    n_rods: int,
    form_losses: Sequence[Mapping[str, Any]] | None = None,
    rho_in: float | None = None,
    rho_out: float | None = None,
    correlation: str = "upgraded_cheng_todreas",
) -> ChannelPressureDrop:
    """Channel pressure drop of a wire-wrapped bundle: friction + form + elevation + acceleration.

    The segment Reynolds number uses the wire-wrapped bundle hydraulic diameter (including
    wires and duct wall), not segment.hydraulic_diameter_m.
    """
    if not segments:
        raise LiquidMetalInputError("at least one pressure-drop segment is required")
    if form_losses is None:
        raise MissingTHInputError(
            "form_losses",
            ["form_loss_coefficients (explicit list, empty only if the channel has no local losses)"],
        )
    m_dot = _pos("mass_flow_kg_s", mass_flow_kg_s)
    area = _pos("flow_area_m2", flow_area_m2)
    g = m_dot / area
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    dp_fric = dp_grav = 0.0
    res_re: list[float] = []
    res_f: list[float] = []
    corr: list[str] = []
    geo_kw = {
        "rod_diameter_m": rod_diameter_m,
        "rod_pitch_m": rod_pitch_m,
        "wire_diameter_m": wire_diameter_m,
        "wire_lead_length_m": wire_lead_length_m,
        "duct_to_rod_gap_m": duct_to_rod_gap_m,
        "n_rods": n_rods,
    }
    for seg in segments:
        rho = _pos("segment rho", seg.rho)
        mu = _pos("segment mu", seg.mu)
        geo = wire_wrap_geometry(**geo_kw)  # type: ignore[arg-type]
        d_h = geo.bundle_hydraulic_diameter_m
        re = g * d_h / mu
        if correlation == "upgraded_cheng_todreas":
            fr = upgraded_cheng_todreas_wire_wrap_friction_factor(re, **geo_kw)  # type: ignore[arg-type]
        elif correlation == "rehme":
            fr = rehme_wire_wrap_friction_factor(re, **geo_kw)  # type: ignore[arg-type]
        else:
            raise LiquidMetalInputError(
                f"correlation must be 'upgraded_cheng_todreas' or 'rehme', got {correlation!r}"
            )
        if fr.friction_factor is None:
            raise LiquidMetalInputError("wire-wrap friction factor could not be evaluated")
        dp_fric += friction_pressure_drop_Pa(fr.friction_factor, seg.length_m, d_h, g, rho)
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
    return ChannelPressureDrop(
        channel_id=channel_id,
        mass_flow_kg_s=m_dot,
        mass_flux=g,
        dP_fric_Pa=dp_fric,
        dP_form_Pa=form.pressure_drop_Pa,
        dP_grav_Pa=dp_grav,
        dP_acc_Pa=dp_acc,
        dP_total_Pa=dp_fric + form.pressure_drop_Pa + dp_grav + dp_acc,
        segment_reynolds=tuple(res_re),
        segment_friction_factors=tuple(res_f),
        friction_correlations=tuple(corr),
        flags=tuple(flags),
        notes=tuple(notes),
    )


# --------------------------------------------------------------------------------------
# Freezing and boiling limits
# --------------------------------------------------------------------------------------


@cache
def _catalog(cid: str) -> dict[str, Any]:
    return json.loads((_MATERIALS_DIR / _CATALOG_FILES[cid]).read_text(encoding="utf-8"))


def liquid_metal_melting_point(coolant_id: str) -> dict[str, Any]:
    """Cited melting (freezing) point record of a liquid metal from the M2 catalog."""
    cid = _liquid_metal(coolant_id)
    rec = _catalog(cid)["thermophysical_properties"]["melting_point_K"]
    return {
        "coolant_id": cid,
        "value_K": float(rec["value"]),
        "source_citation": rec.get("source_citation", ""),
        "source_page_or_table": rec.get("source_page_or_table", ""),
        "record": "data/materials/" + _CATALOG_FILES[cid],
    }


def liquid_metal_boiling_point(coolant_id: str) -> dict[str, Any]:
    """Cited normal boiling point of a liquid metal (catalog record for Na, cited sources otherwise)."""
    cid = _liquid_metal(coolant_id)
    rec = _catalog(cid)["thermophysical_properties"].get("boiling_point_K")
    if isinstance(rec, dict):
        return {
            "coolant_id": cid,
            "value_K": float(rec["value"]),
            "source_citation": rec.get("source_citation", ""),
            "source_page_or_table": rec.get("source_page_or_table", ""),
            "record": "data/materials/" + _CATALOG_FILES[cid],
        }
    b = CITED_BOILING_POINTS[cid]
    return {
        "coolant_id": cid,
        "value_K": float(b["value"]),
        "uncertainty_K": b["uncertainty_K"],
        "source_citation": b["source_citation"],
        "source_page_or_table": b["source_page_or_table"],
        "record": "cited source (not recorded in the M2 catalog)",
    }


@dataclass(frozen=True)
class LimitFlag:
    """Explicit freezing or boiling limit flag."""

    flag: str
    coolant_id: str
    location: str
    temperature_K: float
    limit_K: float
    limit_name: str
    source_citation: str

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass(frozen=True)
class LiquidMetalLimitResult:
    coolant_id: str
    melting_point_K: float
    boiling_point_K: float
    checked_temperatures: Mapping[str, float]
    freezing_risk: bool
    boiling_risk: bool
    limit_flags: tuple[LimitFlag, ...]
    validity_flags: tuple[ValidityFlag, ...]
    melting_point_source: str
    boiling_point_source: str

    @property
    def usable_for_final_margins(self) -> bool:
        return not self.limit_flags and not self.validity_flags

    def as_dict(self) -> dict[str, Any]:
        return {
            "coolant_id": self.coolant_id,
            "melting_point_K": self.melting_point_K,
            "boiling_point_K": self.boiling_point_K,
            "checked_temperatures": dict(self.checked_temperatures),
            "freezing_risk": self.freezing_risk,
            "below_melting_point": self.freezing_risk,
            "boiling_risk": self.boiling_risk,
            "above_boiling_point": self.boiling_risk,
            "limit_flags": [f.as_dict() for f in self.limit_flags],
            "flags": [f.as_dict() for f in self.validity_flags],
            "melting_point_source": self.melting_point_source,
            "boiling_point_source": self.boiling_point_source,
            "usable_for_final_margins": self.usable_for_final_margins,
        }


def check_liquid_metal_limits(
    coolant_id: str, temperatures_K: Mapping[str, float | None]
) -> LiquidMetalLimitResult:
    """Check named temperatures (e.g. T_b, T_co) against cited melting and boiling points.

    T < T_melt raises freezing_risk and below_melting_point; T > T_boil raises boiling_risk
    and above_boiling_point. Both also emit out_of_validity_range flags.
    """
    cid = _liquid_metal(coolant_id)
    melt = liquid_metal_melting_point(cid)
    boil = liquid_metal_boiling_point(cid)
    t_m, t_b = melt["value_K"], boil["value_K"]
    checked: dict[str, float] = {}
    lf: list[LimitFlag] = []
    vf: list[ValidityFlag] = []
    for loc, t in temperatures_K.items():
        if t is None:
            continue
        t = float(t)
        checked[loc] = t
        if t < t_m:
            for name in ("freezing_risk", "below_melting_point"):
                lf.append(LimitFlag(name, cid, loc, t, t_m, "cited melting point", melt["source_citation"]))
            vf.append(
                ValidityFlag(
                    f"{FREEZING_RULE_ID} {cid} ({melt['source_citation']}; {melt['source_page_or_table']})",
                    f"{loc} temperature_K (below cited melting point)",
                    t,
                    f"T >= {t_m} K (cited melting point)",
                )
            )
        if t > t_b:
            for name in ("boiling_risk", "above_boiling_point"):
                lf.append(LimitFlag(name, cid, loc, t, t_b, "cited normal boiling point", boil["source_citation"]))
            vf.append(
                ValidityFlag(
                    f"{BOILING_RULE_ID} {cid} ({boil['source_citation']}; {boil['source_page_or_table']})",
                    f"{loc} temperature_K (above cited normal boiling point)",
                    t,
                    f"T <= {t_b} K (cited normal boiling point)",
                )
            )
    return LiquidMetalLimitResult(
        coolant_id=cid,
        melting_point_K=t_m,
        boiling_point_K=t_b,
        checked_temperatures=checked,
        freezing_risk=any(f.flag == "freezing_risk" for f in lf),
        boiling_risk=any(f.flag == "boiling_risk" for f in lf),
        limit_flags=tuple(lf),
        validity_flags=tuple(vf),
        melting_point_source=f"{melt['source_citation']}; {melt['source_page_or_table']}",
        boiling_point_source=f"{boil['source_citation']}; {boil['source_page_or_table']}",
    )


# --------------------------------------------------------------------------------------
# Axial liquid-metal channel solver
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LiquidMetalAxialCellResult:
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
    peclet: float | None
    nusselt: float | None
    nusselt_correlation_id: str | None
    cross_check_nusselt: float | None
    heat_transfer_coefficient_W_m2K: float | None
    heat_flux_W_m2: float
    T_clad_outer_K: float | None
    T_clad_inner_K: float | None
    freezing_risk: bool
    boiling_risk: bool
    limit_flags: tuple[LimitFlag, ...] = ()
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["limit_flags"] = [f.as_dict() for f in self.limit_flags]
        d["flags"] = [f.as_dict() for f in self.flags]
        d["notes"] = list(self.notes)
        return d


@dataclass(frozen=True)
class LiquidMetalChannelResult:
    channel_id: str
    coolant_id: str
    geometry: str
    friction_geometry: str
    mass_flow_kg_s: float
    inlet_temperature_K: float
    inlet_pressure_Pa: float
    cells: tuple[LiquidMetalAxialCellResult, ...]
    total_power_W: float
    enthalpy_rise_J_kg: float
    energy_balance_relative_residual: float
    outlet_temperature_K: float | None
    max_T_clad_outer_K: float | None
    max_T_clad_inner_K: float | None
    min_T_bulk_K: float | None
    freezing_risk: bool
    boiling_risk: bool
    limit_flags: tuple[LimitFlag, ...]
    pressure_drop: ChannelPressureDrop | None
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    usable_for_final_margins: bool = True
    margin_usability_reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "channel_id": self.channel_id,
            "coolant_id": self.coolant_id,
            "geometry": self.geometry,
            "friction_geometry": self.friction_geometry,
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
            "min_T_bulk_K": self.min_T_bulk_K,
            "freezing_risk": self.freezing_risk,
            "boiling_risk": self.boiling_risk,
            "limit_flags": [f.as_dict() for f in self.limit_flags],
            "pressure_drop": None if self.pressure_drop is None else self.pressure_drop.as_dict(),
            "out_of_validity_range": len(self.flags) > 0,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "margin_usability_reasons": list(self.margin_usability_reasons),
        }


_WIRE_KEYS = (
    "rod_diameter_m",
    "rod_pitch_m",
    "wire_diameter_m",
    "wire_lead_length_m",
    "duct_to_rod_gap_m",
    "n_rods",
)


def solve_channel_liquid_metal(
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
    geometry: str = ROD_BUNDLE,
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    friction_geometry: str | None = None,
    wire_wrap: Mapping[str, Any] | None = None,
    wire_wrap_correlation: str = "upgraded_cheng_todreas",
    relative_roughness: float | None = None,
    form_losses: Sequence[Mapping[str, Any]] | None = None,
    clad_model_kwargs: Mapping[str, Any] | None = None,
    pressure_drop_passes: int = 3,
    elevation_scale: float = 1.0,
) -> LiquidMetalChannelResult:
    """Axial liquid-metal solution of one channel (Na, Pb, LBE, NaK-78).

    Integrates the coolant enthalpy rise per axial cell from the M4-T03 mapped cell
    power, evaluates T_b from T_from_h (M4-T04), Pe, Nu (L1 Mikityuk for rod bundles,
    L2 Skupinski for tubes), h_conv, T_co = T_b + q'' / h_conv and T_ci from cylindrical
    clad conduction with temperature-dependent k_clad(T) (never constant clad k), checks
    freezing and boiling limits on T_b and T_co, computes the channel pressure drop and
    propagates usable_for_final_margins.
    """
    cid = _liquid_metal(coolant_id)
    m_dot = _pos("mass_flow_kg_s", mass_flow_kg_s)
    t_in = _pos("inlet_temperature_K", inlet_temperature_K)
    p_in = _pos("inlet_pressure_Pa", inlet_pressure_Pa)
    elev_scale = require_elevation_scale(elevation_scale)
    if geometry not in (ROD_BUNDLE, TUBE):
        raise LiquidMetalInputError(f"geometry must be 'rod_bundle' or 'tube', got {geometry!r}")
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
    if geometry == ROD_BUNDLE:
        if pitch_over_diameter is None:
            pitch_over_diameter = geo["pitch_over_diameter"]
        if lattice_type is None:
            lattice_type = geo["lattice_type"]
        if pitch_over_diameter is None or lattice_type is None:
            raise LiquidMetalInputError(
                f"channel {channel_id!r}: rod_bundle requires pitch_over_diameter and lattice_type; "
                "they are not declared by the mesh for this channel"
            )
        lattice_type = _lattice(lattice_type)
    fr_geo = friction_geometry or (BARE_ROD_BUNDLE if geometry == ROD_BUNDLE else PIPE)
    if fr_geo not in (PIPE, BARE_ROD_BUNDLE, WIRE_WRAPPED_BUNDLE):
        raise LiquidMetalInputError(
            f"friction_geometry must be 'pipe', 'bare_rod_bundle' or 'wire_wrapped_bundle', got {fr_geo!r}"
        )
    if fr_geo == PIPE and relative_roughness is None:
        raise MissingTHInputError("rough_wall_friction", ["relative_roughness"])
    if fr_geo == BARE_ROD_BUNDLE and (pitch_over_diameter is None or lattice_type is None):
        raise LiquidMetalInputError("bare_rod_bundle friction requires pitch_over_diameter and lattice_type")
    wire_kw: dict[str, Any] = {}
    if fr_geo == WIRE_WRAPPED_BUNDLE:
        missing = [k for k in _WIRE_KEYS if wire_wrap is None or wire_wrap.get(k) is None]
        if missing:
            raise MissingTHInputError("wire_wrapped_bundle_friction", [f"wire_wrap.{k}" for k in missing])
        wire_kw = {k: wire_wrap[k] for k in _WIRE_KEYS}  # type: ignore[index]

    flow_area = cells[0].flow_area_m2
    g_flux = m_dot / flow_area

    inlet_state = evaluate_coolant_state(cid, t_in, p_in)
    if inlet_state.h is None:
        raise LiquidMetalInputError(
            f"inlet enthalpy undefined for {cid} at T={t_in} K, P={p_in} Pa"
        )
    h_inlet = inlet_state.h

    flags: list[ValidityFlag] = []
    notes: list[str] = []
    reasons: list[str] = []
    usable = True
    limit_flags_all: list[LimitFlag] = []

    def add_flags(fs: Sequence[ValidityFlag], target: list[ValidityFlag]) -> None:
        for fl in fs:
            if fl not in target:
                target.append(fl)

    add_flags(inlet_state.flags, flags)
    if not inlet_state.usable_for_final_margins:
        usable = False
        reasons.append("inlet coolant properties not usable for final margins")
    inlet_limits = check_liquid_metal_limits(cid, {"inlet": t_in})
    if inlet_limits.limit_flags:
        limit_flags_all.extend(inlet_limits.limit_flags)
        add_flags(inlet_limits.validity_flags, flags)
        usable = False
        reasons.append("inlet temperature violates a freezing or boiling limit")
    if not power.usable_for_final_margins:
        usable = False
        reasons.append(f"power mapping not usable for final margins: {power.margin_usability_reason}")

    cell_pressures = [p_in] * len(cells)
    results: list[LiquidMetalAxialCellResult] = []
    dp_result: ChannelPressureDrop | None = None
    passes = max(1, int(pressure_drop_passes)) if form_losses is not None else 1

    for _pass_idx in range(passes):
        results = []
        flags_pass: list[ValidityFlag] = []
        notes_pass: list[str] = []
        usable_pass = True
        reasons_pass: list[str] = []
        limits_pass: list[LimitFlag] = []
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
            t_in_cell = T_from_h(cid, h_in, p_loc)
            t_out_cell = T_from_h(cid, h_out, p_loc)
            t_mid = T_from_h(cid, h_mid, p_loc)
            for tr in (t_in_cell, t_out_cell, t_mid):
                add_flags(tr.flags, cflags)
                if not tr.usable_for_final_margins:
                    usable_pass = False
                    reasons_pass.append(f"axial zone {c.axial_zone}: T_from_h not usable for final margins")
            tb = t_mid.temp_K
            q_flux = mp.Q_W / c.heated_area_m2 if c.heated_area_m2 > 0 else 0.0
            rho = mu = kk = pr = None
            re = pe = nu = htc = t_co = t_ci = None
            nu_id = None
            cc_nu = None
            if tb is not None:
                st = evaluate_coolant_state(cid, tb, p_loc)
                add_flags(st.flags, cflags)
                if not st.usable_for_final_margins:
                    usable_pass = False
                    reasons_pass.append(f"axial zone {c.axial_zone}: coolant properties not usable for final margins")
                rho, mu, kk, pr = st.rho, st.mu, st.k, st.Pr
            if rho and mu and kk and pr:
                d_h = c.hydraulic_diameter_m
                re = g_flux * d_h / mu
                pe = re * pr
                nr = liquid_metal_nusselt(
                    geometry,
                    peclet=pe,
                    reynolds=re,
                    prandtl=pr,
                    pitch_over_diameter=pitch_over_diameter,
                    lattice_type=lattice_type or TRIANGULAR,
                )
                nu, htc, nu_id = nr.nusselt, nr.nusselt / d_h * kk, nr.correlation_id
                cc_nu = nr.cross_check_nusselt
                add_flags(nr.flags, cflags)
                cnotes.extend(nr.notes)
                if nr.flags:
                    usable_pass = False
                    reasons_pass.append(
                        f"axial zone {c.axial_zone}: liquid-metal Nusselt correlation outside validity range"
                    )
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
                    add_flags(cc.flags, cflags)
                    if not cc.usable_for_final_margins:
                        usable_pass = False
                        reasons_pass.append(
                            f"axial zone {c.axial_zone}: clad conductivity evaluation not usable for final margins"
                        )
            lim = check_liquid_metal_limits(
                cid,
                {
                    "T_b_in": t_in_cell.temp_K,
                    "T_b": tb,
                    "T_b_out": t_out_cell.temp_K,
                    "T_co": t_co,
                },
            )
            if lim.limit_flags:
                limits_pass.extend(lim.limit_flags)
                add_flags(lim.validity_flags, cflags)
                usable_pass = False
                what = sorted({f"{f.flag} at {f.location}" for f in lim.limit_flags})
                reasons_pass.append(f"axial zone {c.axial_zone}: " + ", ".join(what))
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
            add_flags(cflags, flags_pass)
            results.append(
                LiquidMetalAxialCellResult(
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
                    peclet=pe,
                    nusselt=nu,
                    nusselt_correlation_id=nu_id,
                    cross_check_nusselt=cc_nu,
                    heat_transfer_coefficient_W_m2K=htc,
                    heat_flux_W_m2=q_flux,
                    T_clad_outer_K=t_co,
                    T_clad_inner_K=t_ci,
                    freezing_risk=lim.freezing_risk,
                    boiling_risk=lim.boiling_risk,
                    limit_flags=lim.limit_flags,
                    flags=tuple(cflags),
                    notes=tuple(dict.fromkeys(cnotes)),
                )
            )

        if form_losses is not None and len(segments) == len(cells):
            if fr_geo == WIRE_WRAPPED_BUNDLE:
                dp_result = wire_wrapped_channel_pressure_drop(
                    channel_id,
                    segments,
                    m_dot,
                    flow_area,
                    form_losses=form_losses,
                    rho_in=rho_inlet,
                    rho_out=rho_outlet,
                    correlation=wire_wrap_correlation,
                    **wire_kw,
                )
            else:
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
            add_flags(dp_result.flags, flags_pass)
            if not dp_result.usable_for_final_margins:
                usable_pass = False
                reasons_pass.append("channel pressure drop not usable for final margins")
            new_p: list[float] = []
            p_cursor = p_in
            g2 = dp_result.mass_flux**2
            for seg, ff in zip(segments, dp_result.segment_friction_factors, strict=True):
                d_h = seg.hydraulic_diameter_m
                if fr_geo == WIRE_WRAPPED_BUNDLE:
                    d_h = wire_wrap_geometry(**wire_kw).bundle_hydraulic_diameter_m
                dp_seg = ff * seg.length_m / d_h * g2 / (2.0 * seg.rho) + elevation_pressure_drop_Pa(
                    seg.rho, seg.dz_m
                )
                new_p.append(p_cursor - 0.5 * dp_seg)
                p_cursor -= dp_seg
            cell_pressures = new_p
        elif form_losses is None:
            notes_pass.append(
                "form_loss_coefficients not supplied; channel pressure drop not computed and local "
                "pressure kept at the inlet pressure"
            )

        add_flags(flags_pass, flags)
        notes.extend(notes_pass)
        if not usable_pass:
            usable = False
        reasons.extend(reasons_pass)
        limit_flags_all.extend(limits_pass)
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
    tbs = [r.T_bulk_K for r in results if r.T_bulk_K is not None]
    uniq_limits: list[LimitFlag] = []
    for f in limit_flags_all:
        if f not in uniq_limits:
            uniq_limits.append(f)
    return LiquidMetalChannelResult(
        channel_id=channel_id,
        coolant_id=cid,
        geometry=geometry,
        friction_geometry=fr_geo,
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
        min_T_bulk_K=min(tbs) if tbs else None,
        freezing_risk=any(f.flag == "freezing_risk" for f in uniq_limits),
        boiling_risk=any(f.flag == "boiling_risk" for f in uniq_limits),
        limit_flags=tuple(uniq_limits),
        pressure_drop=dp_result,
        flags=tuple(flags),
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
        margin_usability_reasons=tuple(dict.fromkeys(reasons)),
    )


__all__ = [
    "BOILING_RULE_ID",
    "CITED_BOILING_POINTS",
    "FREEZING_RULE_ID",
    "L1_ID",
    "L2_ID",
    "L3_ID",
    "LIQUID_METAL_COOLANTS",
    "REHME_ID",
    "UCTD_ID",
    "LimitFlag",
    "LiquidMetalAxialCellResult",
    "LiquidMetalChannelResult",
    "LiquidMetalInputError",
    "LiquidMetalLimitResult",
    "LiquidMetalNusseltResult",
    "WireWrapFrictionResult",
    "WireWrapGeometry",
    "check_liquid_metal_limits",
    "hexagonal_bundle_subchannel_counts",
    "liquid_metal_boiling_point",
    "liquid_metal_bundle_nusselt",
    "liquid_metal_melting_point",
    "liquid_metal_nusselt",
    "liquid_metal_tube_nusselt",
    "mikityuk_bundle_nusselt",
    "peclet_number",
    "rehme_wire_wrap_friction_factor",
    "seban_shimazaki_tube_nusselt",
    "skupinski_tube_nusselt",
    "solve_channel_liquid_metal",
    "upgraded_cheng_todreas_regime_boundaries",
    "upgraded_cheng_todreas_wire_wrap_friction_factor",
    "wire_wrap_geometry",
    "wire_wrapped_channel_pressure_drop",
]
