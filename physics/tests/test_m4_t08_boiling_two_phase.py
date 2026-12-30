"""M4-T08 tests: boiling regime map, boiling correlations, two-phase flow relations."""

from __future__ import annotations

import math

import pytest
from CoolProp.CoolProp import AbstractState, PropsSI

from physics.thermal_hydraulics import build_th_mesh
from physics.thermal_hydraulics.boiling import (
    B1_ID,
    B2_ID,
    B3_ID,
    BoilingCorrelationUnavailableError,
    bergles_rohsenow_onb_heat_flux,
    bergles_rohsenow_onb_superheat_K,
    chen_inverse_martinelli,
    chen_reynolds_factor_F,
    chen_saturated_boiling,
    chen_suppression_factor_S,
    evaluate_boiling_zone,
    identify_boiling_regime,
    thom_subcooled_heat_flux,
    thom_wall_superheat_K,
)
from physics.thermal_hydraulics.two_phase import (
    CHEXAL_ID,
    FRIEDEL_ID,
    FT_TO_M,
    PSI_TO_PA,
    SAHA_ID,
    TwoPhaseUnavailableError,
    chexal_lellouche_void_fraction,
    equilibrium_quality,
    friedel_two_phase_multiplier,
    saha_zuber_osv,
    solve_channel_boiling,
    two_phase_mixture_density,
)

# EPRI NP-3989-SR Revision 1, Appendix A, Table A-1. Units: psia, ft, ft/s.
EPRI_TABLE_A1 = (
    (1, 14.7, 0.05, 5.0, 10.0, 1.2037, 0.5979, 0.5361),
    (2, 1000.0, 0.05, 5.0, 10.0, 1.1116, 0.1410, 0.5947),
    (3, 1000.0, 1.0, 5.0, 10.0, 1.1119, 0.2234, 0.5914),
    (4, 14.7, 1.0, 5.0, 10.0, 1.1922, 0.9054, 0.5323),
    (5, 14.7, 1.0, -5.0, -10.0, 1.0400, 5.1172, 0.9538),
    (6, 1000.0, 1.0, -5.0, -10.0, 1.0498, 4.8444, 0.9171),
    (7, 1000.0, 0.05, -5.0, -10.0, 1.2948, 1.8775, 0.5700),
    (8, 14.7, 0.05, -5.0, -10.0, 1.3036, 4.6590, 0.6714),
)


def _water_sat(pressure_Pa: float) -> dict[str, float]:
    def sat(q: int, key: str) -> float:
        return float(PropsSI(key, "P", pressure_Pa, "Q", q, "Water"))

    return {
        "rho_f": sat(0, "D"),
        "rho_g": sat(1, "D"),
        "mu_f": sat(0, "V"),
        "mu_g": sat(1, "V"),
        "sigma": sat(0, "I"),
        "k_f": sat(0, "L"),
        "cp_f": sat(0, "C"),
        "h_f": sat(0, "H"),
        "h_g": sat(1, "H"),
        "T_sat": sat(0, "T"),
    }


def test_equilibrium_quality_definition() -> None:
    assert equilibrium_quality(1.2e6, 1.0e6, 2.0e6) == pytest.approx(0.1)


def test_bergles_rohsenow_matches_approved_si_formula() -> None:
    # Approved record B1: q = 1082 * P[bar]^1.156 * (1.8*dT)^(2.16/P[bar]^0.0234)
    p_bar = 70.0
    dt = 5.0
    expected = 1082.0 * p_bar**1.156 * (1.8 * dt) ** (2.16 / p_bar**0.0234)
    res = bergles_rohsenow_onb_heat_flux(p_bar * 1.0e5, dt)
    assert res.value == pytest.approx(expected, rel=1e-12)
    assert res.correlation_id == B1_ID
    assert res.usable_for_final_margins


def test_bergles_rohsenow_inversion_round_trip() -> None:
    q = bergles_rohsenow_onb_heat_flux(7.0e6, 4.0).value
    dt = bergles_rohsenow_onb_superheat_K(7.0e6, q).value
    assert dt == pytest.approx(4.0, rel=1e-10)


