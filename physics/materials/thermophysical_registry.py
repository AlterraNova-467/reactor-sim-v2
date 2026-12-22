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

CITED_TEMPERATURE_INDEPENDENT = "cited_temperature_independent"

# Models whose source publishes the property as a cited temperature-independent value.
CITED_TEMPERATURE_INDEPENDENT_MODELS = frozenset(
    {"flibe_ornl_2006_k", "flibe_ornl_2006_cp", "triso_pyc_k"}
)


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
    tags: tuple[str, ...] = field(default_factory=tuple)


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
    tags: tuple[str, ...] = field(default_factory=tuple)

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


# MOX (ORNL/TM-2000/351, Popov, Carbajo, Ivanov and Yoder 2000), Nuclear engineer M4-T02 review.
# Catalog MOX composition: PuO2 molar fraction y = 0.0465 (4.1191 wt% Pu, 84.0347 wt% U).
_MOX_PUO2_MOLAR_FRACTION = 0.0465
_PUO2_MOLAR_MASS_G_MOL = 271.0  # Pu 239 + O2 32


def _fink_solid_cp(temp_K: float, c1: float, c2: float, c3: float, theta: float, ea: float) -> float:
    """ORNL/TM-2000/351 Eq. (4.2) solid UO2/PuO2 specific heat, J/(kg*K)."""
    x = theta / temp_K
    ex = math.exp(x)
    cp = c1 * x**2 * ex / (ex - 1.0) ** 2 + 2.0 * c2 * temp_K
    if c3:
        cp += c3 * ea * math.exp(-ea / temp_K) / temp_K**2
    return cp


def _mox_cp(temp_K: float, *, puo2_molar_fraction: float = _MOX_PUO2_MOLAR_FRACTION, **_: Any) -> float:
    """ORNL/TM-2000/351 Eq. (4.6) Kopp-Neumann rule, weighted by the PuO2 mole fraction y.

    UO2 constants (Table 4.2): C1 302.27, C2 8.463e-3, C3 8.741e7, theta 548.68, Ea 18531.7.
    PuO2 constants (Table 4.2): C1 322.49, C2 1.4679e-2, C3 0, theta 587.41.
    Default y is the catalog MOX composition (0.0465), not the 0.20 of the IAEA tutorial form.
    """
    y = puo2_molar_fraction
    uo2 = _fink_solid_cp(temp_K, 302.27, 8.463e-3, 8.741e7, 548.68, 18531.7)
    puo2 = _fink_solid_cp(temp_K, 322.49, 1.4679e-2, 0.0, 587.41, 0.0)
    return (1.0 - y) * uo2 + y * puo2


def _mox_k(
    temp_K: float,
    *,
    porosity: float = 0.05,
    stoichiometry_deviation: float = 0.0,
    burnup_at_pct: float = 0.0,
    irradiated: bool = False,
    **_: Any,
) -> float:
    """ORNL/TM-2000/351 Eqs. (6.1) and (6.3)-(6.7), 700-3100 K, 3-15% Pu/(Pu+U).

    lambda_0 = 1.1579/(A + C*T) + 2.3434e11*T**(-2.5)*exp(-16350/T),
    A = 2.85*x + 0.035, C = (-7.15*x + 2.86)*1e-4, x = 2 - O/M.
    k = lambda_0 * FD * FP * FM * FR. FM = (1 - p)/(1 + 2*p) (Eq. 6.6).
    FD, FP and FR (Lucuta, Eqs. 6.4, 6.5, 6.7) are applied when burnup_at_pct > 0 or
    irradiated is True; fresh unirradiated fuel uses FM only (Table 6.3 burnup 0 column).
    burnup_at_pct is in at% (1 at% = 9.375 MWd/kgU per the report).
    """
    x = stoichiometry_deviation
    a = 2.85 * x + 0.035
    c = (-7.15 * x + 2.86) * 1.0e-4
    k = 1.1579 / (a + c * temp_K) + 2.3434e11 * temp_K ** (-2.5) * math.exp(-16350.0 / temp_K)
    k *= (1.0 - porosity) / (1.0 + 2.0 * porosity)
    if burnup_at_pct < 0.0:
        raise ValueError("burnup_at_pct must be non-negative")
    if burnup_at_pct > 0.0 or irradiated:
        fr = 1.0 - 0.2 / (1.0 + math.exp((temp_K - 900.0) / 80.0))
        k *= fr
    if burnup_at_pct > 0.0:
        b = burnup_at_pct
        sigma = 1.09 / b**3.265 + 0.0643 * math.sqrt(temp_K / b)
        fd = sigma * math.atan(1.0 / sigma)
        fp = 1.0 + (0.019 * b) / ((3.0 - 0.019 * b) * (1.0 + math.exp(-(temp_K - 1200.0) / 100.0)))
        k *= fd * fp
    return k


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
# Models unblocked by the Nuclear engineer M4-T02 consultation (Dec 21, 2026)
# --------------------------------------------------------------------------------------
class MissingModelParameterError(ValueError):
    """Raised when a model needs an explicit material parameter that the caller did not pass."""


