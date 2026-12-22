"""Cited thermophysical correlation registry for catalog model IDs (M4-T02).

Every ``thermal_conductivity_model``, ``specific_heat_model`` and ``viscosity_model``
ID referenced by ``data/materials/**/*.json`` resolves here to a cited function with
its cited validity range, or, where the cited source coefficients could not be
verified from an available authoritative source, to an explicit
``source_coefficients_unavailable`` record that blocks evaluation instead of
substituting invented constants.

Out-of-range rule (approved M4 proposal Section 1, recorded in
docs/M4_Correlation_Approval_Record.md): a point outside a cited validity range is
never silently extrapolated. The evaluation returns the value computed by the cited
expression at the requested point together with an explicit
``out_of_validity_range`` flag naming the correlation, the variable, its value and
the cited range, and ``usable_for_final_margins`` is False. If the cited expression
cannot be evaluated at the requested point, ``value`` is None and the evaluation
stays flagged.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

OUT_OF_VALIDITY_RANGE = "out_of_validity_range"
SOURCE_COEFFICIENTS_UNAVAILABLE = "source_coefficients_unavailable"

PROPERTY_KINDS = (
    "thermal_conductivity_model",
    "specific_heat_model",
    "viscosity_model",
)

# Cited molar masses used only to convert cited molar heat capacities to the
# catalog unit J/(kg*K).
UO2_MOLAR_MASS_G_MOL = 270.0277  # IAEA-TECDOC-1496 Section 6.1.1.10 (molecular weight of UO2)
UN_MOLAR_MASS_G_MOL = 252.04  # U 238.03 + N 14.007 (standard atomic weights)
HF_ATOMIC_MASS_G_MOL = 178.4  # IAEA thermophysical tutorial (IAEA 2008) Table 5.1
YH2_MOLAR_MASS_G_MOL = 90.922  # Shivprasad et al. (2020): Vm 2.17e-5 m3/mol at 4.19 g/cm3

CAL_TO_J = 4.184  # thermochemical calorie, unit conversion


@dataclass(frozen=True)
class ValidityFlag:
    """Explicit out_of_validity_range flag."""

    correlation: str
    variable: str
    value: float
    valid_range: tuple[float, float] | str
    flag: str = OUT_OF_VALIDITY_RANGE

    def as_dict(self) -> dict[str, Any]:
        return {
            "flag": self.flag,
            "correlation": self.correlation,
            "variable": self.variable,
            "value": self.value,
            "valid_range": list(self.valid_range)
            if isinstance(self.valid_range, tuple)
            else self.valid_range,
        }


@dataclass(frozen=True)
class PropertyEvaluation:
    """Result of one registry evaluation."""

    model_id: str
    property_kind: str
    value: float | None
    unit: str
    temp_K: float
    pressure_MPa: float | None
    out_of_validity_range: bool
    flags: tuple[ValidityFlag, ...]
    usable_for_final_margins: bool
    citation: str
    source_page_or_table: str
    status: str = "evaluated"
    notes: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ThermophysicalModel:
    """One registered catalog thermophysical model ID."""

    model_id: str
    property_kind: str
    unit: str
    citation: str
    source_page_or_table: str
    valid_temp_range_K: tuple[float, float] | None
    valid_pressure_range_MPa: tuple[float, float] | None
    evaluator: Callable[..., float] | None
    pressure_dependent: bool = False
    formula: str = ""
    unavailable_reason: str = ""
    extra_ranges: Mapping[str, tuple[float, float]] = field(default_factory=dict)

    @property
    def implemented(self) -> bool:
        return self.evaluator is not None


def _lin_interp(points: Sequence[tuple[float, float]], x: float) -> float:
    """Piecewise linear interpolation inside a cited table (no extrapolation)."""
    if x < points[0][0] or x > points[-1][0]:
        raise ValueError("requested point is outside the cited table; no extrapolation")
    for (x0, y0), (x1, y1) in itertools.pairwise(points):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    raise ValueError("interpolation interval not found")


# --------------------------------------------------------------------------------------
# Uranium dioxide (IAEA-TECDOC-1496)
# --------------------------------------------------------------------------------------
def _uo2_cp(temp_K: float, **_: Any) -> float:
    """IAEA-TECDOC-1496 Eq. (2), Section 6.1.1.1, J/(mol*K), converted to J/(kg*K)."""
    theta = 548.68
    x = theta / temp_K
    ex = math.exp(x)
    cp_mol = 81.613 * x**2 * ex / (ex - 1.0) ** 2 + 2.0 * 2.285e-3 * temp_K
    cp_mol += 2.360e7 * 18531.7 * math.exp(-18531.7 / temp_K) / temp_K**2
    return cp_mol / (UO2_MOLAR_MASS_G_MOL / 1000.0)


def _uo2_k(
    temp_K: float,
    *,
    burnup_MWd_kgU: float = 0.0,
    porosity: float = 0.05,
    irradiated: bool = False,
    **_: Any,
) -> float:
    """IAEA-TECDOC-1496 6.1.1.7 (Fink 2000) and 6.1.2 (Lucuta), same expression as the M2 function."""
    t = temp_K / 1000.0
    k_95 = 100.0 / (7.5408 + 17.692 * t + 3.6142 * t**2) + (6400.0 / (t**2.5)) * math.exp(
        -16.35 / t
    )
    f_p = (1.0 - porosity) / (1.0 + 0.5 * porosity)
    f_p_ref = (1.0 - 0.05) / (1.0 + 0.5 * 0.05)
    k_fresh = k_95 * (f_p / f_p_ref)
    if not irradiated or burnup_MWd_kgU == 0.0:
        return k_fresh
    beta = burnup_MWd_kgU / 9.377
    a = 1.09 / (beta**3.265) + 0.0643 * math.sqrt(temp_K) / math.sqrt(beta)
    fd = a * math.atan(1.0 / a)
    fp = 1.0 + (0.019 * beta) / (
        (3.0 - 0.019 * beta) * (1.0 + math.exp(-(temp_K - 1200.0) / 100.0))
    )
    fr = 1.0 - 0.2 / (1.0 + math.exp((temp_K - 900.0) / 80.0))
    return k_fresh * fd * fp * fr


# --------------------------------------------------------------------------------------
# Zircaloy (IAEA-TECDOC-1496 Section 6.2.1)
# --------------------------------------------------------------------------------------
def _zircaloy_k(temp_K: float, **_: Any) -> float:
    return 12.767 - 5.4348e-4 * temp_K + 8.9818e-6 * temp_K**2


def _zircaloy_cp(temp_K: float, **_: Any) -> float:
    gauss = 1058.4 * math.exp(-((temp_K - 1213.8) ** 2) / 719.61)
    alpha = 255.66 + 0.1024 * temp_K
    beta = 597.1 - 0.4088 * temp_K + 1.565e-4 * temp_K**2
    if temp_K < 1100.0:
        return alpha
    if temp_K <= 1214.0:
        return alpha + gauss
    if temp_K <= 1320.0:
        return beta + gauss
    return beta


# --------------------------------------------------------------------------------------
# Stainless steels
# --------------------------------------------------------------------------------------
def _ss316_k(temp_K: float, **_: Any) -> float:
    """IAEA thermophysical tutorial (2008) Eq. (6.27)."""
    return 9.248 + 0.01571 * temp_K


def _ss316_cp(temp_K: float, **_: Any) -> float:
    """IAEA thermophysical tutorial (2008) Eq. (6.26)."""
    return 462.0 + 0.134 * temp_K


def _ss304_k(temp_K: float, **_: Any) -> float:
    """MATPRO (NUREG/CR-6150 Vol. 4 Rev. 2) 304 SS conductivity, solid, 300-1671 K."""
    return 7.58 + 0.0189 * temp_K


def _ss304_cp(temp_K: float, **_: Any) -> float:
    """MATPRO 304 SS specific heat: polynomial for 300-1558 K, 558.228 above 1558 K."""
    if temp_K <= 1558.0:
        return 326.0 + 0.298 * temp_K - 9.56e-5 * temp_K**2
    return 558.228


# --------------------------------------------------------------------------------------
# HT9 (Leibowitz and Blomquist 1988)
# --------------------------------------------------------------------------------------
def _ht9_k(temp_K: float, **_: Any) -> float:
    if temp_K <= 1027.0:
        return 17.622 + 2.428e-2 * temp_K - 1.696e-5 * temp_K**2
    return 12.027 + 1.218e-2 * temp_K


# --------------------------------------------------------------------------------------
# Absorbers (MATPRO NUREG/CR-6150 Vol. 4 Rev. 2)
# --------------------------------------------------------------------------------------
_AG_IN_CD_CP_CONSTANTS = (  # weight fraction, a, b, d for Cpm = a + b*1e-3*T + d*1e5/T**2
    (0.808, 21.3, 4.27, 1.51),
    (0.143, 24.3, 10.5, 0.0),
    (0.049, 22.2, 12.3, 0.0),
)
_AG_IN_CD_ALLOY_KG_PER_MOL = 0.109


def _ag_in_cd_cp(temp_K: float, **_: Any) -> float:
    t = min(temp_K, 1073.0)  # MATPRO: above 1073 K Cp equals its value at 1073 K
    total = 0.0
    for frac, a, b, d in _AG_IN_CD_CP_CONSTANTS:
        total += frac * (a + b * 1.0e-3 * t + d * 1.0e5 / t**2)
    return total / _AG_IN_CD_ALLOY_KG_PER_MOL


def _ag_in_cd_k(temp_K: float, **_: Any) -> float:
    if temp_K < 1073.0:
        return 2.805e1 + temp_K * (1.101e-1 - 4.436e-5 * temp_K)
    if temp_K < 1123.0:
        return 1.119736e3 - 0.954592 * temp_K
    return 47.730


def _b4c_k(temp_K: float, **_: Any) -> float:
    if temp_K < 1700.0:
        return 1.0 / (1.79e-2 + 4.98e-5 * temp_K)
    return 9.750390


def _b4c_cp(temp_K: float, **_: Any) -> float:
    if temp_K < 2700.0:
        return 563.0 + temp_K * (1.54 - temp_K * 2.94e-4)
    return 2577.740


_CADMIUM_K_TABLE = (
    (273.15, 97.5),
    (293.15, 97.0),
    (303.15, 96.8),
    (333.15, 96.2),
    (373.15, 95.3),
    (403.15, 94.7),
    (433.15, 94.2),
    (473.15, 92.9),
    (503.15, 91.9),
    (533.15, 90.8),
    (573.15, 88.9),
    (594.0, 87.9),
)


def _cadmium_k(temp_K: float, **_: Any) -> float:
    return _lin_interp(_CADMIUM_K_TABLE, temp_K)


def _hafnium_cp(temp_K: float, **_: Any) -> float:
    cp_mol = 23.1945 + 7.917e-3 * temp_K - 7.596e-8 * temp_K**2
    return cp_mol / (HF_ATOMIC_MASS_G_MOL / 1000.0)


# --------------------------------------------------------------------------------------
# Moderators and reflectors
# --------------------------------------------------------------------------------------
def _be_k(temp_K: float, **_: Any) -> float:
    return 202.5 - 0.1723 * temp_K + 5.467e-5 * temp_K**2


def _beo_cp(temp_K: float, **_: Any) -> float:
    if temp_K <= 1200.0:
        return 1000.0 * (1.455 + 0.606e-3 * temp_K - 0.544e5 / temp_K**2)
    return 1000.0 * (1.791 + 0.201e-3 * temp_K)


def _graphite_cp(temp_K: float, **_: Any) -> float:
    if temp_K <= 1273.0:
        cp_kj = (
            2.031
            + 7.8645e-5 * temp_K
            - 4.2671e5 / temp_K**2
            + 1.3203e8 / temp_K**3
            - 1.199e10 / temp_K**4
        )
    else:
        cp_kj = 1.131 + 6.62e-4 * temp_K - 9.969e-8 * temp_K**2
    return 1000.0 * cp_kj


def _zirconium_k(temp_K: float, **_: Any) -> float:
    return 8.8527 + 7.0820e-3 * temp_K + 2.5329e-6 * temp_K**2 + 2.9918e3 / temp_K


def _yh2_k(temp_K: float, **_: Any) -> float:
    return 1.0 / (6.50e-3 + 2.61e-5 * temp_K)


def _yh2_cp(temp_K: float, **_: Any) -> float:
    cp_mol = 34.44 + 4.26e-2 * temp_K - 1.32e6 / temp_K**2
    return cp_mol / (YH2_MOLAR_MASS_G_MOL / 1000.0)


# --------------------------------------------------------------------------------------
# Fuels other than UO2, and TRISO layers
# --------------------------------------------------------------------------------------
def _un_k(temp_K: float, *, porosity: float = 0.0, **_: Any) -> float:
    return 1.864 * math.exp(-2.14 * porosity) * temp_K**0.361


def _un_cp(temp_K: float, **_: Any) -> float:
    x = 365.7 / temp_K
    ex = math.exp(x)
    cp_mol = 51.14 * x**2 * ex / (ex - 1.0) ** 2 + 9.941e-3 * temp_K
    return cp_mol / (UN_MOLAR_MASS_G_MOL / 1000.0)


def _uc_k(temp_K: float, *, porosity: float = 0.0, **_: Any) -> float:
    t_c = temp_K - 273.15
    if t_c <= 700.0:
        k = 21.7 - 3.04e-3 * t_c + 3.61e-6 * t_c**2
    else:
        k = 20.2 + 1.48e-3 * t_c
    return k * (1.0 - porosity) / (1.0 + porosity)


def _sic_k(temp_K: float, **_: Any) -> float:
    """Snead model as reproduced in INL/EXT-18-44453 Rev. 1 Eq. (12.9b)."""
    return 1.0 / (-0.0003 + 1.05e-5 * temp_K)


def _sic_cp(temp_K: float, **_: Any) -> float:
    """INL/EXT-18-44453 Rev. 1 Eq. (12.9c), valid 200-2400 K."""
    return 925.65 + 0.3772 * temp_K - 7.9259e-5 * temp_K**2 - 3.1946e7 / temp_K**2


def _triso_uco_k(temp_K: float, **_: Any) -> float:
    """PARFUME kernel correlation (INL/EXT-18-44631 Section 5.2), argument in deg C."""
    t_c = temp_K - 273.15
    base = 0.0132 * math.exp(0.00188 * t_c)
    if t_c < 1650.0:
        return base + 4040.0 / (464.0 + t_c)
    return base + 1.9


def _triso_pyc_k(temp_K: float, **_: Any) -> float:
    """PARFUME IPyC/OPyC conductivity (INL/EXT-18-44631 Section 7.7): 4.0 W/(m*K)."""
    del temp_K
    return 4.0


def _uc_cp(temp_K: float, **_: Any) -> float:
    """IAEA thermophysical tutorial Eq. (2.81); printed unit J/(kg*K) is kJ/(kg*K) per Table 2.36."""
    cp_kj = 0.2397 - 5.068e-6 * temp_K + 1.7604e-8 * temp_K**2 - 3488.1 / temp_K**2
    return 1000.0 * cp_kj


def _be_cp(temp_K: float, **_: Any) -> float:
    """IAEA thermophysical tutorial Eq. (4.8) without the inverse term, which Table 4.11 shows is not used.

    Table 4.11 values match 2.1097 + 0.985e-3*T kJ/(kg*K) to the printed precision.
    """
    return 1000.0 * (2.1097 + 0.985e-3 * temp_K)


# MOX reference composition of the IAEA tutorial correlations: (U0.8Pu0.2)O2.
_MOX_PUO2_MOLAR_FRACTION = 0.2
_PUO2_MOLAR_MASS_G_MOL = 271.0  # Pu 239 + O2 32


def _puo2_cp(temp_K: float) -> float:
    """IAEA thermophysical tutorial Eq. (2.53), PuO2 specific heat, J/(kg*K)."""
    gas_r = 8.3141
    einstein = (
        347.4
        * 571.0**2
        * math.exp(571.0 / temp_K)
        / (temp_K**2 * (math.exp(571.0 / temp_K) - 1.0) ** 2)
    )
    return (
        einstein
        + 3.95e-4 * temp_K
        + 3.860e7 * 1.967e5 / (gas_r * temp_K**2) * math.exp(-1.965e5 / (gas_r * temp_K))
    )


def _mox_cp(temp_K: float, **_: Any) -> float:
    """Molar-fraction weighted UO2 (Eq. 2.20) and PuO2 (Eq. 2.53) heat capacities, (U0.8Pu0.2)O2."""
    y = _MOX_PUO2_MOLAR_FRACTION
    uo2_mol = _uo2_cp(temp_K) * UO2_MOLAR_MASS_G_MOL / 1000.0
    puo2_mol = _puo2_cp(temp_K) * _PUO2_MOLAR_MASS_G_MOL / 1000.0
    mix_mass = ((1.0 - y) * UO2_MOLAR_MASS_G_MOL + y * _PUO2_MOLAR_MASS_G_MOL) / 1000.0
    return ((1.0 - y) * uo2_mol + y * puo2_mol) / mix_mass


def _mox_k(
    temp_K: float,
    *,
    porosity: float = 0.05,
    stoichiometry_deviation: float = 0.0,
    burnup_fraction: float = 0.0,
    **_: Any,
) -> float:
    """IAEA thermophysical tutorial Eqs. (2.62)-(2.64), 500 K < T < melting.

    A = 1.528*sqrt(x + 0.00931) - 0.1055 + 0.44*u, verified against Table 2.27 at X = 0, u = 0, P = 0.05.
    """
    x = stoichiometry_deviation
    a = 1.528 * math.sqrt(x + 0.00931) - 0.1055 + 0.44 * burnup_fraction
    f_p = (1.0 / 0.864) * (1.0 - porosity) / (1.0 + 2.0 * porosity)
    return (1.0 / (a + 2.885e-4 * temp_K) + 76.38e-12 * temp_K**3) * f_p


# --------------------------------------------------------------------------------------
# Liquid metals
# --------------------------------------------------------------------------------------
def _lbe_k(temp_K: float, **_: Any) -> float:
    return 3.284 + 1.617e-2 * temp_K - 2.305e-6 * temp_K**2


def lbe_cp_J_kgK(temp_K: float) -> float:
    """OECD-NEA (2015) Eq. (2.51) LBE isobaric specific heat."""
    return 164.8 - 3.94e-2 * temp_K + 1.25e-5 * temp_K**2 - 4.56e5 / temp_K**2


def _lbe_mu(temp_K: float, **_: Any) -> float:
    return 4.94e-4 * math.exp(754.1 / temp_K)


def _lead_k(temp_K: float, **_: Any) -> float:
    return 9.2 + 0.011 * temp_K


def _lead_cp(temp_K: float, **_: Any) -> float:
    return 176.2 - 4.923e-2 * temp_K + 1.544e-5 * temp_K**2 - 1.524e6 / temp_K**2


def _lead_mu(temp_K: float, **_: Any) -> float:
    return 4.55e-4 * math.exp(1069.0 / temp_K)


def _sodium_k(temp_K: float, **_: Any) -> float:
    return 124.67 - 0.11381 * temp_K + 5.5226e-5 * temp_K**2 - 1.1842e-8 * temp_K**3


def _sodium_cp(temp_K: float, **_: Any) -> float:
    cp_kj = 1.6582 - 2.0 * 4.2395e-4 * temp_K + 3.0 * 1.4847e-7 * temp_K**2 - 2992.6 / temp_K**2
    return 1000.0 * cp_kj


def _sodium_mu(temp_K: float, **_: Any) -> float:
    return math.exp(-6.4406 - 0.3958 * math.log(temp_K) + 556.835 / temp_K)


def _nak78_density_g_cm3(temp_K: float) -> float:
    # Same expression as density.CORRELATION_REGISTRY["nak78_foust_1972_liquid"] (Foust 1972).
    return (937.3 - 0.2365 * temp_K) / 1000.0


def _nak78_k(temp_K: float, **_: Any) -> float:
    t_c = temp_K - 273.15
    return 100.0 * (0.214 + 2.07e-4 * t_c - 2.2e-7 * t_c**2)


def _nak78_cp(temp_K: float, **_: Any) -> float:
    t_c = temp_K - 273.15
    return CAL_TO_J * 1000.0 * (0.2320 - 8.82e-5 * t_c + 8.2e-8 * t_c**2)


def _nak78_mu(temp_K: float, **_: Any) -> float:
    rho = _nak78_density_g_cm3(temp_K)
    t_c = temp_K - 273.15
    if t_c < 400.0:
        centipoise = 0.116 * rho ** (1.0 / 3.0) * math.exp(688.0 * rho / temp_K)
    else:
        centipoise = 0.082 * rho ** (1.0 / 3.0) * math.exp(979.0 * rho / temp_K)
    return centipoise * 1.0e-3


# --------------------------------------------------------------------------------------
# Molten salts
# --------------------------------------------------------------------------------------
def _flibe_k(temp_K: float, **_: Any) -> float:
    del temp_K
    return 1.0


def _flibe_cp(temp_K: float, **_: Any) -> float:
    del temp_K
    return 0.577 * CAL_TO_J * 1000.0


def _flibe_mu(temp_K: float, **_: Any) -> float:
    return 0.116 * math.exp(3755.0 / temp_K) * 1.0e-3


def _flinak_k(temp_K: float, **_: Any) -> float:
    return 0.0005 * temp_K + 32.0 / 41.3 - 0.34


def _flinak_cp(temp_K: float, **_: Any) -> float:
    return (0.2333 + 2.54e-4 * temp_K) * CAL_TO_J * 1000.0


def _flinak_mu(temp_K: float, **_: Any) -> float:
    return 0.04 * math.exp(4170.0 / temp_K) * 1.0e-3


# --------------------------------------------------------------------------------------
# CoolProp fluids (catalog model IDs cite CoolProp 8.1.0)
# --------------------------------------------------------------------------------------
_COOLPROP_FLUIDS = {"h2o": "Water", "d2o": "HeavyWater", "he": "Helium", "co2": "CarbonDioxide"}
_COOLPROP_KEYS = {"k": "L", "cp": "C", "mu": "V"}


def _coolprop(fluid_key: str, prop: str) -> Callable[..., float]:
    def _fn(temp_K: float, *, pressure_MPa: float, **_: Any) -> float:
        from CoolProp.CoolProp import PropsSI

        return float(
            PropsSI(
                _COOLPROP_KEYS[prop],
                "T",
                temp_K,
                "P",
                pressure_MPa * 1.0e6,
                _COOLPROP_FLUIDS[fluid_key],
            )
        )

    return _fn


# --------------------------------------------------------------------------------------
# Registry construction from the material catalog
# --------------------------------------------------------------------------------------
_DATA_DIR = __import__("pathlib").Path(__file__).resolve().parents[2] / "data" / "materials"

_UNAVAILABLE = "source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants"

# model_id -> (evaluator, source validity T range or None to use catalog range, extra ranges, formula, note)
_IMPL: dict[
    str,
    tuple[
        Callable[..., float], tuple[float, float] | None, dict[str, tuple[float, float]], str, str
    ],
] = {}


def _impl(
    model_id: str,
    fn: Callable[..., float],
    t_range: tuple[float, float] | None,
    formula: str,
    note: str = "",
    **extra: tuple[float, float],
) -> None:
    _IMPL[model_id] = (fn, t_range, dict(extra), formula, note)


_impl(
    "uo2_iaea_1496_k_T_Bu_p",
    _uo2_k,
    (298.0, 3120.0),
    "IAEA-TECDOC-1496 6.1.1.7 Fink (2000) with Maxwell-Eucken porosity and 6.1.2 Lucuta burnup factors",
    porosity=(0.0, 0.25),
)
_impl(
    "uo2_iaea_1496_cp",
    _uo2_cp,
    (298.15, 3120.0),
    "IAEA-TECDOC-1496 6.1.1.1 Eq. (2) divided by 270.0277 g/mol",
)
_impl(
    "zircaloy_iaea_1496_k",
    _zircaloy_k,
    (300.0, 1800.0),
    "lambda = 12.767 - 5.4348e-4*T + 8.9818e-6*T**2",
    "IAEA-TECDOC-1496 6.2.1.4 states the equation is valid 300-1800 K",
)
_impl(
    "zircaloy_iaea_1496_cp",
    _zircaloy_cp,
    (273.0, 2000.0),
    "IAEA-TECDOC-1496 6.2.1.1 alpha, transition and beta equations",
)
_impl("ss316_asme_k", _ss316_k, None, "lambda = 9.248 + 0.01571*T")
_impl("ss316_asme_cp", _ss316_cp, None, "cp = 462 + 0.134*T")
_impl("ss304_asme_k", _ss304_k, (300.0, 1671.0), "lambda = 7.58 + 0.0189*T (MATPRO)")
_impl("ss304_asme_cp", _ss304_cp, (300.0, 1673.0), "cp = 326 + 0.298*T - 9.56e-5*T**2 (MATPRO)")
_impl(
    "ht9_leibowitz_1988_k",
    _ht9_k,
    None,
    "Eq. (6) to 1027 K, Eq. (7) above 1050 K (Leibowitz and Blomquist 1988)",
    "catalog cites Table II (thermal expansion); conductivity equations are in the same paper",
)
_impl("ag_in_cd_matpro_k", _ag_in_cd_k, (300.0, 1073.0), "MATPRO Ag-In-Cd conductivity")
_impl("ag_in_cd_matpro_cp", _ag_in_cd_cp, (293.0, 1073.0), "MATPRO Ag-In-Cd specific heat")
_impl(
    "b4c_iaea_1496_k",
    _b4c_k,
    (293.0, 2000.0),
    "MATPRO B4C conductivity",
    "catalog cites IAEA-TECDOC-1496 Section 6.3, which covers hafnium; MATPRO B4C equations used",
)
_impl(
    "b4c_iaea_1496_cp",
    _b4c_cp,
    (293.0, 2000.0),
    "MATPRO B4C specific heat",
    "catalog cites IAEA-TECDOC-1496 Section 6.3, which covers hafnium; MATPRO B4C equations used",
)
_impl(
    "cadmium_crc_k",
    _cadmium_k,
    (293.0, 594.0),
    "linear interpolation of MATPRO cadmium conductivity table, solid",
    "catalog cites CRC; MATPRO table used for the solid range",
)
_impl(
    "hafnium_iaea_1496_cp",
    _hafnium_cp,
    (293.0, 2000.0),
    "IAEA-TECDOC-1496 6.3.1.2 Eq. (7) divided by 178.4 g/mol",
)
_impl("be_tprc_k", _be_k, None, "lambda = 202.5 - 0.1723*T + 5.467e-5*T**2 (IAEA tutorial Eq. 4.9)")
_impl("beo_tprc_cp", _beo_cp, (298.0, 2300.0), "BeO cp two-branch equation (IAEA tutorial)")
_impl(
    "graphite_iaea_1154_cp",
    _graphite_cp,
    (298.0, 3000.0),
    "graphite cp MATPROP equations (IAEA tutorial Eqs. 4.2 and 4.3)",
    "catalog cites IAEA-TECDOC-1154 Section 3; correlation taken from IAEA 2008 tutorial",
)
_impl(
    "zirconium_tprc_k",
    _zirconium_k,
    (293.0, 2000.0),
    "lambda = 8.8527 + 7.0820e-3*T + 2.5329e-6*T**2 + 2.9918e3/T",
)
_impl(
    "yh2_shivprasad_2020_k",
    _yh2_k,
    (298.0, 773.0),
    "k = 1 / (6.50e-3 + 2.61e-5*T)",
    "source fit range ends at 773 K",
)
_impl(
    "yh2_shivprasad_2020_cp",
    _yh2_cp,
    (298.0, 773.0),
    "cp = 34.44 + 4.26e-2*T - 1.32e6/T**2 J/(mol*K)",
    "source fit range ends at 773 K",
)
_impl(
    "un_hayes_1990_k",
    _un_k,
    (298.0, 1923.0),
    "k = 1.864*exp(-2.14*P)*T**0.361",
    porosity=(0.0, 0.20),
)
_impl("un_hayes_1990_cp", _un_cp, (298.0, 2600.0), "Hayes UN cp Einstein form")
_impl(
    "uc_storms_k",
    _uc_k,
    (323.15, 2300.0),
    "UC conductivity in deg C with porosity factor (1-P)/(1+P)",
)
_impl("sic_snead_2007_k", _sic_k, None, "k = 1 / (-0.0003 + 1.05e-5*T)")
_impl(
    "sic_snead_2007_cp",
    _sic_cp,
    (293.0, 2000.0),
    "cp = 925.65 + 0.3772*T - 7.9259e-5*T**2 - 3.1946e7/T**2",
)
_impl(
    "triso_uco_k",
    _triso_uco_k,
    None,
    "PARFUME kernel conductivity",
    "PARFUME uses UO2 kernel data for UCO kernels",
)
_impl("triso_pyc_k", _triso_pyc_k, None, "PARFUME PyC conductivity 4.0 W/(m*K)")
_impl("lbe_oecd_nea_2015_k", _lbe_k, (400.0, 1100.0), "lambda = 3.284 + 1.617e-2*T - 2.305e-6*T**2")
_impl(
    "lbe_oecd_nea_2015_cp",
    lambda t, **_: lbe_cp_J_kgK(t),
    (400.0, 1100.0),
    "OECD-NEA Eq. (2.51)",
)
_impl("lbe_oecd_nea_2015_mu", _lbe_mu, (400.0, 1100.0), "mu = 4.94e-4*exp(754.1/T)")
_impl("lead_oecd_nea_2015_k", _lead_k, (600.6, 1300.0), "lambda = 9.2 + 0.011*T")
_impl(
    "lead_oecd_nea_2015_cp",
    _lead_cp,
    (600.6, 1300.0),
    "cp = 176.2 - 4.923e-2*T + 1.544e-5*T**2 - 1.524e6/T**2",
)
_impl(
    "lead_oecd_nea_2015_mu",
    _lead_mu,
    (601.0, 1473.0),
    "eta = 4.55e-4*exp(1069/T)",
    "catalog cites Eq. 2.82; Table 2.19.1 gives this lead viscosity correlation",
)
_impl("sodium_anl_re_95_2_k", _sodium_k, (371.0, 1500.0), "ANL-RE-95/2 sodium conductivity")
_impl(
    "sodium_anl_re_95_2_cp",
    _sodium_cp,
    (371.0, 1500.0),
    "dH/dT of ANL-RE-95/2 liquid sodium enthalpy",
)
_impl(
    "sodium_anl_re_95_2_mu",
    _sodium_mu,
    (371.0, 1500.0),
    "ln eta = -6.4406 - 0.3958*ln T + 556.835/T",
)
_impl(
    "nak78_foust_1972_k",
    _nak78_k,
    (423.15, 953.15),
    "Foust Eq. (1.53) converted to SI",
    "data range 150-680 deg C",
)
_impl(
    "nak78_foust_1972_cp",
    _nak78_cp,
    (336.35, 1058.0),
    "Foust Eq. (1.59) converted to SI",
    "recommended range 63.2-800 deg C",
)
_impl(
    "nak78_foust_1972_mu",
    _nak78_mu,
    None,
    "Foust Eqs. (1.18) and (1.19) with catalog NaK-78 density",
)
_impl(
    "flibe_ornl_2006_k",
    _flibe_k,
    None,
    "1.0 W/(m*K) (ORNL-TM-2316 L2B, temperature dependence neglected as first approximation)",
)
_impl("flibe_ornl_2006_cp", _flibe_cp, None, "0.577 cal/(g*degC) (ORNL/TM-2006/12 Table 7)")
_impl("flibe_ornl_2006_mu", _flibe_mu, None, "0.116*exp(3755/T) cP")
_impl("flinak_ornl_2006_k", _flinak_k, None, "Ignatiev-Khoklov Eq. (6) with M = 41.3 g/mol")
_impl("flinak_ornl_2006_cp", _flinak_cp, None, "(0.2333 + 2.54e-4*T) cal/(g*degC)")
_impl("flinak_ornl_2006_mu", _flinak_mu, None, "0.04*exp(4170/T) cP")
_impl(
    "uc_storms_cp",
    _uc_cp,
    (298.0, 2300.0),
    "1000 * (0.2397 - 5.068e-6*T + 1.7604e-8*T**2 - 3488.1/T**2)",
    "IAEA 2008 tutorial Eq. (2.81) and Table 2.36; catalog cites Storms (1967)",
)
_impl(
    "be_tprc_cp",
    _be_cp,
    None,
    "cp = 1000 * (2.1097 + 0.985e-3*T)",
    "IAEA 2008 tutorial Eq. (4.8) as reproduced by Table 4.11; catalog cites TPRC Vol. 4",
)
_impl(
    "mox_carbajo_2001_k",
    _mox_k,
    (500.0, 3000.0),
    "IAEA 2008 tutorial Eqs. (2.62)-(2.64)",
    "catalog cites Carbajo et al. (2001) Eq. 17; tutorial correlation used, reference composition (U0.8Pu0.2)O2 at 95 percent density",
    porosity=(0.0, 0.30),
)
_impl(
    "mox_carbajo_2001_cp",
    _mox_cp,
    (298.0, 1800.0),
    "molar-fraction weighted UO2 and PuO2 heat capacities",
    "catalog cites Carbajo et al. (2001) Eq. 9; IAEA 2008 tutorial method for (U0.8Pu0.2)O2 used",
)
for _fk in sorted(_COOLPROP_FLUIDS):
    for _prop, _kind in (
        ("k", "thermal_conductivity_model"),
        ("cp", "specific_heat_model"),
        ("mu", "viscosity_model"),
    ):
        _impl(
            f"coolprop_{_fk}_{_prop}",
            _coolprop(_fk, _prop),
            None,
            f"CoolProp 8.1.0 PropsSI({_COOLPROP_KEYS[_prop]}) for {_COOLPROP_FLUIDS[_fk]}",
        )


def _catalog_model_records() -> dict[str, list[dict[str, Any]]]:
    import json

    found: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(_DATA_DIR.rglob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        tp = rec.get("thermophysical_properties") if isinstance(rec, dict) else None
        if not isinstance(tp, dict):
            continue
        for kind in PROPERTY_KINDS:
            entry = tp.get(kind)
            if isinstance(entry, dict) and isinstance(entry.get("value"), str):
                item = dict(entry)
                item["property_kind"] = kind
                item["catalog_file"] = str(path.relative_to(_DATA_DIR))
                found.setdefault(entry["value"], []).append(item)
    return found


def _build_registry() -> dict[str, ThermophysicalModel]:
    registry: dict[str, ThermophysicalModel] = {}
    for model_id, records in _catalog_model_records().items():
        first = records[0]
        t_lo = max(float(r["valid_temp_range_K"][0]) for r in records)
        t_hi = min(float(r["valid_temp_range_K"][1]) for r in records)
        p_lo = max(float(r["valid_pressure_range_MPa"][0]) for r in records)
        p_hi = min(float(r["valid_pressure_range_MPa"][1]) for r in records)
        impl = _IMPL.get(model_id)
        kind = first["property_kind"]
        if impl is None:
            registry[model_id] = ThermophysicalModel(
                model_id=model_id,
                property_kind=kind,
                unit=first["unit"],
                citation=first["source_citation"],
                source_page_or_table=first["source_page_or_table"],
                valid_temp_range_K=(t_lo, t_hi),
                valid_pressure_range_MPa=(p_lo, p_hi),
                evaluator=None,
                unavailable_reason=_UNAVAILABLE,
            )
            continue
        fn, src_range, extra, formula, note = impl
        if src_range is not None:
            t_lo = max(t_lo, src_range[0])
            t_hi = min(t_hi, src_range[1])
        registry[model_id] = ThermophysicalModel(
            model_id=model_id,
            property_kind=kind,
            unit=first["unit"],
            citation=first["source_citation"] + (("; " + note) if note else ""),
            source_page_or_table=first["source_page_or_table"],
            valid_temp_range_K=(t_lo, t_hi),
            valid_pressure_range_MPa=(p_lo, p_hi),
            evaluator=fn,
            pressure_dependent=kind is not None and model_id.startswith("coolprop_"),
            formula=formula,
            extra_ranges=extra,
        )
    return registry


THERMOPHYSICAL_REGISTRY: dict[str, ThermophysicalModel] = _build_registry()


def catalog_model_usages() -> dict[str, list[dict[str, Any]]]:
    """Catalog records referencing each thermophysical model ID."""
    return _catalog_model_records()


def get_thermophysical_model(model_id: str) -> ThermophysicalModel:
    try:
        return THERMOPHYSICAL_REGISTRY[model_id]
    except KeyError:
        raise KeyError(f"unknown thermophysical model ID {model_id!r}") from None


class SourceCoefficientsUnavailableError(RuntimeError):
    """Raised when a registered model has no verified cited coefficients."""


def evaluate_thermophysical_model(
    model_id: str,
    temp_K: float,
    pressure_MPa: float | None = None,
    *,
    material_temp_range_K: tuple[float, float] | None = None,
    **kwargs: Any,
) -> PropertyEvaluation:
    """Evaluate a catalog thermophysical model with the approved out-of-range rule."""
    model = get_thermophysical_model(model_id)
    if not model.implemented or model.evaluator is None:
        raise SourceCoefficientsUnavailableError(
            f"{SOURCE_COEFFICIENTS_UNAVAILABLE}: {model_id}: {model.unavailable_reason}"
        )
    if model.pressure_dependent and pressure_MPa is None:
        raise ValueError(f"{model_id} is pressure dependent; pressure_MPa is required")

    flags: list[ValidityFlag] = []
    t_range = model.valid_temp_range_K
    if material_temp_range_K is not None and t_range is not None:
        t_range = (
            max(t_range[0], material_temp_range_K[0]),
            min(t_range[1], material_temp_range_K[1]),
        )
    if t_range is not None and not (t_range[0] <= temp_K <= t_range[1]):
        flags.append(ValidityFlag(model_id, "temperature_K", float(temp_K), t_range))
    if pressure_MPa is not None and model.valid_pressure_range_MPa is not None:
        p_range = model.valid_pressure_range_MPa
        if not (p_range[0] <= pressure_MPa <= p_range[1]):
            flags.append(ValidityFlag(model_id, "pressure_MPa", float(pressure_MPa), p_range))
    for name, bounds in model.extra_ranges.items():
        if name in kwargs:
            val = float(kwargs[name])
            inside = (
                bounds[0] <= val < bounds[1]
                if name == "porosity" and model_id.startswith("uo2_")
                else bounds[0] <= val <= bounds[1]
            )
            if not inside:
                flags.append(ValidityFlag(model_id, name, val, bounds))
    if "burnup_MWd_kgU" in kwargs and float(kwargs["burnup_MWd_kgU"]) < 0.0:
        flags.append(
            ValidityFlag(model_id, "burnup_MWd_kgU", float(kwargs["burnup_MWd_kgU"]), "burnup >= 0")
        )

    notes: list[str] = []
    value: float | None
    try:
        call_kwargs = dict(kwargs)
        if model.pressure_dependent:
            call_kwargs["pressure_MPa"] = pressure_MPa
        value = float(model.evaluator(float(temp_K), **call_kwargs))
        if not math.isfinite(value):
            value = None
            notes.append("cited expression returned a non-finite value at the requested point")
    except (
        ValueError,
        RuntimeError,
        ArithmeticError,
        TypeError,
    ) as exc:  # cited expression undefined at this point
        value = None
        notes.append(f"cited expression could not be evaluated: {type(exc).__name__}: {exc}")

    flagged = bool(flags)
    return PropertyEvaluation(
        model_id=model_id,
        property_kind=model.property_kind,
        value=value,
        unit=model.unit,
        temp_K=float(temp_K),
        pressure_MPa=None if pressure_MPa is None else float(pressure_MPa),
        out_of_validity_range=flagged,
        flags=tuple(flags),
        usable_for_final_margins=(not flagged) and value is not None,
        citation=model.citation,
        source_page_or_table=model.source_page_or_table,
        status=OUT_OF_VALIDITY_RANGE if flagged else "evaluated",
        notes=tuple(notes),
    )