def test_bergles_rohsenow_out_of_range_flagged() -> None:
    res = bergles_rohsenow_onb_heat_flux(15.5e6, 2.0)
    assert res.value is not None
    assert res.out_of_validity_range
    assert not res.usable_for_final_margins
    assert res.flags[0].variable == "pressure_MPa"


def test_bergles_rohsenow_d2o_refused() -> None:
    with pytest.raises(BoilingCorrelationUnavailableError):
        bergles_rohsenow_onb_heat_flux(7.0e6, 2.0, coolant_id="D2O")


def test_thom_matches_approved_si_formula() -> None:
    # Approved record B2: q = 1e6 * (dT/22.65)^2 * exp(2*P[MPa]/8.7)
    p_mpa = 7.0
    dt = 10.0
    expected = 1.0e6 * (dt / 22.65) ** 2 * math.exp(2.0 * p_mpa / 8.7)
    res = thom_subcooled_heat_flux(p_mpa * 1.0e6, dt)
    assert res.value == pytest.approx(expected, rel=1e-12)
    assert res.correlation_id == B2_ID


def test_thom_inversion_round_trip() -> None:
    q = thom_subcooled_heat_flux(7.0e6, 8.0).value
    dt = thom_wall_superheat_K(7.0e6, q).value
    assert dt == pytest.approx(8.0, rel=1e-12)


def test_thom_below_range_flagged_and_evaluated() -> None:
    res = thom_subcooled_heat_flux(3.0e6, 8.0)
    assert res.value is not None and res.value > 0.0
    assert res.out_of_validity_range
    assert not res.usable_for_final_margins


def test_chen_F_and_S_match_ctf_curve_fits() -> None:
    # CTF Eq. (525): F = 1 for 1/Xtt < 0.1; otherwise 2.34 (1/Xtt + 0.213)^0.736
    assert chen_reynolds_factor_F(0.05) == 1.0
    inv = 1.0
    assert chen_reynolds_factor_F(inv) == pytest.approx(2.34 * (inv + 0.213) ** 0.736)
    # CTF Eq. (507)
    assert chen_suppression_factor_S(10.0) == pytest.approx(1.0 / (1.0 + 0.12 * 10.0**1.14))
    assert chen_suppression_factor_S(40.0) == pytest.approx(1.0 / (1.0 + 0.42 * 40.0**0.78))
    assert chen_suppression_factor_S(60.0) == 0.1


def test_chen_martinelli_matches_ctf_eq_527() -> None:
    x, rho_f, rho_g, mu_f, mu_g = 0.1, 740.0, 36.5, 9.1e-5, 1.89e-5
    expected = (x / (1.0 - x)) ** 0.9 * (rho_f / rho_g) ** 0.5 * (mu_g / mu_f) ** 0.1
    assert chen_inverse_martinelli(x, rho_f, rho_g, mu_f, mu_g) == pytest.approx(expected)


def test_chen_saturated_wall_temperature_above_saturation() -> None:
    res = chen_saturated_boiling(
        pressure_Pa=7.0e6,
        heat_flux_W_m2=4.0e5,
        mass_flux_kg_m2_s=1500.0,
        hydraulic_diameter_m=0.012,
        quality=0.10,
    )
    assert res.correlation_id == B3_ID
    assert res.value is not None
    assert res.value > res.details["T_sat_K"]
    # 7 MPa is outside the original Chen range. The 7-15.5 MPa printed page was not verified.
    assert res.out_of_validity_range
    assert not res.usable_for_final_margins


def test_chen_outside_original_and_extension_flagged() -> None:
    res = chen_saturated_boiling(
        pressure_Pa=5.0e6,
        heat_flux_W_m2=3.0e5,
        mass_flux_kg_m2_s=1200.0,
        hydraulic_diameter_m=0.012,
        quality=0.08,
    )
    assert res.value is not None
    assert res.out_of_validity_range
    assert not res.usable_for_final_margins
    high = chen_saturated_boiling(
        pressure_Pa=8.0e6,
        heat_flux_W_m2=3.0e5,
        mass_flux_kg_m2_s=1200.0,
        hydraulic_diameter_m=0.012,
        quality=0.08,
    )
    assert any(f.flag == "unverified_range_extension" for f in high.flags)
    assert not high.usable_for_final_margins


