"""Cited linear thermal expansion used by radial conduction and gap width (M4-T10).

Gap width follows cited thermal expansion (M4 ticket plan M4-T10; Rev 5 NN-46).
CTF Theory Manual 4.4 Section 11.1.1 uses a constant fuel expansion coefficient
1e-5 1/K; that constant is not used here. UO2 expansion is the IAEA-TECDOC-1496
Martin (1988) length ratio already used by physics/materials/density.py.
Zircaloy diametral expansion is IAEA-TECDOC-1496 Section 6.2.1.5 Eq. (4).
Other catalog solids use the cited linear expansion coefficient already encoded
in the M2 density correlation for that material.

Out-of-range points are evaluated with the cited expression and flagged
out_of_validity_range with usable_for_final_margins = False. Missing required
inputs raise; nothing is defaulted.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from physics.materials.density import CORRELATION_REGISTRY
from physics.materials.thermophysical_registry import ValidityFlag

# IAEA-TECDOC-1496 Section 6.1.1.3 Eqs. (1) and (2); same coefficients as
# density._uo2_iaea_1496, written as L(T)/L_273.
_UO2_L_OVER_L273_LOW = (9.9734e-1, 9.802e-6, -2.705e-10, 4.391e-13)
_UO2_L_OVER_L273_HIGH = (9.9672e-1, 1.179e-5, -2.429e-9, 1.219e-12)
UO2_EXPANSION_RANGE_K = (273.0, 3120.0)
UO2_EXPANSION_CITATION = (
    "IAEA-TECDOC-1496 (2006) Section 6.1.1.3, Martin (1988) linear thermal "
    "expansion of solid UO2, Eqs. (1) and (2)"
)

# IAEA-TECDOC-1496 Section 6.2.1.5 Eq. (4), diametral, orientation unknown.
# (dL/L)_Diam = -2.128e-3 + 7.092e-6 T, zero at 300 K.
ZIRCALOY_DIAMETRAL_RANGE_K = (300.0, 1083.0)
ZIRCALOY_EXPANSION_CITATION = (
    "IAEA-TECDOC-1496 (2006) Section 6.2.1.5 Eq. (4), Zircaloy cladding "
    "diametral thermal expansion, alpha phase, orientation unknown"
)

# Cited linear coefficients already stored in density.CORRELATION_REGISTRY
# via _solid_linear_expansion(rho_ref, t_ref, alpha). Values are not re-derived.
_LINEAR_ALPHA_FROM_DENSITY: dict[str, tuple[float, float, str]] = {
    "un_hayes_1990_solid": (8.6e-6, 298.0, "Hayes, Thomas, and Peddicord (1990)"),
    "uc_linear_expansion_solid": (11.2e-6, 298.0, "Storms (1967)"),
    "u10zr_metallic_solid": (17.6e-6, 298.0, "Hofman, Walters, and Bauer (1997)"),
    "triso_uco_solid": (10.5e-6, 293.6, "INL/EXT-10-18097 / IAEA-TECDOC-1674"),
    "triso_buffer_solid": (5.0e-6, 293.6, "IAEA-TECDOC-1674 Table 2-1"),
    "triso_pyc_solid": (5.5e-6, 293.6, "IAEA-TECDOC-1674 Table 2-1"),
    "sic_snead_2007_solid": (4.4e-6, 293.6, "Snead et al. (2007)"),
    "zircaloy_iaea_1496_solid": (6.0e-6, 293.6, "IAEA-TECDOC-1496 Section 6.2.1"),
    "ss304_asme_solid": (17.3e-6, 293.6, "ASME BPVC Section II Part D Table TE-1"),
    "ss316_asme_solid": (16.5e-6, 293.6, "ASME BPVC Section II Part D Table TE-1"),
    "ht9_leibowitz_1988_solid": (11.8e-6, 293.6, "Leibowitz and Blomquist (1988)"),
    "inconel_718_asme_solid": (13.5e-6, 293.6, "ASME BPVC Section II Part D Table TE-4"),
    "graphite_iaea_1154_solid": (4.5e-6, 293.6, "IAEA-TECDOC-1154 Section 3"),
}


class MissingExpansionInputError(ValueError):
    """Raised when a required thermal-expansion input is absent."""


@dataclass(frozen=True)
class ExpansionEvaluation:
    """Length ratio L(T)/L(T_ref) with validity flags."""

    length_ratio: float
    temp_K: float
    reference_temp_K: float
    model_id: str
    citation: str
    out_of_validity_range: bool
    flags: tuple[ValidityFlag, ...]
    usable_for_final_margins: bool
    notes: tuple[str, ...] = ()


def _require_finite(name: str, value: Any) -> float:
    if value is None or isinstance(value, bool) or not isinstance(value, int | float):
        raise MissingExpansionInputError(
            f"{name} is required for thermal expansion; missing inputs are never defaulted"
        )
    number = float(value)
    if not math.isfinite(number):
        raise MissingExpansionInputError(f"{name} must be a finite number")
    return number


def uo2_length_over_l273(temp_K: float) -> float:
    """IAEA-TECDOC-1496 Section 6.1.1.3 L(T)/L_273."""
    t = float(temp_K)
    if t < 923.0:
        a0, a1, a2, a3 = _UO2_L_OVER_L273_LOW
    else:
        a0, a1, a2, a3 = _UO2_L_OVER_L273_HIGH
    return a0 + a1 * t + a2 * t**2 + a3 * t**3


def zircaloy_diametral_strain(temp_K: float) -> float:
    """IAEA-TECDOC-1496 Section 6.2.1.5 Eq. (4), strain relative to 300 K."""
    return -2.128e-3 + 7.092e-6 * float(temp_K)


def _flag_range(
    model_id: str, temp_K: float, valid: tuple[float, float]
) -> list[ValidityFlag]:
    if valid[0] <= temp_K <= valid[1]:
        return []
    return [ValidityFlag(model_id, "temperature_K", float(temp_K), valid)]


def evaluate_uo2_expansion(
    temp_K: float, *, reference_temp_K: float
) -> ExpansionEvaluation:
    """UO2 radial expansion L(T)/L(T_ref) from the Martin length ratio."""
    t = _require_finite("temp_K", temp_K)
    t_ref = _require_finite("reference_temp_K", reference_temp_K)
    flags = _flag_range("uo2_iaea_1496_alpha", t, UO2_EXPANSION_RANGE_K)
    flags.extend(_flag_range("uo2_iaea_1496_alpha", t_ref, UO2_EXPANSION_RANGE_K))
    ratio = uo2_length_over_l273(t) / uo2_length_over_l273(t_ref)
    flagged = bool(flags)
    return ExpansionEvaluation(
        length_ratio=ratio,
        temp_K=t,
        reference_temp_K=t_ref,
        model_id="uo2_iaea_1496_alpha",
        citation=UO2_EXPANSION_CITATION,
        out_of_validity_range=flagged,
        flags=tuple(flags),
        usable_for_final_margins=not flagged,
        notes=("length ratio uses L(T)/L_273 divided by L(T_ref)/L_273",),
    )


def evaluate_zircaloy_diametral_expansion(
    temp_K: float, *, reference_temp_K: float
) -> ExpansionEvaluation:
    """Zircaloy diametral expansion from IAEA Eq. (4)."""
    t = _require_finite("temp_K", temp_K)
    t_ref = _require_finite("reference_temp_K", reference_temp_K)
    flags = _flag_range("zircaloy_iaea_1496_diametral_alpha", t, ZIRCALOY_DIAMETRAL_RANGE_K)
    flags.extend(
        _flag_range("zircaloy_iaea_1496_diametral_alpha", t_ref, ZIRCALOY_DIAMETRAL_RANGE_K)
    )
    # Eq. (4) is strain relative to 300 K. Length ratio relative to T_ref:
    # L(T)/L(T_ref) = (1 + eps(T)) / (1 + eps(T_ref)).
    ratio = (1.0 + zircaloy_diametral_strain(t)) / (1.0 + zircaloy_diametral_strain(t_ref))
    flagged = bool(flags)
    notes = (
        (
            "IAEA-TECDOC-1496 Section 6.2.1.5 states that diametral equations for the "
            "alpha-beta transition and beta phase are not recommended; points outside "
            "300-1083 K are evaluated with Eq. (4) and flagged."
        ),
    )
    return ExpansionEvaluation(
        length_ratio=ratio,
        temp_K=t,
        reference_temp_K=t_ref,
        model_id="zircaloy_iaea_1496_diametral_alpha",
        citation=ZIRCALOY_EXPANSION_CITATION,
        out_of_validity_range=flagged,
        flags=tuple(flags),
        usable_for_final_margins=not flagged,
        notes=notes,
    )


def evaluate_catalog_linear_expansion(
    density_correlation_id: str,
    temp_K: float,
    *,
    reference_temp_K: float,
    valid_temp_range_K: tuple[float, float] | None = None,
) -> ExpansionEvaluation:
    """Length ratio from the cited linear alpha encoded in the density correlation."""
    if density_correlation_id not in _LINEAR_ALPHA_FROM_DENSITY:
        raise MissingExpansionInputError(
            f"no cited linear thermal expansion is registered for density correlation "
            f"{density_correlation_id!r}"
        )
    if density_correlation_id not in CORRELATION_REGISTRY:
        raise KeyError(f"unregistered density correlation {density_correlation_id!r}")
    alpha, t_nom, citation = _LINEAR_ALPHA_FROM_DENSITY[density_correlation_id]
    t = _require_finite("temp_K", temp_K)
    t_ref = _require_finite("reference_temp_K", reference_temp_K)
    flags: list[ValidityFlag] = []
    if valid_temp_range_K is not None:
        flags.extend(_flag_range(density_correlation_id, t, valid_temp_range_K))
        flags.extend(_flag_range(density_correlation_id, t_ref, valid_temp_range_K))
    ratio = (1.0 + alpha * (t - t_nom)) / (1.0 + alpha * (t_ref - t_nom))
    flagged = bool(flags)
    return ExpansionEvaluation(
        length_ratio=ratio,
        temp_K=t,
        reference_temp_K=t_ref,
        model_id=density_correlation_id,
        citation=citation,
        out_of_validity_range=flagged,
        flags=tuple(flags),
        usable_for_final_margins=not flagged,
        notes=(f"linear alpha {alpha} 1/K relative to catalog reference {t_nom} K",),
    )


def evaluate_material_expansion(
    material_record: dict[str, Any],
    temp_K: float,
    *,
    reference_temp_K: float,
    radial_zircaloy: bool = False,
) -> ExpansionEvaluation:
    """Dispatch cited expansion for a catalog material record."""
    material_id = str(material_record["material_id"])
    corr_id = str(material_record["density_correlation"]["correlation_id"])
    t_range = None
    if "valid_temp_range_K" in material_record:
        t_range = (
            float(material_record["valid_temp_range_K"][0]),
            float(material_record["valid_temp_range_K"][1]),
        )
    if material_id == "fuel.uo2" or corr_id == "uo2_iaea_1496_solid":
        return evaluate_uo2_expansion(temp_K, reference_temp_K=reference_temp_K)
    if radial_zircaloy and corr_id == "zircaloy_iaea_1496_solid":
        return evaluate_zircaloy_diametral_expansion(
            temp_K, reference_temp_K=reference_temp_K
        )
    return evaluate_catalog_linear_expansion(
        corr_id,
        temp_K,
        reference_temp_K=reference_temp_K,
        valid_temp_range_K=t_range,
    )