def _require(kwargs: Mapping[str, Any], name: str, model_id: str) -> Any:
    if name not in kwargs or kwargs[name] is None:
        raise MissingModelParameterError(
            f"{model_id} requires the explicit material parameter {name}; no default is assumed"
        )
    return kwargs[name]


# TRISO buffer (PARFUME, INL/EXT-18-44631 Rev. 0 Section 6.6, p. 17)
_BUFFER_K0 = 0.5  # W/(m*K) at rho_0
_BUFFER_K_TH = 4.0  # W/(m*K) at theoretical density
_BUFFER_RHO_TH = 2.25  # g/cm3
_BUFFER_RHO_0 = 1.0  # g/cm3


def _triso_buffer_k(temp_K: float, **kwargs: Any) -> float:
    """k = k0*k_th*rho_th*(rho_th - rho_0) / (k_th*rho_th*(rho_th - rho) + k0*rho*(rho - rho_0)).

    The numerator uses rho_0 (subscript 0), as printed on p. 17. rho_g_cm3 is the buffer density
    and must be passed explicitly (catalog nominal density 1.05 g/cm3, IAEA-TECDOC-1674 Table 2-1).
    """
    del temp_K
    rho = float(_require(kwargs, "rho_g_cm3", "triso_buffer_k"))
    num = _BUFFER_K0 * _BUFFER_K_TH * _BUFFER_RHO_TH * (_BUFFER_RHO_TH - _BUFFER_RHO_0)
    den = _BUFFER_K_TH * _BUFFER_RHO_TH * (_BUFFER_RHO_TH - rho) + _BUFFER_K0 * rho * (
        rho - _BUFFER_RHO_0
    )
    return num / den


# U-10Zr (INL/EXT-15-36520 Rev. 1, FCRD Metallic Fuels Handbook, 2016)
_U10ZR_ZR_ATOMIC_FRACTION = 0.2248  # 10 wt% Zr: (10/91.224) / (10/91.224 + 90/238.02891)


def _u10zr_k(temp_K: float, *, zr_atomic_fraction: float = _U10ZR_ZR_ATOMIC_FRACTION, **_: Any) -> float:
    """Handbook Eq. 78 (Ogata): k = 16.309 + 0.02713*T - 46.27*C_Zr + 22.985*C_Zr**2."""
    c = zr_atomic_fraction
    return 16.309 + 0.02713 * temp_K - 46.27 * c + 22.985 * c**2


def _u10zr_cp(temp_K: float, **_: Any) -> float:
    """Handbook Eq. 27 (U-20 at% Zr, U-9 wt% Zr): cp = 37.99 + 0.2*T + 2.73e6/T**2, J/(kg*K)."""
    return 37.99 + 0.2 * temp_K + 2.73e6 / temp_K**2


# HT-9 specific heat (PNNL-39258, MatLib-1.2.2, May 2026, Eq. 3-40 and Table 3-11)
def _ht9_cp(temp_K: float, **_: Any) -> float:
    if temp_K < 800.15:
        return 416.642 + 0.167 * temp_K
    return 69.910 + 0.600 * temp_K