def test_chen_d2o_refused() -> None:
    with pytest.raises(BoilingCorrelationUnavailableError):
        chen_saturated_boiling(
            pressure_Pa=7.0e6,
            heat_flux_W_m2=3.0e5,
            mass_flux_kg_m2_s=1200.0,
            hydraulic_diameter_m=0.012,
            quality=0.1,
            coolant_id="D2O",
        )


def test_regime_map_four_states() -> None:
    assert identify_boiling_regime(equilibrium_quality=-0.1, onb=False, heat_flux_W_m2=1e5) == (
        "single_phase_liquid"
    )
    assert identify_boiling_regime(equilibrium_quality=-0.05, onb=True, heat_flux_W_m2=4e5) == (
        "subcooled_boiling"
    )
    assert identify_boiling_regime(equilibrium_quality=0.1, onb=True, heat_flux_W_m2=4e5) == (
        "saturated_boiling"
    )
    assert (
        identify_boiling_regime(
            equilibrium_quality=0.1, onb=True, heat_flux_W_m2=2.0e6, chf_W_m2=1.5e6
        )
        == "post_CHF"
    )
    assert (
        identify_boiling_regime(
            equilibrium_quality=-0.02, onb=True, heat_flux_W_m2=4e5, post_chf=True
        )
        == "post_CHF"
    )


def test_post_chf_wall_temperature_not_evaluated() -> None:
    zone = evaluate_boiling_zone(
        axial_zone=0,
        coolant_id="H2O",
        pressure_Pa=7.0e6,
        heat_flux_W_m2=2.0e6,
        mass_flux_kg_m2_s=1500.0,
        hydraulic_diameter_m=0.012,
        equilibrium_quality=0.1,
        bulk_enthalpy_J_kg=1.4e6,
        chf_W_m2=1.0e6,
    )
    assert zone.regime == "post_CHF"
    assert zone.T_wall_K is None
    assert not zone.usable_for_final_margins


def test_d2o_boiling_zone_refused() -> None:
    zone = evaluate_boiling_zone(
        axial_zone=0,
        coolant_id="D2O",
        pressure_Pa=7.0e6,
        heat_flux_W_m2=4.0e5,
        mass_flux_kg_m2_s=1500.0,
        hydraulic_diameter_m=0.012,
        equilibrium_quality=-0.05,
        bulk_enthalpy_J_kg=1.2e6,
    )
    assert zone.regime == "unavailable"
    assert zone.T_wall_K is None
    assert any("H2O only" in n for n in zone.notes)


def test_saha_zuber_low_and_high_peclet() -> None:
    sat = _water_sat(7.0e6)
    h_fg = sat["h_g"] - sat["h_f"]
    low = saha_zuber_osv(
        heat_flux_W_m2=5.0e5,
        mass_flux_kg_m2_s=200.0,
        hydraulic_diameter_m=0.01,
        cp_f_J_kgK=sat["cp_f"],
        k_f_W_mK=sat["k_f"],
        h_fg_J_kg=h_fg,
        t_sat_K=sat["T_sat"],
        bulk_temperature_K=sat["T_sat"] - 20.0,
    )
    assert low.peclet <= 70000.0
    assert low.regime == "thermally_controlled"
    assert low.delta_T_sub_OSV_K == pytest.approx(5.0e5 * 0.01 / (455.0 * sat["k_f"]))
    high = saha_zuber_osv(
        heat_flux_W_m2=5.0e5,
        mass_flux_kg_m2_s=2000.0,
        hydraulic_diameter_m=0.012,
        cp_f_J_kgK=sat["cp_f"],
        k_f_W_mK=sat["k_f"],
        h_fg_J_kg=h_fg,
        t_sat_K=sat["T_sat"],
        bulk_temperature_K=sat["T_sat"] - 5.0,
    )
    assert high.peclet > 70000.0
    assert high.regime == "hydrodynamically_controlled"
    assert high.delta_T_sub_OSV_K == pytest.approx(5.0e5 / (0.0065 * 2000.0 * sat["cp_f"]))
    # Original 1974 ranges were not retrieved.
    assert high.flags[0].correlation == SAHA_ID
    assert not high.usable_for_final_margins


