"""Cited temperature-dependent thermophysical property correlations (M2-T14).

Zero constant-conductivity approximations (Section 2.4).
Includes burnup- and porosity-dependent UO2 conductivity k(T, Bu, p) with a
fresh-vs-irradiated toggle (IAEA-TECDOC-1496 Sections 6.1.1.7 and 6.1.2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from CoolProp.CoolProp import PropsSI

# M4-T02 cited thermophysical correlation registry (re-exported for callers of this module).
from physics.materials.thermophysical_registry import (
    THERMOPHYSICAL_REGISTRY,
    PropertyEvaluation,
    SourceCoefficientsUnavailableError,
    ThermophysicalModel,
    ValidityFlag,
    evaluate_thermophysical_model,
    get_thermophysical_model,
)

__all__ = [
    "THERMOPHYSICAL_REGISTRY",
    "PropertyEvaluation",
    "SourceCoefficientsUnavailableError",
    "ThermophysicalModel",
    "ValidityFlag",
    "evaluate_thermophysical_model",
    "get_thermophysical_model",
]


@dataclass(frozen=True)
class CoolantTransportState:
    density_g_cm3: float
    thermal_conductivity_W_mK: float
    specific_heat_J_kgK: float
    viscosity_Pa_s: float
    enthalpy_J_kg: float
    saturation_temp_K: float | None
    citation: str


def uo2_thermal_conductivity_W_mK(
    temp_K: float,
    *,
    burnup_MWd_kgU: float = 0.0,
    porosity: float = 0.05,
    irradiated: bool = False,
) -> float:
    """IAEA-TECDOC-1496 Sec. 6.1.1.7 (Fink, 2000) & Sec. 6.1.2 (Lucuta) k(T, Bu, p) for UO2.

    Valid 298 K <= T <= 3120 K, 0 <= porosity < 0.25, burnup >= 0 MWd/kgU.
    """
    if not (298.0 <= temp_K <= 3120.0):
        raise ValueError(f"UO2 conductivity temperature {temp_K} K outside [298, 3120] K")
    if not (0.0 <= porosity < 0.25):
        raise ValueError(f"Porosity {porosity} outside [0.0, 0.25)")
    if burnup_MWd_kgU < 0.0:
        raise ValueError("Burnup must be non-negative")

    t = temp_K / 1000.0
    # Fink (2000) 95% TD reference converted to 100% TD (IAEA-TECDOC-1496 Sec. 6.1.1.7)
    k_95 = 100.0 / (7.5408 + 17.692 * t + 3.6142 * t**2) + (6400.0 / (t**2.5)) * math.exp(-16.35 / t)
    # Maxwell-Eucken porosity factor relative to 95% TD reference (p_ref = 0.05)
    f_p = (1.0 - porosity) / (1.0 + 0.5 * porosity)
    f_p_ref = (1.0 - 0.05) / (1.0 + 0.5 * 0.05)
    k_fresh = k_95 * (f_p / f_p_ref)

    if not irradiated or burnup_MWd_kgU == 0.0:
        return k_fresh

    # Lucuta dissolved & precipitated fission-product degradation factors (IAEA-TECDOC-1496 Sec. 6.1.2)
    beta_at_pct = burnup_MWd_kgU / 9.377  # approximate at% burnup
    fd = (1.09 / (beta_at_pct**3.265) + 0.0643 * math.sqrt(temp_K) / math.sqrt(beta_at_pct)) * math.atan(
        1.0 / (1.09 / (beta_at_pct**3.265) + 0.0643 * math.sqrt(temp_K) / math.sqrt(beta_at_pct))
    )
    fp = 1.0 + (0.019 * beta_at_pct) / ((3.0 - 0.019 * beta_at_pct) * (1.0 + math.exp(-(temp_K - 1200.0) / 100.0)))
    fr = 1.0 - 0.2 / (1.0 + math.exp((temp_K - 900.0) / 80.0))
    return k_fresh * fd * fp * fr


def zircaloy4_thermal_conductivity_W_mK(temp_K: float) -> float:
    """IAEA-TECDOC-1496 Section 6.2.1.4 Zircaloy-4 thermal conductivity [W/(m*K)]."""
    if not (293.0 <= temp_K <= 2098.0):
        raise ValueError(f"Zircaloy-4 temperature {temp_K} K outside [293, 2098] K")
    return 12.767 - 5.4348e-4 * temp_K + 8.9818e-6 * temp_K**2


def ss316_thermal_conductivity_W_mK(temp_K: float) -> float:
    """ASME BPVC Section II Part D / IAEA-TECDOC-1496 SS316 thermal conductivity [W/(m*K)]."""
    if not (293.0 <= temp_K <= 1648.0):
        raise ValueError(f"SS316 temperature {temp_K} K outside [293, 1648] K")
    return 9.248 + 1.571e-2 * temp_K


def coolprop_coolant_state(fluid: str, temp_K: float, pressure_MPa: float) -> CoolantTransportState:
    """Continuous (T, P) transport and thermodynamic properties via CoolProp 8.1.0."""
    p_Pa = max(pressure_MPa, 1e-6) * 1.0e6
    rho_g_cm3 = float(PropsSI("D", "T", temp_K, "P", p_Pa, fluid)) / 1000.0
    k = float(PropsSI("L", "T", temp_K, "P", p_Pa, fluid))
    cp = float(PropsSI("C", "T", temp_K, "P", p_Pa, fluid))
    mu = float(PropsSI("V", "T", temp_K, "P", p_Pa, fluid))
    h = float(PropsSI("H", "T", temp_K, "P", p_Pa, fluid))
    p_crit = float(PropsSI("Pcrit", fluid))
    t_sat: float | None = None
    if p_Pa < p_crit:
        try:
            t_sat = float(PropsSI("T", "P", p_Pa, "Q", 0, fluid))
        except ValueError:
            t_sat = None
    return CoolantTransportState(
        density_g_cm3=rho_g_cm3,
        thermal_conductivity_W_mK=k,
        specific_heat_J_kgK=cp,
        viscosity_Pa_s=mu,
        enthalpy_J_kg=h,
        saturation_temp_K=t_sat,
        citation=f"CoolProp 8.1.0 ({fluid})",
    )


def lbe_oecd_nea_2015_state(temp_K: float) -> CoolantTransportState:
    """OECD-NEA (2015, NEA No. 7268 Table 2.19.3) liquid LBE properties (400-1100 K)."""
    if not (400.0 <= temp_K <= 1100.0):
        raise ValueError(f"LBE temperature {temp_K} K outside [400, 1100] K")
    rho_g_cm3 = (11065.0 - 1.293 * temp_K) / 1000.0
    k = 3.284 + 1.617e-2 * temp_K - 2.305e-6 * temp_K**2
    cp = 164.8 - 3.94e-2 * temp_K + 1.25e-5 * temp_K**2 - 4.56e5 / (temp_K**2)
    mu = 4.94e-4 * math.exp(754.1 / temp_K)
    # OECD-NEA (2015) Eq. (2.55): h(T) - h(T_M,0) = integral of Eq. (2.51) cp(T) from T_M,0 = 398.0 K.
    # The cubic and inverse terms are the integrals of the T**2 and -1/T**2 terms of cp(T).
    h = (
        164.8 * (temp_K - 398.0)
        - 1.97e-2 * (temp_K**2 - 398.0**2)
        + (1.25e-5 / 3.0) * (temp_K**3 - 398.0**3)
        + 4.56e5 * (1.0 / temp_K - 1.0 / 398.0)
    )
    return CoolantTransportState(
        density_g_cm3=rho_g_cm3,
        thermal_conductivity_W_mK=k,
        specific_heat_J_kgK=cp,
        viscosity_Pa_s=mu,
        enthalpy_J_kg=h,
        saturation_temp_K=1943.0,
        citation="OECD-NEA (2015, NEA No. 7268 Chapter 2 Table 2.19.3)",
    )