# Carbon/vessel steel conductivity (MATPRO NUREG/CR-6150 Vol. 4 Rev. 2 Table 14-7)
_RPV_STEEL_K_TABLE = (
    (300.0, 51.6),
    (400.0, 50.0),
    (600.0, 47.5),
    (800.0, 44.5),
    (1000.0, 41.0),
    (1200.0, 37.0),
    (1400.0, 33.5),
    (1600.0, 30.0),
    (1699.0, 29.0),
    (1700.0, 28.0),
    (1800.0, 27.5),
    (2000.0, 25.0),
)


def _rpv_steel_k(temp_K: float, **_: Any) -> float:
    return _lin_interp(_RPV_STEEL_K_TABLE, temp_K)


# Inconel 718 (MATPRO NUREG/CR-6150 Vol. 4 Rev. 2 Tables 10-1 and 10-2)
_INCONEL_718_K_TABLE = (
    (298.0, 11.45),
    (373.0, 12.68),
    (473.0, 14.27),
    (573.0, 15.85),
    (673.0, 17.44),
    (773.0, 19.03),
    (873.0, 20.62),
    (973.0, 22.21),
    (1073.0, 23.80),
)
# Solid-range enthalpy only; the table drops from 869,100 J/kg at 1663 K to 117,190 J/kg at
# 1664 K across melting, so no slope is taken across 1663-1664 K.
_INCONEL_718_ENTHALPY_TABLE = (
    (298.0, 127420.0),
    (373.0, 160100.0),
    (473.0, 205550.0),
    (573.0, 253170.0),
    (673.0, 302950.0),
    (773.0, 354910.0),
    (873.0, 409030.0),
    (973.0, 465320.0),
    (1073.0, 523770.0),
    (1533.0, 791700.0),
    (1663.0, 869100.0),
)


def _inconel_718_k(temp_K: float, **_: Any) -> float:
    return _lin_interp(_INCONEL_718_K_TABLE, temp_K)


def _inconel_718_cp(temp_K: float, **_: Any) -> float:
    """cp = dh/dT of the piecewise-linear MATPRO Table 10-1 enthalpy (interval slope)."""
    pts = _INCONEL_718_ENTHALPY_TABLE
    if temp_K < pts[0][0] or temp_K > pts[-1][0]:
        raise ValueError("requested point is outside the cited solid enthalpy table; no extrapolation")
    for (t0, h0), (t1, h1) in itertools.pairwise(pts):
        if t0 <= temp_K < t1 or (temp_K == pts[-1][0] and t1 == pts[-1][0]):
            return (h1 - h0) / (t1 - t0)
    raise ValueError("enthalpy interval not found")


# Nuclear graphite conductivity, grade specific
_GRAPHITE_IG110_RANGE_K = (293.15, 1473.15)  # Fig. 2-10 axis, 20-1200 deg C
_GR280_PARALLEL_TABLE = (  # IAEA 2008 tutorial Table 4.7, Ref. [17], parallel to pressing axis
    (20.0, 103.0),
    (100.0, 90.0),
    (200.0, 77.0),
    (300.0, 70.0),
    (400.0, 65.0),
    (500.0, 59.0),
    (600.0, 53.0),
    (700.0, 48.0),
    (800.0, 45.0),
    (900.0, 43.0),
    (1000.0, 40.0),
)
_GR280_PERPENDICULAR_TABLE = (  # IAEA 2008 tutorial Table 4.7, Ref. [17], perpendicular
    (20.0, 89.0),
    (100.0, 74.0),
    (200.0, 60.0),
    (300.0, 54.0),
    (400.0, 50.0),
    (500.0, 46.0),
    (600.0, 40.0),
    (700.0, 37.0),
    (800.0, 34.0),
    (900.0, 32.0),
    (1000.0, 30.0),
)
_GR280_RANGE_K = (293.15, 1273.15)  # 20-1000 deg C


