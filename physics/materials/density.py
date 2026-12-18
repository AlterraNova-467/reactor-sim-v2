"""Cited (T, P)-dependent density correlations with physical validity bounds (M2-T14).

Enforces Section 2.4 rules:
- UI input envelope: 0 < T <= 5000 K and 0 <= P <= 50 MPa (hard reject outside).
- Physical validity bounds per material correlation:
  - Exceeding a physical bound warns and offers:
    1) clamp (tagged verification_status='extrapolated')
    2) manual_override (per-design override tagged 'unverified_user_override' + extrapolated=True;
       never creates a new material)
    3) cancel
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from CoolProp.CoolProp import PropsSI

UI_MIN_TEMP_K = 0.0
UI_MAX_TEMP_K = 5000.0
UI_MIN_PRESSURE_MPA = 0.0
UI_MAX_PRESSURE_MPA = 50.0

OutOfBoundsPolicy = Literal["warn", "clamp", "manual_override", "cancel"]


class OutOfBoundsWarningError(ValueError):
    """Raised when (T, P) is inside the UI envelope but outside cited physical bounds."""

    def __init__(
        self,
        material_id: str,
        correlation_id: str,
        temp_K: float,
        pressure_MPa: float,
        valid_temp_range_K: tuple[float, float],
        valid_pressure_range_MPa: tuple[float, float],
    ) -> None:
        self.material_id = material_id
        self.correlation_id = correlation_id
        self.temp_K = temp_K
        self.pressure_MPa = pressure_MPa
        self.valid_temp_range_K = valid_temp_range_K
        self.valid_pressure_range_MPa = valid_pressure_range_MPa
        self.choices = ("clamp", "manual_override", "cancel")
        super().__init__(
            f"Material {material_id!r} ({correlation_id}) requested at T={temp_K} K, P={pressure_MPa} MPa "
            f"exceeds physical validity bounds T={valid_temp_range_K} K, P={valid_pressure_range_MPa} MPa. "
            "Allowed actions: clamp (Extrapolated), manual_override (Unverified/Extrapolated per-design override), or cancel."
        )


@dataclass(frozen=True)
class DensityEvaluation:
    """Result of evaluating a cited density correlation."""

    material_id: str
    correlation_id: str
    density_g_cm3: float | None
    requested_temp_K: float
    requested_pressure_MPa: float
    evaluated_temp_K: float | None
    evaluated_pressure_MPa: float | None
    verification_status: str
    extrapolated: bool
    clamped: bool
    is_per_design_override: bool
    cancelled: bool
    citation: str
    notes: str = ""


def _coolprop_density_g_cm3(fluid: str, temp_K: float, pressure_MPa: float) -> float:
    pressure_Pa = max(pressure_MPa, 1e-6) * 1.0e6
    rho_kg_m3 = float(PropsSI("D", "T", temp_K, "P", pressure_Pa, fluid))
    return rho_kg_m3 / 1000.0


def _solid_linear_expansion(rho_ref: float, t_ref: float, alpha_1_K: float) -> Callable[[float, float], float]:
    def _fn(temp_K: float, _pressure_MPa: float) -> float:
        factor = 1.0 + alpha_1_K * (temp_K - t_ref)
        return rho_ref / (factor ** 3)

    return _fn


def _uo2_iaea_1496(temp_K: float, _pressure_MPa: float, rho_293: float = 10.96) -> float:
    """IAEA-TECDOC-1496 Section 6.1.1.10 solid UO2 density via Martin (1988) thermal expansion."""
    if temp_K <= 923.0:
        l_ratio = 9.9734e-1 + 9.802e-6 * temp_K - 2.705e-10 * temp_K**2 + 4.391e-13 * temp_K**3
    else:
        l_ratio = 9.9672e-1 + 1.179e-5 * temp_K - 2.429e-9 * temp_K**2 + 1.219e-12 * temp_K**3
    return rho_293 / (l_ratio**3)


def _sodium_anl_re_95_2(temp_K: float, _pressure_MPa: float) -> float:
    """ANL-RE-95/2 (Fink & Leibowitz, 1995) Eq. 2.2.1 saturated liquid sodium density."""
    tc = 2503.7
    rho_c = 219.0
    tau = max(1.0 - temp_K / tc, 1e-9)
    rho_kg_m3 = rho_c + 275.32 * tau + 511.58 * (tau**0.5)
    return rho_kg_m3 / 1000.0


@dataclass(frozen=True)
class RegisteredCorrelation:
    correlation_id: str
    evaluator: Callable[[float, float], float]
    citation: str


CORRELATION_REGISTRY: dict[str, RegisteredCorrelation] = {
    # CoolProp 8.1.0 fluids
    "coolprop_h2o": RegisteredCorrelation("coolprop_h2o", lambda t, p: _coolprop_density_g_cm3("Water", t, p), "CoolProp 8.1.0 IAPWS-95 / IAPWS-IF97 Water"),
    "coolprop_d2o": RegisteredCorrelation("coolprop_d2o", lambda t, p: _coolprop_density_g_cm3("HeavyWater", t, p), "CoolProp 8.1.0 IAPWS HeavyWater"),
    "coolprop_he": RegisteredCorrelation("coolprop_he", lambda t, p: _coolprop_density_g_cm3("Helium", t, p), "CoolProp 8.1.0 Helium EOS"),
    "coolprop_co2": RegisteredCorrelation("coolprop_co2", lambda t, p: _coolprop_density_g_cm3("CarbonDioxide", t, p), "CoolProp 8.1.0 Span-Wagner CO2 EOS"),
    # Liquid metals and molten salts
    "sodium_anl_re_95_2_liquid": RegisteredCorrelation("sodium_anl_re_95_2_liquid", _sodium_anl_re_95_2, "Fink and Leibowitz (1995, ANL-RE-95/2 Eq. 2.2.1)"),
    "lead_oecd_nea_2015_liquid": RegisteredCorrelation("lead_oecd_nea_2015_liquid", lambda t, _p: (11441.0 - 1.2795 * t) / 1000.0, "OECD-NEA (2015, NEA No. 7268 Eq. 2.29)"),
    "lbe_oecd_nea_2015_liquid": RegisteredCorrelation("lbe_oecd_nea_2015_liquid", lambda t, _p: (11096.0 - 1.3236 * t) / 1000.0, "OECD-NEA (2015, NEA No. 7268 Eq. 2.30)"),
    "nak78_foust_1972_liquid": RegisteredCorrelation("nak78_foust_1972_liquid", lambda t, _p: (937.3 - 0.2365 * t) / 1000.0, "Foust (1972, Sodium-NaK Engineering Handbook Vol. 1)"),
    "flibe_ornl_2006_liquid": RegisteredCorrelation("flibe_ornl_2006_liquid", lambda t, _p: (2413.0 - 0.488 * t) / 1000.0, "Williams et al. (2006, ORNL/TM-2006/12 Table 3)"),
    "flinak_ornl_2006_liquid": RegisteredCorrelation("flinak_ornl_2006_liquid", lambda t, _p: (2579.3 - 0.624 * t) / 1000.0, "Williams et al. (2006, ORNL/TM-2006/12 Table 3)"),
    "flibe_uf4_ornl_2316_liquid": RegisteredCorrelation("flibe_uf4_ornl_2316_liquid", lambda t, _p: (2494.0 - 0.488 * t) / 1000.0, "Cantor et al. (1968, ORNL-TM-2316 Table 2.2)"),
    # Fuels (solids)
    "uo2_iaea_1496_solid": RegisteredCorrelation("uo2_iaea_1496_solid", _uo2_iaea_1496, "IAEA-TECDOC-1496 (2006, Section 6.1.1.10)"),
    "mox_carbajo_2001_solid": RegisteredCorrelation("mox_carbajo_2001_solid", lambda t, p: _uo2_iaea_1496(t, p, rho_293=11.00), "Carbajo et al. (2001, J. Nucl. Mater. 299:181-198)"),
    "un_hayes_1990_solid": RegisteredCorrelation("un_hayes_1990_solid", _solid_linear_expansion(14.31, 298.0, 8.6e-6), "Hayes, Thomas, and Peddicord (1990, J. Nucl. Mater. 171:262-308)"),
    "uc_linear_expansion_solid": RegisteredCorrelation("uc_linear_expansion_solid", _solid_linear_expansion(13.63, 298.0, 11.2e-6), "Storms (1967, The Refractory Carbides)"),
    "u10zr_metallic_solid": RegisteredCorrelation("u10zr_metallic_solid", _solid_linear_expansion(15.88, 298.0, 17.6e-6), "Hofman, Walters, and Bauer (1997, Prog. Nucl. Energy 31:83-110)"),
    "triso_uco_solid": RegisteredCorrelation("triso_uco_solid", _solid_linear_expansion(10.92, 293.6, 10.5e-6), "INL/EXT-10-18097 / IAEA-TECDOC-1674"),
    "triso_buffer_solid": RegisteredCorrelation("triso_buffer_solid", _solid_linear_expansion(1.05, 293.6, 5.0e-6), "IAEA-TECDOC-1674 Table 2-1"),
    "triso_pyc_solid": RegisteredCorrelation("triso_pyc_solid", _solid_linear_expansion(1.90, 293.6, 5.5e-6), "IAEA-TECDOC-1674 Table 2-1"),
    "sic_snead_2007_solid": RegisteredCorrelation("sic_snead_2007_solid", _solid_linear_expansion(3.20, 293.6, 4.4e-6), "Snead et al. (2007, J. Nucl. Mater. 371:329-377)"),
    # Clad & structure
    "zircaloy_iaea_1496_solid": RegisteredCorrelation("zircaloy_iaea_1496_solid", _solid_linear_expansion(6.56, 293.6, 6.0e-6), "IAEA-TECDOC-1496 (2006, Section 6.2.1)"),
    "ss304_asme_solid": RegisteredCorrelation("ss304_asme_solid", _solid_linear_expansion(8.03, 293.6, 17.3e-6), "ASME BPVC Section II Part D Table TE-1"),
    "ss316_asme_solid": RegisteredCorrelation("ss316_asme_solid", _solid_linear_expansion(8.00, 293.6, 16.5e-6), "ASME BPVC Section II Part D Table TE-1"),
    "rpv_steel_asme_solid": RegisteredCorrelation("rpv_steel_asme_solid", _solid_linear_expansion(7.85, 293.6, 13.0e-6), "ASME BPVC Section II Part D Table TE-1 Group 1"),
    "ht9_leibowitz_1988_solid": RegisteredCorrelation("ht9_leibowitz_1988_solid", _solid_linear_expansion(7.874, 293.6, 11.8e-6), "Leibowitz and Blomquist (1988, Int. J. Thermophys. 9:873-883)"),
    "inconel_718_asme_solid": RegisteredCorrelation("inconel_718_asme_solid", _solid_linear_expansion(8.19, 293.6, 13.5e-6), "ASME BPVC Section II Part D Table TE-4"),
    "inconel_600_asme_solid": RegisteredCorrelation("inconel_600_asme_solid", _solid_linear_expansion(8.47, 293.6, 13.8e-6), "ASME BPVC Section II Part D Table TE-4"),
    "hastelloy_n_ornl_solid": RegisteredCorrelation("hastelloy_n_ornl_solid", _solid_linear_expansion(8.86, 293.6, 12.6e-6), "ORNL-4541 / ASME SB-575"),
    # Solid moderators, absorbers, reflectors
    "graphite_iaea_1154_solid": RegisteredCorrelation("graphite_iaea_1154_solid", _solid_linear_expansion(1.77, 293.6, 4.5e-6), "IAEA-TECDOC-1154 Section 3"),
    "zrh_simnad_1981_solid": RegisteredCorrelation("zrh_simnad_1981_solid", _solid_linear_expansion(5.61, 293.6, 11.0e-6), "Simnad (1981, Nucl. Eng. Des. 64:403-422)"),
    "be_tprc_solid": RegisteredCorrelation("be_tprc_solid", _solid_linear_expansion(1.848, 293.6, 11.5e-6), "TPRC Vol. 12 (Touloukian et al., 1970)"),
    "beo_tprc_solid": RegisteredCorrelation("beo_tprc_solid", _solid_linear_expansion(3.01, 293.6, 8.0e-6), "TPRC Vol. 13 (Touloukian et al., 1970)"),
    "yh2_shivprasad_2020_solid": RegisteredCorrelation("yh2_shivprasad_2020_solid", _solid_linear_expansion(4.29, 293.6, 10.2e-6), "Shivprasad et al. (2020, J. Alloys Compd. 826:153955)"),
    "b4c_iaea_1496_solid": RegisteredCorrelation("b4c_iaea_1496_solid", _solid_linear_expansion(2.52, 293.6, 5.6e-6), "IAEA-TECDOC-1496 Section 6.3"),
    "ag_in_cd_matpro_solid": RegisteredCorrelation("ag_in_cd_matpro_solid", _solid_linear_expansion(10.17, 293.6, 22.5e-6), "NUREG/CR-6150 MATPRO Section 4.13"),
    "gd2o3_iaea_1496_solid": RegisteredCorrelation("gd2o3_iaea_1496_solid", _solid_linear_expansion(7.407, 298.0, 8.5e-6), "IAEA-TECDOC-1496 Section 6.1.3.3"),
    "hafnium_iaea_1496_solid": RegisteredCorrelation("hafnium_iaea_1496_solid", _solid_linear_expansion(13.31, 293.6, 5.9e-6), "IAEA-TECDOC-1496 Section 6.3.1"),
    "zrb2_crc_solid": RegisteredCorrelation("zrb2_crc_solid", _solid_linear_expansion(6.09, 298.0, 6.8e-6), "CRC Handbook Section 4"),
    "pyrex_corning_solid": RegisteredCorrelation("pyrex_corning_solid", _solid_linear_expansion(2.23, 293.6, 3.3e-6), "PNNL-15870 Rev. 2 Mat #156 / CRC"),
    "er2o3_crc_solid": RegisteredCorrelation("er2o3_crc_solid", _solid_linear_expansion(8.64, 298.0, 7.6e-6), "CRC Handbook Section 4"),
    "cadmium_crc_solid": RegisteredCorrelation("cadmium_crc_solid", _solid_linear_expansion(8.65, 293.6, 30.8e-6), "CRC Handbook Section 4"),
    "eu2o3_crc_solid": RegisteredCorrelation("eu2o3_crc_solid", _solid_linear_expansion(7.42, 298.0, 7.8e-6), "CRC Handbook Section 4"),
    "lead_solid_tprc": RegisteredCorrelation("lead_solid_tprc", _solid_linear_expansion(11.35, 293.6, 28.9e-6), "TPRC Vol. 12"),
    "tungsten_tprc_solid": RegisteredCorrelation("tungsten_tprc_solid", _solid_linear_expansion(19.30, 293.6, 4.5e-6), "TPRC Vol. 12"),
    "zirconium_tprc_solid": RegisteredCorrelation("zirconium_tprc_solid", _solid_linear_expansion(6.52, 293.6, 5.7e-6), "TPRC Vol. 12"),
}


def validate_ui_tp_envelope(temp_K: float, pressure_MPa: float) -> None:
    """Reject inputs outside the Section 2.4 UI envelope (0-5000 K, 0-50 MPa)."""
    if not (UI_MIN_TEMP_K < temp_K <= UI_MAX_TEMP_K):
        raise ValueError(
            f"Temperature {temp_K} K is outside allowed UI range (0, {UI_MAX_TEMP_K}] K (Section 2.4)."
        )
    if not (UI_MIN_PRESSURE_MPA <= pressure_MPa <= UI_MAX_PRESSURE_MPA):
        raise ValueError(
            f"Pressure {pressure_MPa} MPa is outside allowed UI range [0, {UI_MAX_PRESSURE_MPA}] MPa (Section 2.4)."
        )


def evaluate_material_density(
    record: dict[str, Any],
    temp_K: float,
    pressure_MPa: float,
    *,
    policy: OutOfBoundsPolicy = "warn",
    manual_density_g_cm3: float | None = None,
) -> DensityEvaluation:
    """Evaluate density for a catalog material record at (T [K], P [MPa])."""
    validate_ui_tp_envelope(temp_K, pressure_MPa)

    material_id = str(record["material_id"])
    corr_id = str(record["density_correlation"]["correlation_id"])
    if corr_id not in CORRELATION_REGISTRY:
        raise KeyError(f"Unregistered density correlation {corr_id!r} for material {material_id!r}")
    reg = CORRELATION_REGISTRY[corr_id]

    t_min, t_max = float(record["valid_temp_range_K"][0]), float(record["valid_temp_range_K"][1])
    p_min, p_max = float(record["valid_pressure_range_MPa"][0]), float(record["valid_pressure_range_MPa"][1])

    in_bounds = (t_min <= temp_K <= t_max) and (p_min <= pressure_MPa <= p_max)
    nominal_rho = float(record["nominal_density_g_cm3"]["value"])
    nominal_t = float(record["nominal_temp_K"]["value"])

    def _eval_scaled(t_val: float, p_val: float) -> float:
        raw = reg.evaluator(t_val, p_val)
        # For solid correlations shared across multiple nominal densities (e.g. IG-110 vs GR-280, SiC/SiC vs CVD SiC),
        # scale relative to the catalog record's cited nominal density at nominal_temp_K.
        if corr_id.endswith(("_solid", "_tprc")):
            ref = reg.evaluator(nominal_t, p_val)
            if ref > 0.0:
                return nominal_rho * (raw / ref)
        return raw

    if in_bounds:
        rho = _eval_scaled(temp_K, pressure_MPa)
        return DensityEvaluation(
            material_id=material_id,
            correlation_id=corr_id,
            density_g_cm3=rho,
            requested_temp_K=temp_K,
            requested_pressure_MPa=pressure_MPa,
            evaluated_temp_K=temp_K,
            evaluated_pressure_MPa=pressure_MPa,
            verification_status="verified",
            extrapolated=False,
            clamped=False,
            is_per_design_override=False,
            cancelled=False,
            citation=reg.citation,
        )

    if policy == "warn":
        raise OutOfBoundsWarningError(
            material_id, corr_id, temp_K, pressure_MPa, (t_min, t_max), (p_min, p_max)
        )
    if policy == "cancel":
        return DensityEvaluation(
            material_id=material_id,
            correlation_id=corr_id,
            density_g_cm3=None,
            requested_temp_K=temp_K,
            requested_pressure_MPa=pressure_MPa,
            evaluated_temp_K=None,
            evaluated_pressure_MPa=None,
            verification_status="verified",
            extrapolated=False,
            clamped=False,
            is_per_design_override=False,
            cancelled=True,
            citation=reg.citation,
            notes="Cancelled by user after out-of-bounds warning.",
        )
    if policy == "clamp":
        t_clamped = min(max(temp_K, t_min), t_max)
        p_clamped = min(max(pressure_MPa, p_min), p_max)
        rho = _eval_scaled(t_clamped, p_clamped)
        return DensityEvaluation(
            material_id=material_id,
            correlation_id=corr_id,
            density_g_cm3=rho,
            requested_temp_K=temp_K,
            requested_pressure_MPa=pressure_MPa,
            evaluated_temp_K=t_clamped,
            evaluated_pressure_MPa=p_clamped,
            verification_status="extrapolated",
            extrapolated=True,
            clamped=True,
            is_per_design_override=False,
            cancelled=False,
            citation=reg.citation,
            notes=f"Clamped to cited physical bounds T=[{t_min}, {t_max}] K, P=[{p_min}, {p_max}] MPa.",
        )
    if policy == "manual_override":
        if manual_density_g_cm3 is None or manual_density_g_cm3 <= 0.0:
            raise ValueError("manual_override requires a positive manual_density_g_cm3.")
        return DensityEvaluation(
            material_id=material_id,
            correlation_id=corr_id,
            density_g_cm3=float(manual_density_g_cm3),
            requested_temp_K=temp_K,
            requested_pressure_MPa=pressure_MPa,
            evaluated_temp_K=temp_K,
            evaluated_pressure_MPa=pressure_MPa,
            verification_status="unverified_user_override",
            extrapolated=True,
            clamped=False,
            is_per_design_override=True,
            cancelled=False,
            citation="User per-design manual density override (not a new catalog material; Section 2.4)",
            notes="Tagged Unverified/Extrapolated per Section 2.4 no-hand-defined-materials rule.",
        )
    raise ValueError(f"Unknown out-of-bounds policy {policy!r}")
