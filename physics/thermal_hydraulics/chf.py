"""CHF, DNBR and BWR MCPR from the 2006 Groeneveld look-up table and W-3 (M4-T11).

Approved records (data/thermal_hydraulics/approved_correlations.json):
- C1-GROENEVELD-2006-LUT: 24-pressure 2006 table, trilinear interpolation, K1-K8.
- C1-D2O-FLUID-SCALING: matched P/P_c, X_e and G*(D/(rho_l*sigma))**0.5.
- C1-RBMK-MCPR-PRIMARY: MCPR primary, local DNBR secondary, with K2 and K3.
- C2-W3-TONG-1967: W-3 PWR cross-check.
- C3-DNBR-MCPR-DEFINITIONS: DNBR(z), MDNBR, iterative channel CPR, MCPR.
- LIMIT-DNBR-DEFAULT and LIMIT-MCPR-DEFAULT: Rev 5 read-only defaults.

The look-up table values are read from data/thermal_hydraulics/groeneveld_2006_chf_lut.json.
They are never typed, approximated or synthesized in this module.
The Groeneveld et al. (2007) journal PDF was not retrieved for this ticket; the staged
table remains the NUREG/KM-0011 / M4-T01 source. CTF Theory Manual 4.4 prints a
Groeneveld quality range xe = -0.5 to 0.9; qualities above 0.9 are flagged.
D2O CHF remains not usable for final margins.

Out-of-range rule: no silent clamping and no table extrapolation. A point outside a
cited range is flagged out_of_validity_range and usable_for_final_margins is False.
W-3 outside its cited range is reported as not applicable.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from physics.materials.thermophysical_registry import ValidityFlag
from physics.thermal_hydraulics.coolant_properties import (
    evaluate_coolant_state,
    saturation_properties,
)
from physics.thermal_hydraulics.forced_convection import channel_geometry_from_mesh
from physics.thermal_hydraulics.friction import STANDARD_GRAVITY_M_S2
from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField
from physics.thermal_hydraulics.two_phase import equilibrium_quality

LUT_ID = "C1-GROENEVELD-2006-LUT"
D2O_ID = "C1-D2O-FLUID-SCALING"
RBMK_ID = "C1-RBMK-MCPR-PRIMARY"
W3_ID = "C2-W3-TONG-1967"
DNBR_ID = "C3-DNBR-MCPR-DEFINITIONS"
LIMIT_DNBR_ID = "LIMIT-DNBR-DEFAULT"
LIMIT_MCPR_ID = "LIMIT-MCPR-DEFAULT"

REPO_ROOT = Path(__file__).resolve().parents[2]
LUT_PATH = REPO_ROOT / "data" / "thermal_hydraulics" / "groeneveld_2006_chf_lut.json"

# Exact SI definitions used only at the W-3 English-unit boundary.
# 1 in = 0.0254 m; 1 ft = 0.3048 m; 1 lb = 0.45359237 kg; IT Btu = 1055.05585262 J;
# 1 psi = 6894.757293168 Pa. Same constants as physics/thermal_hydraulics/gap.py.
_IN_M = 0.0254
_FT_M = 0.3048
_LB_KG = 0.45359237
_BTU_IT_J = 1055.05585262
_HR_S = 3600.0
_PSI_PA = 6894.757293168

LUT_P_MPA = (0.1, 21.0)
LUT_G = (0.0, 8000.0)
LUT_X = (-0.5, 1.0)
K1_DH_M = (0.003, 0.025)

W3_P_PSIA = (800.0, 2300.0)
W3_G_OVER_1E6 = (1.0, 5.0)
W3_D_IN = (0.2, 0.7)
W3_X = (-0.15, 0.15)
W3_L_IN = (10.0, 144.0)

FLOW_VERTICAL_UP = "vertical_upward"
FLOW_VERTICAL_DOWN = "vertical_downward"
FLOW_HORIZONTAL = "horizontal"
_FLOW_ORIENTATIONS = (FLOW_VERTICAL_UP, FLOW_VERTICAL_DOWN, FLOW_HORIZONTAL)

BWR_TYPES = frozenset({"BWR", "RBMK", "RBMK-1000"})


class ChfInputError(ValueError):
    """Raised when CHF inputs are missing or physically invalid."""


class ChfUnavailableError(RuntimeError):
    """Raised when a CHF evaluation is refused."""


class LimitSelectionError(ValueError):
    """Raised when a thermal-limit selection is not a built-in cited identifier."""


def _pos(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise ChfInputError(f"{name} must be positive and finite, got {value}")
    return value


def _finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ChfInputError(f"{name} must be finite, got {value}")
    return value


def _flag_range(cid: str, var: str, value: float, lo: float, hi: float) -> ValidityFlag | None:
    if value < lo or value > hi:
        return ValidityFlag(cid, var, value, (lo, hi))
    return None


def _psia(pressure_Pa: float) -> float:
    return pressure_Pa / _PSI_PA


def _inch(length_m: float) -> float:
    return length_m / _IN_M


def _g_lbm_hr_ft2(mass_flux_kg_m2_s: float) -> float:
    return mass_flux_kg_m2_s * (_FT_M**2) * _HR_S / _LB_KG


def _h_btu_lbm(enthalpy_J_kg: float) -> float:
    return enthalpy_J_kg * _LB_KG / _BTU_IT_J


def _q_btu_hr_ft2_to_W_m2(q_btu: float) -> float:
    return q_btu * _BTU_IT_J / (_HR_S * _FT_M**2)


@lru_cache(maxsize=1)
def load_groeneveld_lut() -> dict[str, Any]:
    """Load the staged 2006 Groeneveld look-up table. Refuse if the file is missing."""
    if not LUT_PATH.is_file():
        raise ChfUnavailableError(
            "2006 Groeneveld CHF look-up table is not present at "
            f"{LUT_PATH}; LUT CHF is refused"
        )
    record = json.loads(LUT_PATH.read_text(encoding="utf-8"))
    values = record.get("chf_kW_m2")
    if not isinstance(values, list) or len(values) != 24:
        raise ChfUnavailableError(
            "staged Groeneveld look-up table is incomplete; LUT CHF is refused"
        )
    return record


def lookup_table_node_kW_m2(pressure_MPa: float, mass_flux: float, quality: float) -> float:
    """Return the tabulated CHF at an exact table node. Refuse a non-node request."""
    lut = load_groeneveld_lut()
    try:
        ip = lut["pressures_MPa"].index(pressure_MPa)
        ig = lut["mass_fluxes_kg_m2_s"].index(mass_flux)
        ix = lut["qualities"].index(quality)
    except ValueError as exc:
        raise ChfInputError(
            f"({pressure_MPa}, {mass_flux}, {quality}) is not a look-up table node"
        ) from exc
    return float(lut["chf_kW_m2"][ip][ig][ix])


def _bracket(axis: Sequence[float], value: float) -> tuple[int, int, float]:
    if value == axis[-1]:
        last = len(axis) - 1
        return last, last, 0.0
    i0 = 0
    while i0 < len(axis) - 2 and axis[i0 + 1] < value:
        i0 += 1
    if value < axis[i0]:
        i0 = 0
    i1 = i0 + 1
    frac = (value - axis[i0]) / (axis[i1] - axis[i0])
    return i0, i1, frac


def trilinear_lut_chf_kW_m2(
    pressure_MPa: float, mass_flux_kg_m2_s: float, quality: float
) -> tuple[float | None, tuple[ValidityFlag, ...]]:
    """Trilinear interpolation of the 2006 table. No extrapolation beyond table limits."""
    lut = load_groeneveld_lut()
    p = _finite("pressure_MPa", pressure_MPa)
    g = _finite("mass_flux_kg_m2_s", mass_flux_kg_m2_s)
    x = _finite("quality", quality)
    flags: list[ValidityFlag] = []
    for flag in (
        _flag_range(LUT_ID, "pressure_MPa", p, *LUT_P_MPA),
        _flag_range(LUT_ID, "mass_flux_kg_m2_s", g, *LUT_G),
        _flag_range(LUT_ID, "quality", x, *LUT_X),
    ):
        if flag is not None:
            flags.append(flag)
    if flags:
        return None, tuple(flags)
    axes = (lut["pressures_MPa"], lut["mass_fluxes_kg_m2_s"], lut["qualities"])
    values = lut["chf_kW_m2"]
    bounds = [_bracket(axis, point) for axis, point in zip(axes, (p, g, x), strict=True)]
    result = 0.0
    for ip, wp in ((bounds[0][0], 1.0 - bounds[0][2]), (bounds[0][1], bounds[0][2])):
        for ig, wg in ((bounds[1][0], 1.0 - bounds[1][2]), (bounds[1][1], bounds[1][2])):
            for ix, wx in ((bounds[2][0], 1.0 - bounds[2][2]), (bounds[2][1], bounds[2][2])):
                result += wp * wg * wx * float(values[ip][ig][ix])
    return result, ()


def hem_void_fraction(quality: float, rho_f: float, rho_g: float) -> float:
    """Homogeneous-equilibrium void fraction used only inside Groeneveld K4 and K8."""
    if quality <= 0.0:
        return 0.0
    return quality * rho_f / (quality * rho_f + (1.0 - quality) * rho_g)


def correction_k1(hydraulic_diameter_m: float) -> tuple[float, tuple[ValidityFlag, ...]]:
    """K1 diameter factor, CTF Theory Manual 4.4 Eq. (563)."""
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    flags: list[ValidityFlag] = []
    flag = _flag_range(LUT_ID, "hydraulic_diameter_m", d_h, *K1_DH_M)
    if flag is not None:
        flags.append(flag)
    if d_h >= 0.025:
        return 0.57, tuple(flags)
    return math.sqrt(0.008 / d_h), tuple(flags)


def correction_k2(
    pitch_m: float, rod_diameter_m: float, quality: float
) -> float:
    """K2 bundle factor, CTF Eqs. (564a)-(564b). Quality is limited to non-negative values."""
    pitch = _pos("pitch_m", pitch_m)
    d_rod = _pos("rod_diameter_m", rod_diameter_m)
    if pitch <= d_rod:
        raise ChfInputError("pitch_m must exceed rod_diameter_m")
    delta = pitch - d_rod
    x_lim = min(1.0, max(0.0, quality))
    return min(1.0, (0.5 + 2.0 * delta / d_rod) * math.exp(-(x_lim ** (1.0 / 3.0)) / 2.0))


def correction_k3(
    hydraulic_diameter_m: float,
    mass_flux_kg_m2_s: float,
    spacer_loss_coefficient: float,
    distance_from_spacer_m: float,
) -> float:
    """K3 spacer factor, CTF Eqs. (565a)-(565b)."""
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    g = _finite("mass_flux_kg_m2_s", mass_flux_kg_m2_s)
    k_loss = _pos("spacer_loss_coefficient", spacer_loss_coefficient)
    l_sp = _finite("distance_from_spacer_m", distance_from_spacer_m)
    if l_sp < 0.0:
        raise ChfInputError("distance_from_spacer_m must be >= 0")
    a = 1.5 * math.sqrt(k_loss) * ((abs(g) / 1000.0) ** 0.2)
    return 1.0 + a * math.exp(-0.1 * l_sp / d_h)


def correction_k4(
    hydraulic_diameter_m: float,
    heated_length_m: float,
    quality: float,
    rho_f: float,
    rho_g: float,
) -> float:
    """K4 heated-length factor, CTF Eqs. (566a)-(566b), applied for L/D_h > 5."""
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    length = _pos("heated_length_m", heated_length_m)
    if length / d_h <= 5.0:
        return 1.0
    alpha = hem_void_fraction(quality, rho_f, rho_g)
    return math.exp((d_h / length) * math.exp(2.0 * alpha))


def correction_k5(quality: float, q_local_W_m2: float, q_bla_W_m2: float | None) -> float:
    """K5 axial flux factor, CTF Eq. (567)."""
    if quality <= 0.0:
        return 1.0
    if q_bla_W_m2 is None or q_bla_W_m2 <= 0.0:
        raise ChfInputError(
            "K5 requires a positive boiling-length average heat flux for quality > 0"
        )
    return float(q_local_W_m2) / float(q_bla_W_m2)


def correction_k6(
    quality: float, q_avg_W_m2: float | None, q_max_W_m2: float | None
) -> float:
    """K6 radial or circumferential flux factor, CTF Eq. (568)."""
    if quality <= 0.0:
        return 1.0
    if q_avg_W_m2 is None or q_max_W_m2 is None:
        return 1.0
    q_max = _pos("q_max_W_m2", q_max_W_m2)
    return float(q_avg_W_m2) / q_max


def correction_k7(
    *,
    flow_orientation: str,
    quality: float,
    mass_flux_kg_m2_s: float,
    hydraulic_diameter_m: float,
    rho_f: float,
    rho_g: float,
    friction_factor: float | None,
    void_fraction: float | None,
) -> tuple[float, tuple[str, ...]]:
    """K7 flow-orientation factor, CTF Eqs. (569a)-(569b). Vertical upward flow uses K7 = 1."""
    if flow_orientation not in _FLOW_ORIENTATIONS:
        raise ChfInputError(f"flow_orientation must be one of {_FLOW_ORIENTATIONS}")
    if flow_orientation == FLOW_VERTICAL_UP:
        return 1.0, ()
    notes: list[str] = []
    if friction_factor is None or void_fraction is None:
        raise ChfInputError(
            "K7 for non-vertical-upward flow requires friction_factor and void_fraction"
        )
    alpha = float(void_fraction)
    if alpha <= 0.0:
        notes.append("K7 void fraction is zero; T1 is undefined and K7 is set to 1")
        return 1.0, tuple(notes)
    g = float(mass_flux_kg_m2_s)
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    t1 = ((1.0 - quality) / (1.0 - alpha)) ** 2 * float(friction_factor) * g * g / (
        STANDARD_GRAVITY_M_S2 * d_h * rho_f * (rho_f - rho_g) * math.sqrt(alpha)
    )
    if t1 < 0.0:
        raise ChfInputError("K7 T1 evaluated negative")
    return 1.0 - math.exp(-math.sqrt(t1 / 3.0)), tuple(notes)


def correction_k8_downward_chf_kW_m2(
    *,
    pressure_MPa: float,
    mass_flux_kg_m2_s: float,
    quality: float,
    rho_f: float,
    rho_g: float,
) -> tuple[float | None, tuple[ValidityFlag, ...], tuple[str, ...]]:
    """Downward-flow CHF replacement from CTF Eqs. (570a)-(570b)."""
    g = float(mass_flux_kg_m2_s)
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    if g < -400.0:
        lut, lut_flags = trilinear_lut_chf_kW_m2(pressure_MPa, abs(g), quality)
        return lut, lut_flags, ("K8: G < -400 kg/(m^2 s); table evaluated at |G|",)
    if g >= 0.0:
        lut, lut_flags = trilinear_lut_chf_kW_m2(pressure_MPa, g, quality)
        return lut, lut_flags, ()
    lut_abs, flags_abs = trilinear_lut_chf_kW_m2(pressure_MPa, abs(g), quality)
    lut_pool, flags_pool = trilinear_lut_chf_kW_m2(pressure_MPa, 0.0, 0.0)
    flags.extend(flags_abs)
    flags.extend(flags_pool)
    if lut_abs is None or lut_pool is None:
        return None, tuple(flags), (
            "K8 downward interpolation refused because a table look-up is outside range",
        )
    alpha = hem_void_fraction(quality, rho_f, rho_g)
    if alpha < 0.8:
        c1 = 1.0
    elif alpha > 0.8:
        ratio = rho_f / rho_g
        c1 = (0.8 + 0.2 * ratio) / (alpha + (1.0 - alpha) * ratio)
    else:
        c1 = 1.0
        notes.append("K8 C1 at alpha_HEM = 0.8 uses the printed alpha_HEM < 0.8 branch")
    chf0 = lut_pool * (1.0 - alpha) * c1
    weight = (g - (-400.0)) / (0.0 - (-400.0))
    chf = lut_abs + weight * (chf0 - lut_abs)
    notes.append("K8 linear interpolation between |G| table CHF and pool-boiling CHF0")
    return chf, tuple(flags), tuple(notes)


@dataclass(frozen=True)
class CorrectionFactors:
    k1: float
    k2: float
    k3: float
    k4: float
    k5: float
    k6: float
    k7: float
    k8: float
    product: float
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "K1": self.k1,
            "K2": self.k2,
            "K3": self.k3,
            "K4": self.k4,
            "K5": self.k5,
            "K6": self.k6,
            "K7": self.k7,
            "K8": self.k8,
            "product": self.product,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class ChfResult:
    method: str
    chf_W_m2: float | None
    lut_chf_kW_m2: float | None
    applicable: bool
    out_of_validity_range: bool
    flags: tuple[ValidityFlag, ...]
    notes: tuple[str, ...]
    usable_for_final_margins: bool
    details: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "chf_W_m2": self.chf_W_m2,
            "lut_chf_kW_m2": self.lut_chf_kW_m2,
            "applicable": self.applicable,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "details": dict(self.details),
        }


def _d2o_equivalent_water_state(
    pressure_Pa: float,
    mass_flux_kg_m2_s: float,
    hydraulic_diameter_m: float,
) -> dict[str, float]:
    from CoolProp.CoolProp import AbstractState

    p_d2o = _pos("pressure_Pa", pressure_Pa)
    g_d2o = _finite("mass_flux_kg_m2_s", mass_flux_kg_m2_s)
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    pc_d2o = float(AbstractState("HEOS", "HeavyWater").p_critical())
    pc_h2o = float(AbstractState("HEOS", "Water").p_critical())
    p_h2o = p_d2o * pc_h2o / pc_d2o
    sat_d = saturation_properties("D2O", p_d2o)
    sat_h = saturation_properties("H2O", p_h2o)
    rho_d = sat_d.value("rho_f")
    sig_d = sat_d.value("sigma")
    hfg_d = sat_d.value("h_fg")
    rho_h = sat_h.value("rho_f")
    sig_h = sat_h.value("sigma")
    hfg_h = sat_h.value("h_fg")
    if None in (rho_d, sig_d, hfg_d, rho_h, sig_h, hfg_h):
        raise ChfUnavailableError(
            "D2O fluid-to-fluid scaling requires saturation rho_f, sigma and h_fg"
        )
    group_d = g_d2o * math.sqrt(d_h / (rho_d * sig_d))
    g_h2o = group_d / math.sqrt(d_h / (rho_h * sig_h))
    return {
        "pressure_Pa": p_h2o,
        "pressure_MPa": p_h2o / 1.0e6,
        "mass_flux_kg_m2_s": g_h2o,
        "p_over_pc_D2O": p_d2o / pc_d2o,
        "p_over_pc_H2O": p_h2o / pc_h2o,
        "scaling_group_D2O": group_d,
        "h_fg_D2O": float(hfg_d),
        "h_fg_H2O": float(hfg_h),
        "G_D2O": g_d2o,
        "G_H2O": g_h2o,
    }


def evaluate_correction_factors(
    *,
    quality: float,
    hydraulic_diameter_m: float,
    mass_flux_kg_m2_s: float,
    heated_length_m: float | None,
    rho_f: float,
    rho_g: float,
    apply_k1: bool = True,
    pitch_m: float | None = None,
    rod_diameter_m: float | None = None,
    spacer_loss_coefficient: float | None = None,
    distance_from_spacer_m: float | None = None,
    q_local_W_m2: float | None = None,
    q_bla_W_m2: float | None = None,
    q_avg_W_m2: float | None = None,
    q_max_W_m2: float | None = None,
    flow_orientation: str = FLOW_VERTICAL_UP,
    friction_factor: float | None = None,
    void_fraction: float | None = None,
    apply_k5: bool = False,
) -> tuple[CorrectionFactors, tuple[ValidityFlag, ...]]:
    """Evaluate approved K1-K8. Unused factors equal 1. Missing required inputs raise."""
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    k1 = 1.0
    if apply_k1:
        k1, k1_flags = correction_k1(hydraulic_diameter_m)
        flags.extend(k1_flags)
    k2 = 1.0
    if pitch_m is not None and rod_diameter_m is not None:
        k2 = correction_k2(pitch_m, rod_diameter_m, quality)
    k3 = 1.0
    k4 = 1.0
    if spacer_loss_coefficient is not None and distance_from_spacer_m is not None:
        k3 = correction_k3(
            hydraulic_diameter_m,
            mass_flux_kg_m2_s,
            spacer_loss_coefficient,
            distance_from_spacer_m,
        )
    if heated_length_m is not None:
        k4 = correction_k4(hydraulic_diameter_m, heated_length_m, quality, rho_f, rho_g)
    k5 = 1.0
    if apply_k5:
        if q_local_W_m2 is None:
            raise ChfInputError("K5 requires q_local_W_m2")
        k5 = correction_k5(quality, q_local_W_m2, q_bla_W_m2)
    k6 = correction_k6(quality, q_avg_W_m2, q_max_W_m2)
    k7, k7_notes = correction_k7(
        flow_orientation=flow_orientation,
        quality=quality,
        mass_flux_kg_m2_s=mass_flux_kg_m2_s,
        hydraulic_diameter_m=hydraulic_diameter_m,
        rho_f=rho_f,
        rho_g=rho_g,
        friction_factor=friction_factor,
        void_fraction=void_fraction,
    )
    notes.extend(k7_notes)
    k8 = 1.0
    product = k1 * k2 * k3 * k4 * k5 * k6 * k7 * k8
    return (
        CorrectionFactors(k1, k2, k3, k4, k5, k6, k7, k8, product, tuple(notes)),
        tuple(flags),
    )


def groeneveld_chf(
    *,
    coolant_id: str,
    pressure_Pa: float,
    mass_flux_kg_m2_s: float,
    quality: float,
    hydraulic_diameter_m: float,
    heated_length_m: float | None = None,
    pitch_m: float | None = None,
    rod_diameter_m: float | None = None,
    spacer_loss_coefficient: float | None = None,
    distance_from_spacer_m: float | None = None,
    q_local_W_m2: float | None = None,
    q_bla_W_m2: float | None = None,
    q_avg_W_m2: float | None = None,
    q_max_W_m2: float | None = None,
    flow_orientation: str = FLOW_VERTICAL_UP,
    friction_factor: float | None = None,
    void_fraction: float | None = None,
    apply_k5: bool = False,
    apply_k1: bool = True,
) -> ChfResult:
    """2006 Groeneveld LUT CHF with approved correction factors."""
    if coolant_id not in ("H2O", "D2O"):
        raise ChfUnavailableError(
            f"Groeneveld LUT CHF is approved for H2O and D2O, not {coolant_id}"
        )
    p = _pos("pressure_Pa", pressure_Pa)
    g = _finite("mass_flux_kg_m2_s", mass_flux_kg_m2_s)
    x = _finite("quality", quality)
    d_h = _pos("hydraulic_diameter_m", hydraulic_diameter_m)
    notes: list[str] = []
    flags: list[ValidityFlag] = []
    details: dict[str, Any] = {"coolant_id": coolant_id, "fluid_scaling_applied": False}
    lookup_p_MPa = p / 1.0e6
    lookup_g = g
    sat_id = coolant_id
    sat_p = p
    chf_scale = 1.0
    if coolant_id == "D2O":
        scaled = _d2o_equivalent_water_state(p, g, d_h)
        lookup_p_MPa = scaled["pressure_MPa"]
        lookup_g = scaled["mass_flux_kg_m2_s"]
        sat_id = "H2O"
        sat_p = scaled["pressure_Pa"]
        chf_scale = (scaled["G_D2O"] / scaled["G_H2O"]) * (scaled["h_fg_D2O"] / scaled["h_fg_H2O"])
        details.update(scaled)
        details["fluid_scaling_applied"] = True
        details["chf_scaling"] = (
            "CHF_D2O = CHF_H2O * (G_D2O/G_H2O) * (h_fg_D2O/h_fg_H2O) "
            "from boiling-number match after equivalent water look-up"
        )
        details["chf_scaling_citation"] = (
            "KIT review 'Review on critical heat flux in water cooled reactors', "
            "Section 4.1 fluid-to-fluid scaling, boiling-number match; "
            "approved record C1-D2O-FLUID-SCALING lists the matching groups "
            "and does not print this CHF conversion"
        )
        notes.append("fluid_scaling_applied")
        notes.append(
            "D2O CHF conversion is not printed on the approved record; "
            "usable_for_final_margins is False"
        )
    if x > 0.9:
        flags.append(
            ValidityFlag(
                LUT_ID,
                "quality",
                x,
                "CTF Theory Manual 4.4 printed Groeneveld quality range xe = -0.5 to 0.9",
            )
        )
        notes.append(
            "quality is above the CTF 4.4 printed Groeneveld limit of 0.9; "
            "the staged 2006 table nodes extend to 1.0 and the evaluation is flagged"
        )
    sat = saturation_properties(sat_id, sat_p)
    rho_f = sat.value("rho_f")
    rho_g = sat.value("rho_g")
    if rho_f is None or rho_g is None:
        raise ChfUnavailableError("saturation densities required for Groeneveld correction factors")
    if flow_orientation == FLOW_VERTICAL_DOWN or g < 0.0:
        lut, lut_flags, k8_notes = correction_k8_downward_chf_kW_m2(
            pressure_MPa=lookup_p_MPa,
            mass_flux_kg_m2_s=lookup_g if g >= 0.0 else g,
            quality=x,
            rho_f=rho_f,
            rho_g=rho_g,
        )
        notes.extend(k8_notes)
        flags.extend(lut_flags)
    else:
        lut, lut_flags = trilinear_lut_chf_kW_m2(lookup_p_MPa, lookup_g, x)
        flags.extend(lut_flags)
    factors, k_flags = evaluate_correction_factors(
        quality=x,
        hydraulic_diameter_m=d_h,
        mass_flux_kg_m2_s=g,
        heated_length_m=heated_length_m,
        rho_f=float(rho_f),
        rho_g=float(rho_g),
        apply_k1=apply_k1,
        pitch_m=pitch_m,
        rod_diameter_m=rod_diameter_m,
        spacer_loss_coefficient=spacer_loss_coefficient,
        distance_from_spacer_m=distance_from_spacer_m,
        q_local_W_m2=q_local_W_m2,
        q_bla_W_m2=q_bla_W_m2,
        q_avg_W_m2=q_avg_W_m2,
        q_max_W_m2=q_max_W_m2,
        flow_orientation=flow_orientation,
        friction_factor=friction_factor,
        void_fraction=void_fraction,
        apply_k5=apply_k5,
    )
    flags.extend(k_flags)
    notes.extend(factors.notes)
    details["correction_factors"] = factors.as_dict()
    details["lookup_pressure_MPa"] = lookup_p_MPa
    details["lookup_mass_flux_kg_m2_s"] = lookup_g
    if lut is None:
        return ChfResult(
            method=LUT_ID,
            chf_W_m2=None,
            lut_chf_kW_m2=None,
            applicable=False,
            out_of_validity_range=True,
            flags=tuple(flags),
            notes=tuple(
                notes + ["LUT look-up refused: point outside table limits; no extrapolation"]
            ),
            usable_for_final_margins=False,
            details=details,
        )
    chf_W = lut * 1000.0 * factors.product * chf_scale
    usable = not flags
    if coolant_id == "D2O":
        usable = False
    return ChfResult(
        method=LUT_ID,
        chf_W_m2=chf_W,
        lut_chf_kW_m2=lut,
        applicable=True,
        out_of_validity_range=bool(flags),
        flags=tuple(flags),
        notes=tuple(notes),
        usable_for_final_margins=usable,
        details=details,
    )


def w3_uniform_chf_btu_hr_ft2(
    *,
    pressure_psia: float,
    mass_flux_lbm_hr_ft2: float,
    quality: float,
    heated_diameter_in: float,
    h_f_btu_lbm: float,
    h_in_btu_lbm: float,
) -> float:
    """W-3 uniform CHF, CTF Eq. (544), English units as printed.

    The leading pressure coefficient 2.022 is the value printed in CTF Eq. (544).
    """
    p = float(pressure_psia)
    g = float(mass_flux_lbm_hr_ft2)
    x = float(quality)
    d_h = float(heated_diameter_in)
    dh_in = float(h_f_btu_lbm) - float(h_in_btu_lbm)
    term_p = (2.022 - 0.0004302 * p) + (0.1722 - 0.0000984 * p) * math.exp(
        (18.177 - 0.004129 * p) * x
    )
    term_g = (0.1484 - 1.596 * x + 0.1729 * x * abs(x)) * (g / 1.0e6) + 1.037
    term_x = 1.157 - 0.869 * x
    term_d = 0.2664 + 0.8357 * math.exp(-3.151 * d_h)
    term_h = 0.8258 + 0.000794 * dh_in
    return 1.0e6 * term_p * term_g * term_x * term_d * term_h


def w3_cold_wall_factor(
    *,
    hydraulic_diameter_in: float,
    heated_diameter_in: float,
    quality: float,
    mass_flux_lbm_hr_ft2: float,
    pressure_psia: float,
) -> float:
    """Tong cold-wall factor, CTF Eq. (545)."""
    d_h = float(hydraulic_diameter_in)
    d_heated = float(heated_diameter_in)
    ru = 1.0 - d_h / d_heated
    g_ratio = float(mass_flux_lbm_hr_ft2) / 1.0e6
    p = float(pressure_psia)
    x = float(quality)
    return 1.0 - ru * (
        13.76
        - 1.372 * math.exp(1.78 * x)
        - 4.732 * (g_ratio ** -0.0535)
        - 0.0619 * ((p / 1000.0) ** 0.14)
        - 8.509 * (d_heated ** 0.107)
    )


def tong_f_factor(
    *,
    axial_centres_m: Sequence[float],
    zone_bounds_m: Sequence[tuple[float, float]],
    heat_flux_W_m2: Sequence[float],
    current_index: int,
    onb_index: int,
    quality: float,
    mass_flux_lbm_hr_ft2: float,
) -> float:
    """Tong F-factor by the CTF semi-analytical sum, Eqs. (548)-(549)."""
    if current_index < onb_index:
        return 1.0
    g = float(mass_flux_lbm_hr_ft2)
    x = float(quality)
    c_per_in = 0.15 * ((1.0 - x) ** 4.31) / ((g / 1.0e6) ** 0.478)
    c_per_ft = c_per_in * 12.0
    z_l_ft = float(axial_centres_m[current_index]) / _FT_M
    q_l = float(heat_flux_W_m2[current_index])
    if q_l <= 0.0:
        return 1.0
    total = 0.0
    for j in range(onb_index, current_index + 1):
        z_top_ft = float(zone_bounds_m[j][1]) / _FT_M
        z_bot_ft = float(zone_bounds_m[j][0]) / _FT_M
        total += float(heat_flux_W_m2[j]) * (
            math.exp(-c_per_ft * (z_l_ft - z_top_ft)) - math.exp(-c_per_ft * (z_l_ft - z_bot_ft))
        )
    denom = q_l * (1.0 - math.exp(-c_per_ft * z_l_ft))
    if denom == 0.0:
        return 1.0
    return total / denom


def w3_chf(
    *,
    coolant_id: str,
    pressure_Pa: float,
    mass_flux_kg_m2_s: float,
    quality: float,
    heated_diameter_m: float,
    hydraulic_diameter_m: float,
    heated_length_m: float,
    inlet_enthalpy_J_kg: float,
    apply_cold_wall: bool = True,
    tong_f: float = 1.0,
) -> ChfResult:
    """W-3 PWR cross-check. Outside the cited range the result is not applicable."""
    if coolant_id != "H2O":
        return ChfResult(
            method=W3_ID,
            chf_W_m2=None,
            lut_chf_kW_m2=None,
            applicable=False,
            out_of_validity_range=True,
            flags=(ValidityFlag(W3_ID, "coolant_id", 0.0, "H2O"),),
            notes=("W-3 cross-check is not applicable: approved for H2O only",),
            usable_for_final_margins=False,
            details={"coolant_id": coolant_id},
        )
    p_psia = _psia(_pos("pressure_Pa", pressure_Pa))
    g_us = _g_lbm_hr_ft2(_finite("mass_flux_kg_m2_s", mass_flux_kg_m2_s))
    x = _finite("quality", quality)
    d_heated_in = _inch(_pos("heated_diameter_m", heated_diameter_m))
    d_h_in = _inch(_pos("hydraulic_diameter_m", hydraulic_diameter_m))
    l_in = _inch(_pos("heated_length_m", heated_length_m))
    flags: list[ValidityFlag] = []
    for flag in (
        _flag_range(W3_ID, "pressure_psia", p_psia, *W3_P_PSIA),
        _flag_range(W3_ID, "G_over_1e6_lbm_hr_ft2", g_us / 1.0e6, *W3_G_OVER_1E6),
        _flag_range(W3_ID, "D_heated_in", d_heated_in, *W3_D_IN),
        _flag_range(W3_ID, "quality", x, *W3_X),
        _flag_range(W3_ID, "heated_length_in", l_in, *W3_L_IN),
    ):
        if flag is not None:
            flags.append(flag)
    details = {
        "pressure_psia": p_psia,
        "mass_flux_lbm_hr_ft2": g_us,
        "heated_diameter_in": d_heated_in,
        "hydraulic_diameter_in": d_h_in,
        "heated_length_in": l_in,
        "tong_f": float(tong_f),
    }
    if flags:
        return ChfResult(
            method=W3_ID,
            chf_W_m2=None,
            lut_chf_kW_m2=None,
            applicable=False,
            out_of_validity_range=True,
            flags=tuple(flags),
            notes=("W-3 cross-check reported as not applicable outside its range",),
            usable_for_final_margins=False,
            details=details,
        )
    sat = saturation_properties("H2O", pressure_Pa)
    h_f = sat.value("h_f")
    if h_f is None:
        raise ChfUnavailableError("W-3 requires saturated-liquid enthalpy")
    q_u = w3_uniform_chf_btu_hr_ft2(
        pressure_psia=p_psia,
        mass_flux_lbm_hr_ft2=g_us,
        quality=x,
        heated_diameter_in=d_heated_in,
        h_f_btu_lbm=_h_btu_lbm(h_f),
        h_in_btu_lbm=_h_btu_lbm(inlet_enthalpy_J_kg),
    )
    cold = 1.0
    if apply_cold_wall:
        cold = w3_cold_wall_factor(
            hydraulic_diameter_in=d_h_in,
            heated_diameter_in=d_heated_in,
            quality=x,
            mass_flux_lbm_hr_ft2=g_us,
            pressure_psia=p_psia,
        )
    f_factor = float(tong_f)
    if f_factor <= 0.0:
        raise ChfInputError("Tong F-factor must be positive")
    q_W = _q_btu_hr_ft2_to_W_m2(q_u * cold / f_factor)
    details["q_uniform_btu_hr_ft2"] = q_u
    details["cold_wall_factor"] = cold
    return ChfResult(
        method=W3_ID,
        chf_W_m2=q_W,
        lut_chf_kW_m2=None,
        applicable=True,
        out_of_validity_range=False,
        flags=(),
        notes=(),
        usable_for_final_margins=True,
        details=details,
    )


def dnbr(chf_W_m2: float | None, heat_flux_W_m2: float) -> float | None:
    """DNBR = q''_CHF / q''_local. Undefined when heat flux is not positive."""
    if chf_W_m2 is None:
        return None
    q = float(heat_flux_W_m2)
    if q <= 0.0:
        return None
    return float(chf_W_m2) / q


# Built-in cited limits. Free numeric entry is rejected by select_thermal_limit.
BUILTIN_LIMITS: dict[str, dict[str, Any]] = {
    "LIMIT-DNBR-DEFAULT": {
        "metric": "DNBR",
        "limit": 1.30,
        "warning_below": 1.50,
        "warning_level_tag": "Rev 5 engineering warning level",
        "citation": (
            "Tong (1967) W-3 95/95 limit; NRC NUREG-0800 Standard Review Plan Section 4.4 "
            "Rev. 1 (July 1981), page 4.4-2, typical minimum DNBR 1.30 using W-3; "
            "Reactor Sim v2 Rev 5 Section 2.6 (1.50 warning level)"
        ),
        "citation_status": "cited",
    },
    "LIMIT-MCPR-DEFAULT": {
        "metric": "MCPR",
        "limit": 1.20,
        "warning_below": 1.30,
        "warning_level_tag": "Rev 5 engineering warning level",
        "citation": (
            "Rev 5 default: Reactor Sim v2 Rev 5 Section 2.6 MCPR >= 1.20 with warning "
            "below 1.30. These numerals are Rev 5 defaults, not a retrieved plant "
            "technical-specification operating limit. The cited GE BWR/4 two-loop safety "
            "limit MCPR >= 1.07 is LIMIT-MCPR-GE-BWR4-SL-TWO-LOOP and is kept separate."
        ),
        "citation_status": "rev5_default",
    },
    "LIMIT-MCPR-GE-BWR4-SL-TWO-LOOP": {
        "metric": "MCPR",
        "limit": 1.07,
        "warning_below": None,
        "warning_level_tag": None,
        "citation": (
            "NUREG-1433 Vol. 1 Rev. 4, Standard Technical Specifications General Electric "
            "BWR/4 Plants, SL 2.1.1.2: MCPR >= 1.07 for two recirculation loop operation"
        ),
        "citation_status": "cited",
    },
}


def select_thermal_limit(selection: Any) -> dict[str, Any]:
    """Select a built-in cited limit. Free numeric entry is rejected."""
    if isinstance(selection, (int, float)) and not isinstance(selection, bool):
        raise LimitSelectionError(
            "free numeric thermal-limit entry is rejected; select a built-in cited limit identifier"
        )
    if not isinstance(selection, str) or selection not in BUILTIN_LIMITS:
        raise LimitSelectionError(
            f"unknown thermal-limit identifier {selection!r}; "
            f"built-in identifiers: {sorted(BUILTIN_LIMITS)}"
        )
    record = dict(BUILTIN_LIMITS[selection])
    record["limit_id"] = selection
    return record


def evaluate_limit_status(value: float | None, limit_record: Mapping[str, Any]) -> dict[str, Any]:
    """Compare MDNBR or MCPR with a selected built-in limit."""
    limit = float(limit_record["limit"])
    warning = limit_record.get("warning_below")
    if value is None:
        return {
            "value": None,
            "limit": limit,
            "meets_limit": False,
            "warning": False,
            "status": "unavailable",
        }
    meets = float(value) >= limit
    warn = warning is not None and float(value) < float(warning)
    if not meets:
        status = "below_limit"
    elif warn:
        status = "warning"
    else:
        status = "within_limit"
    return {
        "value": float(value),
        "limit": limit,
        "warning_below": warning,
        "meets_limit": meets,
        "warning": warn,
        "status": status,
    }


@dataclass(frozen=True)
class PinDnbrResult:
    channel_id: str
    zones: tuple[dict[str, Any], ...]
    mdnbr: float | None
    mdnbr_axial_zone: int | None
    w3_mdnbr: float | None
    flags: tuple[ValidityFlag, ...]
    notes: tuple[str, ...]
    usable_for_final_margins: bool
    details: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "channel_id": self.channel_id,
            "zones": list(self.zones),
            "mdnbr": self.mdnbr,
            "mdnbr_axial_zone": self.mdnbr_axial_zone,
            "w3_mdnbr": self.w3_mdnbr,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "details": dict(self.details),
        }


def _zone_quality_profile(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    *,
    coolant_id: str,
    mass_flow_kg_s: float,
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    power_scale: float = 1.0,
) -> tuple[list[dict[str, Any]], float, list[ValidityFlag], list[str], bool]:
    cells = sorted(
        (c for c in mesh.cells if c.channel_id == channel_id), key=lambda c: c.axial_zone
    )
    if not cells:
        raise KeyError(f"channel_id {channel_id!r} has no cells in the TH mesh")
    lookup = power.cell_lookup()
    inlet = evaluate_coolant_state(coolant_id, inlet_temperature_K, inlet_pressure_Pa)
    if inlet.h is None:
        raise ChfInputError(f"inlet enthalpy undefined for {coolant_id}")
    sat = saturation_properties(coolant_id, inlet_pressure_Pa)
    h_f = sat.value("h_f")
    h_fg = sat.value("h_fg")
    if h_f is None or h_fg is None:
        raise ChfUnavailableError("saturation enthalpy required for equilibrium quality")
    flags = list(inlet.flags)
    notes: list[str] = []
    usable = bool(power.usable_for_final_margins and inlet.usable_for_final_margins)
    h_cursor = inlet.h
    zones: list[dict[str, Any]] = []
    for cell in cells:
        mapped = lookup.get((channel_id, cell.axial_zone))
        if mapped is None:
            raise KeyError(
                f"mapped power missing for ({channel_id!r}, axial_zone={cell.axial_zone})"
            )
        q_W = mapped.Q_W * power_scale
        h_in = h_cursor
        h_out = h_in + q_W / mass_flow_kg_s
        h_mid = 0.5 * (h_in + h_out)
        h_cursor = h_out
        q_flux = q_W / cell.heated_area_m2 if cell.heated_area_m2 > 0.0 else 0.0
        x_eq = equilibrium_quality(h_mid, h_f, h_fg)
        zones.append(
            {
                "axial_zone": cell.axial_zone,
                "z_bottom_m": cell.z_bottom_cm / 100.0,
                "z_top_m": cell.z_top_cm / 100.0,
                "dz_m": cell.dz_m,
                "Q_W": q_W,
                "heat_flux_W_m2": q_flux,
                "h_mid_J_kg": h_mid,
                "equilibrium_quality": x_eq,
                "heated_length_m": cell.z_top_cm / 100.0 - cells[0].z_bottom_cm / 100.0,
            }
        )
    return zones, float(inlet.h), flags, notes, usable


def _boiling_length_average(zones: Sequence[Mapping[str, Any]], index: int) -> float | None:
    start = None
    for i, zone in enumerate(zones):
        if zone["equilibrium_quality"] >= 0.0:
            start = i
            break
    if start is None or index < start:
        return None
    length = 0.0
    integral = 0.0
    for zone in zones[start : index + 1]:
        length += float(zone["dz_m"])
        integral += float(zone["heat_flux_W_m2"]) * float(zone["dz_m"])
    if length <= 0.0:
        return None
    return integral / length


def evaluate_pin_dnbr(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    *,
    coolant_id: str,
    mass_flow_kg_s: float,
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    flow_orientation: str = FLOW_VERTICAL_UP,
    reactor_type: str | None = None,
    spacer_loss_coefficient: float | None = None,
    spacer_elevations_m: Sequence[float] | None = None,
    apply_k5: bool = True,
    power_scale: float = 1.0,
) -> PinDnbrResult:
    """DNBR(z) and MDNBR on one pin, with W-3 reported as the PWR cross-check."""
    m_dot = _pos("mass_flow_kg_s", mass_flow_kg_s)
    zones, h_in, flags, notes, usable = _zone_quality_profile(
        mesh,
        power,
        channel_id,
        coolant_id=coolant_id,
        mass_flow_kg_s=m_dot,
        inlet_temperature_K=inlet_temperature_K,
        inlet_pressure_Pa=inlet_pressure_Pa,
        power_scale=power_scale,
    )
    geo = channel_geometry_from_mesh(mesh, channel_id)
    d_h = float(geo["hydraulic_diameter_m"])
    d_rod = geo["rod_outer_diameter_m"]
    pitch = None
    if geo["pitch_over_diameter"] is not None and d_rod:
        pitch = float(geo["pitch_over_diameter"]) * float(d_rod)
    cells = sorted(
        (c for c in mesh.cells if c.channel_id == channel_id), key=lambda c: c.axial_zone
    )
    heated_perimeter = cells[0].heated_perimeter_m
    d_heated = 4.0 * cells[0].flow_area_m2 / heated_perimeter if heated_perimeter > 0.0 else d_h
    g = m_dot / cells[0].flow_area_m2
    apply_k2 = pitch is not None and d_rod is not None
    if reactor_type in ("RBMK", "RBMK-1000"):
        notes.append(
            "RBMK: MCPR is the primary dryout metric; local DNBR is secondary with K2 and K3"
        )
    # Tong F uses distance from the channel inlet. The M4-T03 mesh stores z
    # relative to the core midplane, so the inlet offset is subtracted here.
    z_inlet = float(zones[0]["z_bottom_m"])
    axial_centres = [0.5 * (z["z_bottom_m"] + z["z_top_m"]) - z_inlet for z in zones]
    zone_bounds = [(z["z_bottom_m"] - z_inlet, z["z_top_m"] - z_inlet) for z in zones]
    heat_fluxes = [float(z["heat_flux_W_m2"]) for z in zones]
    onb_index = next(
        (i for i, z in enumerate(zones) if float(z["equilibrium_quality"]) >= 0.0),
        None,
    )
    if onb_index is None:
        notes.append(
            "Tong F-factor set to 1: no zone has equilibrium quality >= 0; "
            "wall-temperature ONB is not evaluated in this ticket; "
            "Tong ONB location is approximated by the first zone with equilibrium quality >= 0"
        )
    else:
        notes.append(
            "Tong F-factor integration starts at the first zone with equilibrium quality >= 0; "
            "Bergles-Rohsenow ONB needs wall temperature and is not coupled here"
        )
    g_us = _g_lbm_hr_ft2(g)
    zone_rows: list[dict[str, Any]] = []
    mdnbr = None
    mdnbr_zone = None
    w3_mdnbr = None
    for i, zone in enumerate(zones):
        l_sp = None
        if spacer_elevations_m:
            upstream = [z for z in spacer_elevations_m if z <= zone["z_top_m"]]
            if upstream:
                l_sp = zone["z_top_m"] - max(upstream)
        q_bla = _boiling_length_average(zones, i) if apply_k5 else None
        lut = groeneveld_chf(
            coolant_id=coolant_id,
            pressure_Pa=inlet_pressure_Pa,
            mass_flux_kg_m2_s=g,
            quality=float(zone["equilibrium_quality"]),
            hydraulic_diameter_m=d_h,
            heated_length_m=float(zone["heated_length_m"]),
            pitch_m=pitch if apply_k2 else None,
            rod_diameter_m=float(d_rod) if apply_k2 and d_rod else None,
            spacer_loss_coefficient=spacer_loss_coefficient if l_sp is not None else None,
            distance_from_spacer_m=l_sp,
            q_local_W_m2=float(zone["heat_flux_W_m2"]),
            q_bla_W_m2=q_bla,
            flow_orientation=flow_orientation,
            apply_k5=apply_k5 and q_bla is not None,
        )
        flags.extend(f for f in lut.flags if f not in flags)
        notes.extend(n for n in lut.notes if n not in notes)
        if not lut.usable_for_final_margins:
            usable = False
        ratio = dnbr(lut.chf_W_m2, float(zone["heat_flux_W_m2"]))
        quality = float(zone["equilibrium_quality"])
        if onb_index is None or quality >= 1.0:
            f_tong = 1.0
        else:
            f_tong = tong_f_factor(
                axial_centres_m=axial_centres,
                zone_bounds_m=zone_bounds,
                heat_flux_W_m2=heat_fluxes,
                current_index=i,
                onb_index=onb_index,
                quality=quality,
                mass_flux_lbm_hr_ft2=g_us,
            )
            if f_tong <= 0.0:
                f_tong = 1.0
                notes.append(
                    "Tong F-factor evaluated non-positive; W-3 uses F = 1 and is a cross-check only"
                )
        w3 = w3_chf(
            coolant_id=coolant_id,
            pressure_Pa=inlet_pressure_Pa,
            mass_flux_kg_m2_s=g,
            quality=float(zone["equilibrium_quality"]),
            heated_diameter_m=d_heated,
            hydraulic_diameter_m=d_h,
            heated_length_m=float(zone["heated_length_m"]),
            inlet_enthalpy_J_kg=h_in,
            tong_f=f_tong,
        )
        w3_ratio = dnbr(w3.chf_W_m2, float(zone["heat_flux_W_m2"])) if w3.applicable else None
        if ratio is not None and (mdnbr is None or ratio < mdnbr):
            mdnbr = ratio
            mdnbr_zone = int(zone["axial_zone"])
        if w3_ratio is not None and (w3_mdnbr is None or w3_ratio < w3_mdnbr):
            w3_mdnbr = w3_ratio
        zone_rows.append(
            {
                **zone,
                "groeneveld": lut.as_dict(),
                "dnbr": ratio,
                "w3": w3.as_dict(),
                "w3_dnbr": w3_ratio,
                "w3_applicable": w3.applicable,
            }
        )
    return PinDnbrResult(
        channel_id=channel_id,
        zones=tuple(zone_rows),
        mdnbr=mdnbr,
        mdnbr_axial_zone=mdnbr_zone,
        w3_mdnbr=w3_mdnbr,
        flags=tuple(flags),
        notes=tuple(notes),
        usable_for_final_margins=usable and mdnbr is not None,
        details={
            "mass_flux_kg_m2_s": g,
            "hydraulic_diameter_m": d_h,
            "heated_diameter_m": d_heated,
            "reactor_type": reactor_type,
        },
    )


def evaluate_core_dnbr(
    mesh: THMesh,
    power: MappedPowerField,
    *,
    coolant_id: str,
    mass_flow_by_channel: Mapping[str, float],
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    flow_orientation: str = FLOW_VERTICAL_UP,
    reactor_type: str | None = None,
    spacer_loss_coefficient: float | None = None,
    spacer_elevations_m: Sequence[float] | None = None,
) -> dict[str, Any]:
    """DNBR(z) and MDNBR on every pin."""
    pins = []
    mdnbr = None
    mdnbr_pin = None
    flags: list[ValidityFlag] = []
    notes: list[str] = []
    usable = True
    for column in mesh.columns:
        if column.channel_id not in mass_flow_by_channel:
            raise ChfInputError(f"mass flow missing for channel {column.channel_id}")
        pin = evaluate_pin_dnbr(
            mesh,
            power,
            column.channel_id,
            coolant_id=coolant_id,
            mass_flow_kg_s=mass_flow_by_channel[column.channel_id],
            inlet_temperature_K=inlet_temperature_K,
            inlet_pressure_Pa=inlet_pressure_Pa,
            flow_orientation=flow_orientation,
            reactor_type=reactor_type,
            spacer_loss_coefficient=spacer_loss_coefficient,
            spacer_elevations_m=spacer_elevations_m,
        )
        pins.append(pin)
        flags.extend(f for f in pin.flags if f not in flags)
        notes.extend(n for n in pin.notes if n not in notes)
        if not pin.usable_for_final_margins:
            usable = False
        if pin.mdnbr is not None and (mdnbr is None or pin.mdnbr < mdnbr):
            mdnbr = pin.mdnbr
            mdnbr_pin = pin.channel_id
    return {
        "pins": [p.as_dict() for p in pins],
        "mdnbr": mdnbr,
        "mdnbr_channel_id": mdnbr_pin,
        "flags": [f.as_dict() for f in flags],
        "notes": notes,
        "usable_for_final_margins": usable and mdnbr is not None,
    }


def channel_cpr(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    *,
    coolant_id: str,
    mass_flow_kg_s: float,
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    cpr_tolerance: float,
    cpr_max_iterations: int,
    cpr_scale_max: float,
    flow_orientation: str = FLOW_VERTICAL_UP,
    reactor_type: str | None = None,
    spacer_loss_coefficient: float | None = None,
    spacer_elevations_m: Sequence[float] | None = None,
) -> dict[str, Any]:
    """Channel CPR by increasing channel power at fixed inlet until min DNBR = 1."""
    tol = _pos("cpr_tolerance", cpr_tolerance)
    n_max = int(cpr_max_iterations)
    if n_max <= 0:
        raise ChfInputError("cpr_max_iterations must be a positive integer")
    scale_max = _pos("cpr_scale_max", cpr_scale_max)
    if scale_max <= 1.0:
        raise ChfInputError("cpr_scale_max must be greater than 1")

    def min_dnbr(scale: float) -> float | None:
        pin = evaluate_pin_dnbr(
            mesh,
            power,
            channel_id,
            coolant_id=coolant_id,
            mass_flow_kg_s=mass_flow_kg_s,
            inlet_temperature_K=inlet_temperature_K,
            inlet_pressure_Pa=inlet_pressure_Pa,
            flow_orientation=flow_orientation,
            reactor_type=reactor_type,
            spacer_loss_coefficient=spacer_loss_coefficient,
            spacer_elevations_m=spacer_elevations_m,
            power_scale=scale,
        )
        return pin.mdnbr

    lo = 1.0e-6
    hi = scale_max
    dnbr_lo = min_dnbr(lo)
    dnbr_hi = min_dnbr(hi)
    notes: list[str] = []
    if dnbr_lo is None or dnbr_hi is None:
        return {
            "channel_id": channel_id,
            "cpr": None,
            "iterations": 0,
            "notes": ["CPR refused because MDNBR is unavailable at a search bound"],
            "usable_for_final_margins": False,
        }
    if dnbr_lo < 1.0:
        return {
            "channel_id": channel_id,
            "cpr": None,
            "iterations": 0,
            "notes": ["CPR refused: MDNBR remains below 1 at the lower power-scale bound"],
            "usable_for_final_margins": False,
        }
    if dnbr_hi > 1.0:
        return {
            "channel_id": channel_id,
            "cpr": None,
            "iterations": 0,
            "notes": ["CPR not reached within cpr_scale_max"],
            "usable_for_final_margins": False,
        }
    scale = hi
    iterations = 0
    for iterations in range(1, n_max + 1):
        scale = 0.5 * (lo + hi)
        value = min_dnbr(scale)
        if value is None:
            return {
                "channel_id": channel_id,
                "cpr": None,
                "iterations": iterations,
                "notes": ["CPR search encountered an unavailable MDNBR"],
                "usable_for_final_margins": False,
            }
        if abs(value - 1.0) <= tol:
            break
        if value > 1.0:
            lo = scale
        else:
            hi = scale
    else:
        notes.append("CPR iteration cap reached")
    return {
        "channel_id": channel_id,
        "cpr": scale,
        "iterations": iterations,
        "min_dnbr_at_cpr": min_dnbr(scale),
        "notes": notes,
        "usable_for_final_margins": not notes,
    }


def core_mcpr(
    mesh: THMesh,
    power: MappedPowerField,
    *,
    coolant_id: str,
    mass_flow_by_channel: Mapping[str, float],
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    reactor_type: str,
    cpr_tolerance: float,
    cpr_max_iterations: int,
    cpr_scale_max: float,
    flow_orientation: str = FLOW_VERTICAL_UP,
    spacer_loss_coefficient: float | None = None,
    spacer_elevations_m: Sequence[float] | None = None,
) -> dict[str, Any]:
    """MCPR = minimum channel CPR. Required for BWR-type conditions."""
    if reactor_type not in BWR_TYPES:
        raise ChfInputError(
            f"MCPR is computed for BWR-type conditions {sorted(BWR_TYPES)}, got {reactor_type!r}"
        )
    channels = []
    mcpr = None
    mcpr_id = None
    usable = True
    notes: list[str] = []
    if reactor_type in ("RBMK", "RBMK-1000"):
        notes.append("RBMK-1000: MCPR is the primary dryout metric")
    for column in mesh.columns:
        result = channel_cpr(
            mesh,
            power,
            column.channel_id,
            coolant_id=coolant_id,
            mass_flow_kg_s=mass_flow_by_channel[column.channel_id],
            inlet_temperature_K=inlet_temperature_K,
            inlet_pressure_Pa=inlet_pressure_Pa,
            cpr_tolerance=cpr_tolerance,
            cpr_max_iterations=cpr_max_iterations,
            cpr_scale_max=cpr_scale_max,
            flow_orientation=flow_orientation,
            reactor_type=reactor_type,
            spacer_loss_coefficient=spacer_loss_coefficient,
            spacer_elevations_m=spacer_elevations_m,
        )
        channels.append(result)
        if not result["usable_for_final_margins"]:
            usable = False
        if result["cpr"] is not None and (mcpr is None or result["cpr"] < mcpr):
            mcpr = result["cpr"]
            mcpr_id = column.channel_id
    return {
        "reactor_type": reactor_type,
        "channels": channels,
        "mcpr": mcpr,
        "mcpr_channel_id": mcpr_id,
        "primary_metric": "MCPR",
        "notes": notes,
        "usable_for_final_margins": usable and mcpr is not None,
    }