def _graphite_k(temp_K: float, **kwargs: Any) -> float:
    grade = str(_require(kwargs, "grade", "graphite_iaea_1154_k")).lower()
    t_c = temp_K - 273.15
    if grade == "ig110":
        return 126.77 - 0.123 * t_c + 5.0e-5 * t_c**2
    if grade == "gr280":
        orientation = str(_require(kwargs, "orientation", "graphite_iaea_1154_k (grade gr280)")).lower()
        if orientation == "parallel":
            return _lin_interp(_GR280_PARALLEL_TABLE, t_c)
        if orientation == "perpendicular":
            return _lin_interp(_GR280_PERPENDICULAR_TABLE, t_c)
        raise ValueError(f"unknown GR-280 orientation {orientation!r}; use parallel or perpendicular")
    raise ValueError(f"unknown graphite grade {grade!r}; use ig110 or gr280")


# Zirconium hydride ZrHx (INL/RPT-22-68555 Rev. 2, MARVEL Reactor Fuel Performance Report, Apr 2024)
_ZR_ATOMIC_MASS_G_MOL = 91.224
_H_ATOMIC_MASS_G_MOL = 1.00794
_ZRH_REFERENCE_TEMP_K = 293.0  # MARVEL Eq. 12 reference temperature TK,0


def _zrh_cp_mass(temp_K: float, x: float) -> float:
    cp_mol = (
        25.02
        + 4.746 * x
        + (3.103e-3 + 2.008e-2 * x) * temp_K
        - (1.943e5 + 6.358e5 * x) / temp_K**2
    )
    molar_mass_kg = (_ZR_ATOMIC_MASS_G_MOL + x * _H_ATOMIC_MASS_G_MOL) / 1000.0
    return cp_mol / molar_mass_kg


def _zrh_cp(temp_K: float, **kwargs: Any) -> float:
    """MARVEL Eq. 14 (Yamanaka et al., JNM 294, 2001), molar cp converted with M_Zr + x*M_H."""
    x = float(_require(kwargs, "h_zr_ratio", "zrh_simnad_1981_cp"))
    return _zrh_cp_mass(temp_K, x)


def _zrh_k(temp_K: float, **kwargs: Any) -> float:
    """Derived k = alpha * rho * cp (MARVEL Eq. 7).

    alpha: MARVEL Eq. 9 (Tsuchiya et al., JNM 289, 2001), x >= 1.6.
    rho(T): catalog reference density at 293 K with MARVEL Eqs. 11-12,
    alpha_L = 1.330e-5*x + 5.259e-6, rho(T) = rho(T0) / (1 + 3*alpha_L*(T - 293)).
    cp: MARVEL Eq. 14.
    """
    x = float(_require(kwargs, "h_zr_ratio", "zrh_simnad_1981_k"))
    rho0 = float(_require(kwargs, "reference_density_g_cm3", "zrh_simnad_1981_k"))
    if x < 1.6:
        raise ValueError("MARVEL Eq. 9 thermal diffusivity is stated for x >= 1.6")
    alpha = (67.9 / (temp_K + 1.62 * (2.0 - x) * 1.0e3 - 118.0) - 1.16e-2) * 1.0e-4
    alpha_l = 1.330e-5 * x + 5.259e-6
    rho = rho0 * 1000.0 / (1.0 + 3.0 * alpha_l * (temp_K - _ZRH_REFERENCE_TEMP_K))
    return alpha * rho * _zrh_cp_mass(temp_K, x)


# BeO conductivity (IAEA 2008 tutorial Table 4.19, rho = 3010 kg/m3 column)
_BEO_K_TABLE = (
    (373.0, 220.0),
    (473.0, 174.6),
    (573.0, 133.8),
    (673.0, 93.0),
    (773.0, 69.6),
    (873.0, 46.9),
    (973.0, 36.9),
    (1073.0, 27.01),
    (1173.0, 20.3),
    (1273.0, 17.25),
    (1473.0, 16.3),
    (1673.0, 15.4),
)


def _beo_k(temp_K: float, **_: Any) -> float:
    return _lin_interp(_BEO_K_TABLE, temp_K)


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