def test_saha_zuber_d2o_refused() -> None:
    with pytest.raises(TwoPhaseUnavailableError):
        saha_zuber_osv(
            heat_flux_W_m2=5.0e5,
            mass_flux_kg_m2_s=1000.0,
            hydraulic_diameter_m=0.01,
            cp_f_J_kgK=4000.0,
            k_f_W_mK=0.6,
            h_fg_J_kg=1.5e6,
            t_sat_K=560.0,
            bulk_temperature_K=540.0,
            coolant_id="D2O",
        )


@pytest.mark.parametrize("case", EPRI_TABLE_A1, ids=[f"epri_A1_case_{c[0]}" for c in EPRI_TABLE_A1])
def test_chexal_lellouche_reproduces_epri_table_a1(case: tuple) -> None:
    _n, p_psia, d_ft, jf, jg, co, vgj, alpha = case
    p = p_psia * PSI_TO_PA
    sat = _water_sat(p)
    p_crit = float(AbstractState("HEOS", "Water").p_critical())
    res = chexal_lellouche_void_fraction(
        pressure_Pa=p,
        hydraulic_diameter_m=d_ft * FT_TO_M,
        superficial_liquid_velocity_m_s=jf * FT_TO_M,
        superficial_vapor_velocity_m_s=jg * FT_TO_M,
        rho_f=sat["rho_f"],
        rho_g=sat["rho_g"],
        mu_f=sat["mu_f"],
        mu_g=sat["mu_g"],
        sigma=sat["sigma"],
        p_crit_Pa=p_crit,
    )
    assert res.void_fraction is not None
    # CoolProp properties differ from the 1986 EPRI property routines; Table A-1
    # is reproduced within 0.005 absolute void fraction and 0.01 in Co.
    assert res.distribution_parameter_C0 == pytest.approx(co, abs=0.01)
    assert res.drift_velocity_m_s / FT_TO_M == pytest.approx(vgj, rel=0.03)
    assert res.void_fraction == pytest.approx(alpha, abs=0.005)
    assert any("1986" in n for n in res.notes)
    assert any("EPRI NP-3989-SR Revision 1 (1986)" in n for n in res.notes)
    assert not any(f.flag == "approval_record_citation_mismatch_pending_signoff" for f in res.flags)
    assert res.usable_for_final_margins
    assert res.details and CHEXAL_ID


def test_chexal_vertical_lwr_steam_water_mismatch_flag_is_lifted() -> None:
    sat = _water_sat(7.0e6)
    p_crit = float(AbstractState("HEOS", "Water").p_critical())
    res = chexal_lellouche_void_fraction(
        pressure_Pa=7.0e6,
        hydraulic_diameter_m=0.012,
        superficial_liquid_velocity_m_s=1.0,
        superficial_vapor_velocity_m_s=1.0,
        rho_f=sat["rho_f"],
        rho_g=sat["rho_g"],
        mu_f=sat["mu_f"],
        mu_g=sat["mu_g"],
        sigma=sat["sigma"],
        p_crit_Pa=p_crit,
        coolant_id="H2O",
        vertical=True,
    )
    assert res.void_fraction is not None
    assert any("EPRI NP-3989-SR Revision 1 (1986)" in n for n in res.notes)
    assert any("2026-12-29" in n for n in res.notes)
    assert not any(f.flag == "approval_record_citation_mismatch_pending_signoff" for f in res.flags)
    assert res.usable_for_final_margins


def test_chexal_d2o_refused() -> None:
    with pytest.raises(TwoPhaseUnavailableError):
        chexal_lellouche_void_fraction(
            pressure_Pa=7.0e6,
            hydraulic_diameter_m=0.012,
            superficial_liquid_velocity_m_s=1.0,
            superficial_vapor_velocity_m_s=1.0,
            rho_f=800.0,
            rho_g=40.0,
            mu_f=1e-4,
            mu_g=2e-5,
            sigma=0.02,
            p_crit_Pa=21.0e6,
            coolant_id="D2O",
        )


