"""Explicit fuel-clad gap conductance (M4-T10).

Approved record GAP-CONDUCTANCE-CTF: Salko et al. (2023), CTF Theory Manual
Version 4.4, ORNL/SPR-2023/3125, Section 11.2, Eqs. (443)-(457), citing
Ross and Stoute (1962), Lanning and Hann (GAPCON-2) and Mikic/Todreas.

CTF prints the gap equations in US customary units. Evaluation is performed
in those cited units and converted to SI. Missing required gap inputs raise
MissingTHInputError; nothing is defaulted.

Unavailable / refused items (evaluation raises, no substitute):
- CTF Eq. (447) does not print the unit of Pint. GAPCON-THERMAL-2 (Beyer et
  al., 1975), the GAPCON lineage cited by CTF, states C = 1.98 exp(-0.000088 P)
  with P in psi. That unit is used and recorded.
- CTF Eq. (454) defines n only for Pint/HZ < 0.0001 and Pint/HZ > 0.01, and
  holds (Pint/HZ)^n = 0.01 for 0.001 < Pint/HZ < 0.01. The closed interval
  0.0001 <= Pint/HZ <= 0.001 is not defined and is refused.
- CTF Eq. (455) requires fuel roughness Rf > 5.738 microinches so that
  ln(Rf - 5.738) is defined. Smaller roughness is refused.
- Meyer hardness Eq. (700) is the Zircaloy correlation. Contact conductance
  for non-zirconium-alloy clad is refused.
- CTF Eq. (435) fill-gas pressure needs plenum volume and gas inventory.
  Those inputs are not in the design schema. Operating gap pressure must be
  supplied explicitly; cold fill pressure is not substituted.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from CoolProp.CoolProp import PropsSI

from physics.materials.thermophysical_registry import ValidityFlag
from physics.thermal_hydraulics.inputs import MissingTHInputError, require_gap_fill_gas

# Exact SI conversions used only at the CTF US-unit boundary.
_FT_M = 0.3048
_IN_M = 0.0254
_BTU_IT_J = 1055.05585262
_HR_S = 3600.0
_RANKINE_PER_KELVIN = 1.8
_PSI_PA = 6894.757293168
# k_SI / k_US for BTU/(hr ft F) -> W/(m K)
_K_US_TO_SI = _BTU_IT_J / (_HR_S * _FT_M * (5.0 / 9.0))
# H_SI / H_US for BTU/(hr ft^2 F) -> W/(m^2 K)
_H_US_TO_SI = _BTU_IT_J / (_HR_S * _FT_M * _FT_M * (5.0 / 9.0))

# CTF Section 11.2 constants, printed US units.
_JUMP_FACTOR = 1.845  # Eq. (445)
_CLOSED_GAP_ROUGHNESS_FACTOR = 1.8  # Section 11.2.1
_CLOSED_GAP_OFFSET_FT = 4.2e-7  # Eq. (446)
_DENOMINATOR_FLOOR_FT = 1.0e-6  # Section 11.2.1 numerical floor
_C_PREFACTOR = 1.98  # Eq. (447)
_C_EXPONENT_PER_PSI = 8.8e-5  # Eq. (447); Pint in psi per GAPCON-THERMAL-2
_JUMP_PREFACTOR = 2.0358e-5  # Eq. (449)
_A_HE_0 = 0.425  # Eq. (450)
_A_HE_SLOPE = 2.3e-4
_A_XE_0 = 0.749
_A_XE_SLOPE = 2.5e-4
_ACCOMMODATION_MW_SPAN = 128.0  # Eq. (451)
_CONTACT_PREFACTOR = 5.0  # Eq. (452)
_RF_LAMBDA_COEFF = 0.5285  # Eq. (455)
_RF_LAMBDA_OFFSET_MICROINCH = 5.738
_SIGMA_SB_US = 1.714e-9  # Eq. (457), BTU/(hr ft^2 R^4)

# CTF Table 20, K = a T_R^b, BTU/(hr ft F). Used for krypton because CoolProp
# 8.1.0 has no krypton thermal-conductivity model.
_CTF_TABLE20 = {
    "helium": (1.314e-3, 0.668, 4.003),
    "xenon": (1.395e-5, 0.872, 131.3),
    "argon": (1.31e-3, 0.701, 39.944),
    "krypton": (1.588e-5, 0.92331, 83.8),
    "hydrogen": (5.834e-4, 0.8213, 2.016),
    "nitrogen": (7.35e-5, 0.846, 28.8),
}
_COOLPROP_FILL_GAS = {
    "helium": "Helium",
    "xenon": "Xenon",
    "argon": "Argon",
    "hydrogen": "Hydrogen",
    "nitrogen": "Nitrogen",
}
_ZIRCONIUM_CLAD_IDS = frozenset(
    {
        "clad.zircaloy_2",
        "clad.zircaloy_4",
        "clad.zirlo",
        "clad.m5",
    }
)

GAP_CITATION = (
    "Salko et al. (2023), CTF Theory Manual Version 4.4, ORNL/SPR-2023/3125, "
    "Section 11.2, Eqs. (443)-(457)"
)


class GapModelError(ValueError):
    """Raised when the cited gap model cannot be evaluated."""


@dataclass(frozen=True)
class GapConductanceResult:
    """Gap conductance and its three CTF components, SI units."""

    h_gap_W_m2K: float
    h_gas_W_m2K: float
    h_contact_W_m2K: float
    h_rad_W_m2K: float
    gap_width_m: float
    gap_closed: bool
    k_gas_W_mK: float
    jump_distance_m: float
    citation: str
    out_of_validity_range: bool
    flags: tuple[ValidityFlag, ...]
    usable_for_final_margins: bool
    notes: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "h_gap_W_m2K": self.h_gap_W_m2K,
            "h_gas_W_m2K": self.h_gas_W_m2K,
            "h_contact_W_m2K": self.h_contact_W_m2K,
            "h_rad_W_m2K": self.h_rad_W_m2K,
            "gap_width_m": self.gap_width_m,
            "gap_closed": self.gap_closed,
            "k_gas_W_mK": self.k_gas_W_mK,
            "jump_distance_m": self.jump_distance_m,
            "citation": self.citation,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


def _require_number(name: str, value: Any, *, positive: bool = False) -> float:
    if value is None or isinstance(value, bool) or not isinstance(value, int | float):
        raise MissingTHInputError("fuel_clad_gap_conductance", (name,))
    number = float(value)
    if not math.isfinite(number):
        raise GapModelError(f"{name} must be finite")
    if positive and number <= 0.0:
        raise GapModelError(f"{name} must be > 0")
    return number


def _m_to_ft(x_m: float) -> float:
    return x_m / _FT_M


def _k_si_to_us(k_si: float) -> float:
    return k_si / _K_US_TO_SI


def _h_us_to_si(h_us: float) -> float:
    return h_us * _H_US_TO_SI


def _k_to_r(temp_K: float) -> float:
    return temp_K * _RANKINE_PER_KELVIN


def _mpa_to_psi(pressure_MPa: float) -> float:
    return pressure_MPa * 1.0e6 / _PSI_PA


def meyer_hardness_zircaloy_Pa(temp_K: float) -> float:
    """CTF Eq. (700), Meyer hardness of Zircaloy, N/m^2."""
    t = float(temp_K)
    return math.exp(26.03 - 0.02639 * t + 4.3502e-5 * t**2 - 2.5621e-8 * t**3)


def ctf_table20_conductivity_W_mK(species: str, temp_K: float) -> float:
    """CTF Table 20 fill-gas conductivity, converted to SI."""
    key = species.lower()
    if key not in _CTF_TABLE20:
        raise GapModelError(f"CTF Table 20 has no conductivity for fill gas {species!r}")
    a, b, _mw = _CTF_TABLE20[key]
    k_us = a * _k_to_r(temp_K) ** b
    return k_us * _K_US_TO_SI


def fill_gas_conductivity_W_mK(
    species: str, temp_K: float, pressure_MPa: float
) -> tuple[float, str, tuple[ValidityFlag, ...]]:
    """Helium and other CoolProp fill gases use CoolProp; krypton uses CTF Table 20."""
    key = species.lower()
    flags: list[ValidityFlag] = []
    if key in _COOLPROP_FILL_GAS:
        fluid = _COOLPROP_FILL_GAS[key]
        try:
            k = float(PropsSI("L", "T", temp_K, "P", pressure_MPa * 1.0e6, fluid))
        except Exception as exc:  # CoolProp domain error
            raise GapModelError(
                f"CoolProp {fluid} conductivity could not be evaluated: {exc}"
            ) from exc
        return k, f"CoolProp 8.1.0 {fluid}", tuple(flags)
    if key == "krypton":
        return (
            ctf_table20_conductivity_W_mK(key, temp_K),
            "CTF Theory Manual 4.4 Table 20 (CoolProp 8.1.0 has no krypton conductivity)",
            tuple(flags),
        )
    raise GapModelError(
        f"fill-gas species {species!r} is not a CTF Section 11 fill gas "
        "(helium, xenon, argon, krypton, hydrogen, nitrogen)"
    )


def _species_list(gas_species: Any) -> list[tuple[str, float]]:
    if isinstance(gas_species, str):
        return [(gas_species.lower(), 1.0)]
    if isinstance(gas_species, Sequence):
        items: list[tuple[str, float]] = []
        total = 0.0
        for entry in gas_species:
            if not isinstance(entry, Mapping):
                raise GapModelError("gas_species mixture entries must be objects")
            species = str(entry["species"]).lower()
            frac = _require_number("mole_fraction", entry.get("mole_fraction"), positive=True)
            items.append((species, frac))
            total += frac
        if abs(total - 1.0) > 1.0e-12:
            raise GapModelError(f"fill-gas mole fractions must sum to 1, got {total}")
        return items
    raise GapModelError("gas_species must be a species name or a mole-fraction list")


def mixture_conductivity_W_mK(
    composition: Sequence[tuple[str, float]],
    temp_K: float,
    pressure_MPa: float,
) -> tuple[float, tuple[str, ...]]:
    """CTF Eq. (448) mixture conductivity. Single-species mixtures skip mixing."""
    notes: list[str] = []
    conductivities: list[float] = []
    weights: list[float] = []
    fractions: list[float] = []
    for species, frac in composition:
        k, source, _flags = fill_gas_conductivity_W_mK(species, temp_K, pressure_MPa)
        if species not in _CTF_TABLE20:
            raise GapModelError(f"molecular weight is not cited for {species!r}")
        conductivities.append(k)
        weights.append(_CTF_TABLE20[species][2])
        fractions.append(frac)
        notes.append(f"{species} k from {source}")
    if len(composition) == 1:
        return conductivities[0], tuple(notes)

    k_us = [_k_si_to_us(k) for k in conductivities]
    n = len(composition)
    mix = 0.0
    for i in range(n):
        denom = 1.0
        for j in range(n):
            if i == j:
                continue
            mi, mj = weights[i], weights[j]
            phi = (
                (1.0 + math.sqrt(k_us[i] / k_us[j]) * (mi / mj) ** 0.25) ** 2
            ) / (2.0**1.5 * math.sqrt(1.0 + mi / mj))
            psi = phi * (
                1.0
                + 2.41 * ((mi - mj) * (mi - 0.142 * mj)) / (mi + mj) ** 2
            )
            denom += psi * fractions[j] / fractions[i]
        mix += k_us[i] / denom
    notes.append("mixture conductivity from CTF Eq. (448)")
    return mix * _K_US_TO_SI, tuple(notes)


def accommodation_coefficient(species: str, temp_K: float) -> float:
    """CTF Eqs. (450) and (451)."""
    t = float(temp_K)
    a_he = _A_HE_0 - _A_HE_SLOPE * t
    a_xe = _A_XE_0 - _A_XE_SLOPE * t
    key = species.lower()
    if key == "helium":
        return a_he
    if key == "xenon":
        return a_xe
    if key not in _CTF_TABLE20:
        raise GapModelError(f"accommodation coefficient is not defined for {species!r}")
    mj = _CTF_TABLE20[key][2]
    return ((a_xe - a_he) / _ACCOMMODATION_MW_SPAN) * mj + (
        a_he - 4.0 * (a_xe - a_he) / _ACCOMMODATION_MW_SPAN
    )


def temperature_jump_distance_m(
    *,
    k_gas_W_mK: float,
    mean_gas_temp_K: float,
    gap_pressure_MPa: float,
    composition: Sequence[tuple[str, float]],
) -> float:
    """CTF Eq. (449) sum of jump distances, converted from feet to metres."""
    k_us = _k_si_to_us(k_gas_W_mK)
    p_psia = _mpa_to_psi(gap_pressure_MPa)
    acc = 0.0
    for species, frac in composition:
        aj = accommodation_coefficient(species, mean_gas_temp_K)
        mj = _CTF_TABLE20[species][2]
        acc += aj * frac / math.sqrt(mj)
    jump_ft = _JUMP_PREFACTOR * k_us * math.sqrt(mean_gas_temp_K) / (p_psia * acc)
    return jump_ft * _FT_M


def _radiation_h_W_m2K(
    t_fuel_K: float,
    t_clad_K: float,
    emissivity_fuel: float,
    emissivity_clad: float,
    r_fuel_m: float,
    r_clad_inner_m: float,
) -> float:
    """CTF Eqs. (456) and (457), converted to SI."""
    if t_fuel_K == t_clad_K:
        # Limit of Eq. (456): 4 sigma T^3 / (1/ef + (Af/Ac)(1/ec - 1))
        tf_r = _k_to_r(t_fuel_K)
        q_over = (
            _SIGMA_SB_US
            * 4.0
            * tf_r**3
            / (
                1.0 / emissivity_fuel
                + (r_fuel_m / r_clad_inner_m) * (1.0 / emissivity_clad - 1.0)
            )
        )
        return _h_us_to_si(q_over)
    tf_r = _k_to_r(t_fuel_K)
    tc_r = _k_to_r(t_clad_K)
    q_us = _SIGMA_SB_US * (tf_r**4 - tc_r**4) / (
        1.0 / emissivity_fuel
        + (r_fuel_m / r_clad_inner_m) * (1.0 / emissivity_clad - 1.0)
    )
    h_us = q_us / (tf_r - tc_r)
    return _h_us_to_si(h_us)


def _contact_h_W_m2K(
    *,
    k_fuel_W_mK: float,
    k_clad_W_mK: float,
    roughness_fuel_m: float,
    roughness_clad_m: float,
    contact_pressure_MPa: float,
    clad_temp_K: float,
) -> float:
    """CTF Eqs. (452)-(455). Rf and Rc in inches; Rf in microinches for Eq. (455)."""
    hz = meyer_hardness_zircaloy_Pa(clad_temp_K)
    pint_Pa = contact_pressure_MPa * 1.0e6
    ratio = pint_Pa / hz
    if 0.0001 <= ratio <= 0.001:
        raise GapModelError(
            "source_coefficients_unavailable: CTF Eq. (454) does not define the "
            f"Mikic/Todreas exponent n for Pint/HZ = {ratio} in [0.0001, 0.001]"
        )
    if ratio < 0.0001:
        n = 0.5
        p_term = ratio**n
    elif ratio > 0.01:
        n = 1.0
        p_term = ratio**n
    else:
        # 0.001 < Pint/HZ < 0.01: CTF holds (Pint/HZ)^n = 0.01
        p_term = 0.01
    rf_in = roughness_fuel_m / _IN_M
    rc_in = roughness_clad_m / _IN_M
    rf_microinch = roughness_fuel_m / 2.54e-8
    if rf_microinch <= _RF_LAMBDA_OFFSET_MICROINCH:
        raise GapModelError(
            "CTF Eq. (455) requires fuel surface roughness > 5.738 microinches; "
            f"got {rf_microinch} microinches"
        )
    rf_over_lambda = math.exp(
        _RF_LAMBDA_COEFF * math.log(rf_microinch - _RF_LAMBDA_OFFSET_MICROINCH)
    )
    km = 2.0 * k_fuel_W_mK * k_clad_W_mK / (k_fuel_W_mK + k_clad_W_mK)
    # Eq. (452) is written for US conductivity and inch roughness. Convert km to
    # BTU/(hr ft F) and roughness to inches, evaluate H in US units, convert back.
    km_us = _k_si_to_us(km)
    h_us = (
        _CONTACT_PREFACTOR
        * km_us
        / math.sqrt(rf_in**2 + rc_in**2)
        * p_term
        * rf_over_lambda
    )
    return _h_us_to_si(h_us)


def evaluate_gap_conductance(
    design: Mapping[str, Any],
    *,
    gap_width_m: float,
    fuel_surface_temp_K: float,
    clad_inner_temp_K: float,
    gap_pressure_MPa: float,
    fuel_outer_radius_m: float,
    clad_inner_radius_m: float,
    k_fuel_W_mK: float,
    k_clad_W_mK: float,
    clad_material_id: str,
    contact_pressure_MPa: float | None = None,
) -> GapConductanceResult:
    """Evaluate CTF gap conductance. Required design gap inputs are never defaulted."""
    gap = require_gap_fill_gas(design)
    width = _require_number("gap_width_m", gap_width_m)
    if width < 0.0:
        raise GapModelError("gap_width_m must be >= 0")
    t_f = _require_number("fuel_surface_temp_K", fuel_surface_temp_K, positive=True)
    t_c = _require_number("clad_inner_temp_K", clad_inner_temp_K, positive=True)
    p_gap = _require_number("gap_pressure_MPa", gap_pressure_MPa, positive=True)
    r_f = _require_number("fuel_outer_radius_m", fuel_outer_radius_m, positive=True)
    r_ci = _require_number("clad_inner_radius_m", clad_inner_radius_m, positive=True)
    k_f = _require_number("k_fuel_W_mK", k_fuel_W_mK, positive=True)
    k_c = _require_number("k_clad_W_mK", k_clad_W_mK, positive=True)
    r_fuel_rough = _require_number(
        "thermal_hydraulics.gap_fill_gas.fuel_surface_roughness_m",
        gap.get("fuel_surface_roughness_m"),
    )
    r_clad_rough = _require_number(
        "thermal_hydraulics.gap_fill_gas.clad_surface_roughness_m",
        gap.get("clad_surface_roughness_m"),
    )
    eps_f = _require_number(
        "thermal_hydraulics.gap_fill_gas.fuel_emissivity", gap.get("fuel_emissivity")
    )
    eps_c = _require_number(
        "thermal_hydraulics.gap_fill_gas.clad_emissivity", gap.get("clad_emissivity")
    )
    if contact_pressure_MPa is None:
        contact_pressure_MPa = gap.get("contact_pressure_MPa")

    composition = _species_list(gap["gas_species"])
    t_gas = 0.5 * (t_f + t_c)
    k_gas, mix_notes = mixture_conductivity_W_mK(composition, t_gas, p_gap)
    jump_m = temperature_jump_distance_m(
        k_gas_W_mK=k_gas,
        mean_gas_temp_K=t_gas,
        gap_pressure_MPa=p_gap,
        composition=composition,
    )
    r1_ft = _m_to_ft(r_fuel_rough)
    r2_ft = _m_to_ft(r_clad_rough)
    tg_ft = _m_to_ft(width)
    jump_ft = _m_to_ft(jump_m)
    closed = width < _CLOSED_GAP_ROUGHNESS_FACTOR * (r_fuel_rough + r_clad_rough)
    k_us = _k_si_to_us(k_gas)
    notes = list(mix_notes)
    notes.append(
        "CTF Eq. (447) Pint unit is not printed in ORNL/SPR-2023/3125; "
        "GAPCON-THERMAL-2 states P in psi for the same 8.8e-5 coefficient"
    )
    flags: list[ValidityFlag] = []

    if closed:
        if contact_pressure_MPa is None:
            raise MissingTHInputError(
                "fuel_clad_gap_conductance",
                ("thermal_hydraulics.gap_fill_gas.contact_pressure_MPa",),
            )
        pint_psi = _mpa_to_psi(float(contact_pressure_MPa))
        c_factor = _C_PREFACTOR * math.exp(-_C_EXPONENT_PER_PSI * pint_psi)
        denom = (
            _CLOSED_GAP_ROUGHNESS_FACTOR * (c_factor * (r1_ft + r2_ft) + jump_ft)
            - _CLOSED_GAP_OFFSET_FT
        )
        if denom < _DENOMINATOR_FLOOR_FT:
            denom = _DENOMINATOR_FLOOR_FT
            notes.append("CTF closed-gap denominator floor 1e-6 ft applied as printed")
        h_gas = _h_us_to_si(k_us / denom)
        notes.append("closed gap: CTF Eq. (446)")
    else:
        h_gas = _h_us_to_si(k_us / (tg_ft + _JUMP_FACTOR * jump_ft))
        notes.append("open gap: CTF Eq. (445)")

    h_contact = 0.0
    if closed:
        if clad_material_id not in _ZIRCONIUM_CLAD_IDS:
            raise GapModelError(
                "source_coefficients_unavailable: CTF Meyer hardness Eq. (700) is "
                f"the Zircaloy correlation; contact conductance for {clad_material_id!r} "
                "is refused"
            )
        if float(contact_pressure_MPa) > 0.0:
            h_contact = _contact_h_W_m2K(
                k_fuel_W_mK=k_f,
                k_clad_W_mK=k_c,
                roughness_fuel_m=r_fuel_rough,
                roughness_clad_m=r_clad_rough,
                contact_pressure_MPa=float(contact_pressure_MPa),
                clad_temp_K=t_c,
            )
            notes.append("contact: CTF Eqs. (452)-(455)")
        else:
            notes.append("closed gap with contact_pressure_MPa = 0; H_contact = 0")

    h_rad = _radiation_h_W_m2K(t_f, t_c, eps_f, eps_c, r_f, r_ci)
    h_gap = h_gas + h_contact + h_rad
    flagged = bool(flags)
    return GapConductanceResult(
        h_gap_W_m2K=h_gap,
        h_gas_W_m2K=h_gas,
        h_contact_W_m2K=h_contact,
        h_rad_W_m2K=h_rad,
        gap_width_m=width,
        gap_closed=closed,
        k_gas_W_mK=k_gas,
        jump_distance_m=jump_m,
        citation=GAP_CITATION,
        out_of_validity_range=flagged,
        flags=tuple(flags),
        usable_for_final_margins=not flagged,
        notes=tuple(notes),
    )