# Nuclear engineer M4-T02 consultation (Dec 21, 2026): kept source_coefficients_unavailable.
_UNAVAILABLE_REASONS = {
    "flibe_uf4_ornl_cp": "no verified correlation for LiF-BeF2-UF4 (66-33-1 mol%); ORNL-TM-2316 covers ThF4-bearing salts; pure FLiBe values are not substituted",
    "flibe_uf4_ornl_k": "no verified correlation for LiF-BeF2-UF4 (66-33-1 mol%); ORNL-TM-2316 covers ThF4-bearing salts; pure FLiBe values are not substituted",
    "flibe_uf4_ornl_mu": "no verified correlation for LiF-BeF2-UF4 (66-33-1 mol%); ORNL-TM-2316 covers ThF4-bearing salts; pure FLiBe values are not substituted",
    "rpv_steel_asme_cp": "MATPRO Table 14-6 printed enthalpy is inconsistent (13,500 at 300 K, 18,500 at 400 K, 240,000 at 600 K)",
    "tungsten_tprc_k": "MATPRO Table 15-2 has printed table errors; no verified open source",
    "inconel_600_asme_cp": "no verified open source",
    "inconel_600_asme_k": "no verified open source",
    "hafnium_iaea_1496_k": "IAEA-TECDOC-1496 Section 6.3.1 omits conductivity",
    "gd2o3_iaea_1496_k": "IAEA-TECDOC-1496 covers (U,Gd)O2 only",
    "er2o3_crc_k": "no verified open source",
    "eu2o3_crc_k": "no verified open source",
    "zrb2_crc_k": "no verified open source",
    "pyrex_corning_k": "no verified open source",
    "lead_solid_tprc_k": "no verified open source",
    "hastelloy_n_ornl_k": "Nuclear engineer recommended ORNL-TM-871 Section VII-C (INOR-8) conductivity table 212-1400 degF; that report could not be retrieved and its table values could not be verified, so the model stays blocked",
    "hastelloy_n_ornl_cp": "Nuclear engineer recommended ORNL-TM-871 Section VII-C (INOR-8) specific heat table 140-1292 degF; that report could not be retrieved and its table values could not be verified, so the model stays blocked",
}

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
    (700.0, 3100.0),
    "ORNL/TM-2000/351 Eqs. (6.1), (6.3)-(6.7): lambda_0 = 1.1579/(A + C*T) + 2.3434e11*T**(-2.5)*exp(-16350/T), A = 2.85*x + 0.035, C = (-7.15*x + 2.86)*1e-4, with Lucuta FD, FP, FR and FM = (1 - p)/(1 + 2*p)",
    "Nuclear engineer M4-T02 review: replaces the IAEA 2008 tutorial (U0.8Pu0.2)O2 form; valid 700-3100 K and 3-15% Pu/(Pu+U); points below 700 K are flagged out_of_validity_range",
    porosity=(0.0, 0.30),
)
_impl(
    "mox_carbajo_2001_cp",
    _mox_cp,
    (298.15, 2701.0),
    "ORNL/TM-2000/351 Eq. (4.6) Kopp-Neumann mole-fraction weighting of Eq. (4.2) UO2 and PuO2 heat capacities, y = 0.0465 (catalog MOX)",
    "Nuclear engineer M4-T02 review: replaces the (U0.8Pu0.2)O2 weighting; PuO2 Eq. (4.2) is applicable 298.15-2701 K (PuO2 melting point); heat capacity uncertainty is +/-2 percent to 1800 K and +/-13 percent from 1800 K to melting",
    puo2_molar_fraction=(0.03, 0.15),
)
_impl(
    "triso_buffer_k",
    _triso_buffer_k,
    None,
    "k = k0*k_th*rho_th*(rho_th - rho_0) / (k_th*rho_th*(rho_th - rho) + k0*rho*(rho - rho_0)), k0 = 0.5, k_th = 4.0 W/(m*K), rho_th = 2.25, rho_0 = 1.0 g/cm3 (PARFUME INL/EXT-18-44631 Rev. 0 Section 6.6 p. 17)",
    "Nuclear engineer M4-T02 review: numerator uses rho_0; requires explicit rho_g_cm3 (catalog nominal 1.05 g/cm3)",
)
_impl(
    "u10zr_kim_2014_k",
    _u10zr_k,
    (298.0, 1173.0),
    "k = 16.309 + 0.02713*T - 46.27*C_Zr + 22.985*C_Zr**2 (INL/EXT-15-36520 Rev. 1 Eq. 78, Ogata)",
    "Nuclear engineer M4-T02 review: source swap from Kim et al. (2014) to the Ogata equation; C_Zr = 0.2248 for 10 wt% Zr, valid C_Zr < 0.72 and T < 1173 K",
    zr_atomic_fraction=(0.0, 0.72),
)
_impl(
    "u10zr_metallic_cp",
    _u10zr_cp,
    (289.0, 852.0),
    "cp = 37.99 + 0.2*T + 2.73e6/T**2 J/(kg*K) (INL/EXT-15-36520 Rev. 1 Eq. 27)",
    "Nuclear engineer M4-T02 review: printed unit J/gram*K is a typo; valid for U-9 wt% Zr over 289-852 K; above 852 K is flagged out_of_validity_range",
)
_impl(
    "ht9_leibowitz_1988_cp",
    _ht9_cp,
    (298.0, 873.0),
    "cp = 416.642 + 0.167*T (T < 800.15 K), 69.910 + 0.600*T (T >= 800.15 K) J/(kg*K) (PNNL-39258 MatLib-1.2.2 Eq. 3-40, Table 3-11, Yamanouchi et al. 1992)",
    "Nuclear engineer M4-T02 review: source swap from Leibowitz and Blomquist (1988), which reports no specific heat; valid 298-873 K, 873-1100 K flagged",
)
_impl(
    "rpv_steel_asme_k",
    _rpv_steel_k,
    (300.0, 2000.0),
    "linear interpolation of MATPRO NUREG/CR-6150 Vol. 4 Rev. 2 Table 14-7 carbon/vessel steel conductivity",
    "Nuclear engineer M4-T02 review: MATPRO Table 14-7 used in place of ASME BPVC tables",
)
_impl(
    "inconel_718_asme_k",
    _inconel_718_k,
    (298.0, 1073.0),
    "linear interpolation of MATPRO NUREG/CR-6150 Vol. 4 Rev. 2 Table 10-2 Inconel conductivity",
    "Nuclear engineer M4-T02 review: MATPRO Table 10-2 used in place of ASME BPVC tables",
)
_impl(
    "inconel_718_asme_cp",
    _inconel_718_cp,
    (298.0, 1663.0),
    "dh/dT of MATPRO NUREG/CR-6150 Vol. 4 Rev. 2 Table 10-1 Inconel solid enthalpy (piecewise-linear slope)",
    "Nuclear engineer M4-T02 review: solid range only; the 1663-1664 K melting discontinuity is not crossed",
)
_impl(
    "graphite_iaea_1154_k",
    _graphite_k,
    None,
    "grade ig110: k = 126.77 - 0.123*T_C + 5e-5*T_C**2 (NRC TLR/RES/DE/REB-2021-08 Appendix A Section 2.20 Fig. 2-10, Windes et al. 2013b); grade gr280: linear interpolation of IAEA 2008 tutorial Table 4.7 Ref. [17], parallel or perpendicular to the pressing axis",
    "Nuclear engineer M4-T02 review: requires explicit grade (ig110 or gr280); gr280 also requires orientation; IG-110 source choice recorded against IAEA-TECDOC-1154 Table 2.2 (78 W/(m*K))",
)
_impl(
    "zrh_simnad_1981_cp",
    _zrh_cp,
    (300.0, 1000.0),
    "cp = 25.02 + 4.746*x + (3.103e-3 + 2.008e-2*x)*T - (1.943e5 + 6.358e5*x)/T**2 J/(mol*K), divided by (91.224 + x*1.00794) g/mol (INL/RPT-22-68555 Rev. 2 Eq. 14, Yamanaka et al. 2001)",
    "Nuclear engineer M4-T02 review: source swap from Simnad (1981); requires explicit h_zr_ratio (catalog ZrH1.6 x = 1.6, ZrH1.8 x = 1.8)",
)
_impl(
    "zrh_simnad_1981_k",
    _zrh_k,
    (300.0, 1000.0),
    "derived k = alpha*rho*cp from MARVEL Eq. 9 diffusivity, catalog density with MARVEL Eqs. 11-12 expansion, and MARVEL Eq. 14 cp",
    "Nuclear engineer M4-T02 review: derived from cited relations, not a U-ZrH fuel equation; requires explicit h_zr_ratio and reference_density_g_cm3 (catalog nominal density at 293 K)",
)
_impl(
    "beo_tprc_k",
    _beo_k,
    (373.0, 1673.0),
    "linear interpolation of IAEA 2008 tutorial Table 4.19, rho = 3010 kg/m3 column",
    "Nuclear engineer M4-T02 review: 3010 kg/m3 column matches catalog 3.01 g/cm3; 373-1673 K",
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
                unavailable_reason=_UNAVAILABLE_REASONS.get(model_id, _UNAVAILABLE),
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
            tags=(CITED_TEMPERATURE_INDEPENDENT,)
            if model_id in CITED_TEMPERATURE_INDEPENDENT_MODELS
            else (),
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


def _check_required_parameters(model_id: str, kwargs: Mapping[str, Any]) -> None:
    required = {
        "triso_buffer_k": ("rho_g_cm3",),
        "graphite_iaea_1154_k": ("grade",),
        "zrh_simnad_1981_cp": ("h_zr_ratio",),
        "zrh_simnad_1981_k": ("h_zr_ratio", "reference_density_g_cm3"),
    }.get(model_id, ())
    for name in required:
        _require(kwargs, name, model_id)
    if model_id == "graphite_iaea_1154_k" and str(kwargs.get("grade", "")).lower() == "gr280":
        _require(kwargs, "orientation", "graphite_iaea_1154_k (grade gr280)")


def _conditional_range_flags(
    model_id: str, temp_K: float, kwargs: Mapping[str, Any]
) -> list[ValidityFlag]:
    """Grade-specific graphite ranges and ZrHx H/Zr limits."""
    out: list[ValidityFlag] = []
    if model_id == "graphite_iaea_1154_k" and "grade" in kwargs:
        grade = str(kwargs["grade"]).lower()
        rng = {"ig110": _GRAPHITE_IG110_RANGE_K, "gr280": _GR280_RANGE_K}.get(grade)
        if rng is not None and not (rng[0] <= temp_K <= rng[1]):
            out.append(ValidityFlag(model_id, f"temperature_K ({grade})", temp_K, rng))
    if model_id == "zrh_simnad_1981_k" and kwargs.get("h_zr_ratio") is not None:
        x = float(kwargs["h_zr_ratio"])
        if x < 1.6:
            out.append(ValidityFlag(model_id, "h_zr_ratio", x, "x >= 1.6 (MARVEL Eq. 9)"))
    if model_id == "triso_buffer_k" and kwargs.get("rho_g_cm3") is not None:
        rho = float(kwargs["rho_g_cm3"])
        if not (_BUFFER_RHO_0 <= rho <= _BUFFER_RHO_TH):
            out.append(
                ValidityFlag(model_id, "rho_g_cm3", rho, (_BUFFER_RHO_0, _BUFFER_RHO_TH))
            )
    return out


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
    missing_required = False
    try:
        _check_required_parameters(model_id, kwargs)
    except MissingModelParameterError as exc:
        missing_required = True
        notes.append(str(exc))
    flags.extend(_conditional_range_flags(model_id, float(temp_K), kwargs))
    value: float | None
    try:
        if missing_required:
            raise MissingModelParameterError(notes[-1])
        call_kwargs = dict(kwargs)
        if model.pressure_dependent:
            call_kwargs["pressure_MPa"] = pressure_MPa
        value = float(model.evaluator(float(temp_K), **call_kwargs))
        if not math.isfinite(value):
            value = None
            notes.append("cited expression returned a non-finite value at the requested point")
    except (
        MissingModelParameterError,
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
        tags=model.tags,
    )