def test_friedel_matches_iaea_equations() -> None:
    sat = _water_sat(7.0e6)
    x = 0.10
    g = 1000.0
    d = 0.012
    res = friedel_two_phase_multiplier(
        quality=x,
        mass_flux_kg_m2_s=g,
        hydraulic_diameter_m=d,
        rho_f=sat["rho_f"],
        rho_g=sat["rho_g"],
        mu_f=sat["mu_f"],
        mu_g=sat["mu_g"],
        sigma=sat["sigma"],
        geometry="pipe",
        relative_roughness=0.0,
    )
    assert res.phi_lo_squared is not None and res.phi_lo_squared > 1.0
    # Recompute IAEA Eqs. (571)-(575) from the returned friction factors.
    f_lo = res.details["f_lo"]
    f_go = res.details["f_go"]
    rho_f, rho_g = sat["rho_f"], sat["rho_g"]
    mu_f, mu_g, sigma = sat["mu_f"], sat["mu_g"], sat["sigma"]
    rho = 1.0 / (x / rho_g + (1.0 - x) / rho_f)
    e_term = (1.0 - x) ** 2 + x**2 * (f_go / f_lo) * (rho_f / rho_g)
    f_term = x**0.78 * (1.0 - x) ** 0.224
    h_term = (rho_f / rho_g) ** 0.91 * (mu_g / mu_f) ** 0.19 * (1.0 - mu_g / mu_f) ** 0.7
    fr = g**2 / (9.80665 * d * rho**2)
    we = g**2 * d / (rho * sigma)
    expected = e_term + 3.24 * f_term * h_term / (fr**0.045 * we**0.035)
    assert res.phi_lo_squared == pytest.approx(expected, rel=1e-12)
    assert res.dp_dz_tp_Pa_m == pytest.approx(res.phi_lo_squared * res.dp_dz_lo_Pa_m)
    assert res.usable_for_final_margins


def test_friedel_viscosity_ratio_flagged() -> None:
    res = friedel_two_phase_multiplier(
        quality=0.1,
        mass_flux_kg_m2_s=500.0,
        hydraulic_diameter_m=0.01,
        rho_f=900.0,
        rho_g=1.0,
        mu_f=0.2,
        mu_g=1.0e-5,
        sigma=0.05,
        geometry="pipe",
        relative_roughness=0.0,
    )
    assert res.details["mu_l_over_mu_g"] >= 1000.0
    assert any(f.correlation == FRIEDEL_ID and f.variable == "mu_l_over_mu_g" for f in res.flags)
    assert not res.usable_for_final_margins


def test_boiling_channel_regime_map_and_two_phase_outputs() -> None:
    from physics.tests.test_m4_t05_forced_convection import (
        COSINE_SHAPE,
        _hex_pin_design,
        _power_field,
    )

    mesh = build_th_mesh(_hex_pin_design(), axial_zones=10)
    channel_id = mesh.columns[0].channel_id
    # High channel power and a near-saturation inlet so the channel crosses boiling regimes.
    power = _power_field(mesh, {c.channel_id: 180.0e3 for c in mesh.columns}, COSINE_SHAPE)
    result = solve_channel_boiling(
        mesh,
        power,
        channel_id,
        coolant_id="H2O",
        mass_flow_kg_s=0.25,
        inlet_temperature_K=540.0,
        inlet_pressure_Pa=7.0e6,
    )
    assert len(result.regime_map) == 10
    assert set(result.regime_map) <= {
        "single_phase_liquid",
        "subcooled_boiling",
        "saturated_boiling",
        "post_CHF",
        "unavailable",
    }
    assert "saturated_boiling" in result.regime_map or "subcooled_boiling" in result.regime_map
    assert any(z["equilibrium_quality"] is not None for z in result.details["zones"])
    # CHF was not supplied, so post-CHF is not identified from a CHF correlation.
    assert "post_CHF" not in result.regime_map
    assert any("M4-T11" in n for n in result.notes)
    # Saha-Zuber ranges were not retrieved, so the channel is not usable for final margins.
    assert result.usable_for_final_margins is False


def test_mixture_density_is_void_weighted_not_homogeneous() -> None:
    rho = two_phase_mixture_density(0.4, 740.0, 36.5)
    assert rho == pytest.approx(0.4 * 36.5 + 0.6 * 740.0)
    homogeneous = 1.0 / (0.1 / 36.5 + 0.9 / 740.0)
    assert rho != pytest.approx(homogeneous)
