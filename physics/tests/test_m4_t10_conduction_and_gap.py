"""M4-T10 radial conduction and fuel-clad gap conductance tests."""

from __future__ import annotations

import math

import pytest

from physics.materials.thermal_expansion import (
    evaluate_uo2_expansion,
    evaluate_zircaloy_diametral_expansion,
    uo2_length_over_l273,
    zircaloy_diametral_strain,
)
from physics.materials.thermophysical_registry import evaluate_thermophysical_model
from physics.thermal_hydraulics.conduction import (
    analytic_cylinder_temperature_K,
    solve_pin_radial_conduction,
    solve_triso_multilayer_conduction,
    solve_verification_cylinder_constant_k,
)
from physics.thermal_hydraulics.gap import (
    GapModelError,
    ctf_table20_conductivity_W_mK,
    evaluate_gap_conductance,
    meyer_hardness_zircaloy_Pa,
)
from physics.thermal_hydraulics.inputs import MissingTHInputError

# Explicit test inputs. These are declared test values, not defaults.
_GAP_DESIGN = {
    "thermal_hydraulics": {
        "gap_fill_gas": {
            "gas_species": "helium",
            "cold_fill_pressure_MPa": 2.0,
            "fill_temperature_K": 293.15,
            "fuel_surface_roughness_m": 1.0e-6,
            "clad_surface_roughness_m": 5.0e-7,
            "fuel_emissivity": 0.8,
            "clad_emissivity": 0.7,
            "contact_pressure_MPa": 0.0,
        }
    }
}


def test_analytic_cylinder_verification_matches_finite_volume() -> None:
    r_o = 0.004
    q = 3.0e8
    k = 3.5
    t_s = 600.0
    result = solve_verification_cylinder_constant_k(
        outer_radius_m=r_o,
        volumetric_heat_W_m3=q,
        conductivity_W_mK=k,
        surface_temp_K=t_s,
        n_nodes=40,
    )
    for r, t in zip(result.r_m, result.temp_K, strict=True):
        analytic = analytic_cylinder_temperature_K(
            r,
            outer_radius_m=r_o,
            surface_temp_K=t_s,
            volumetric_heat_W_m3=q,
            conductivity_W_mK=k,
        )
        assert t == pytest.approx(analytic, rel=2.0e-3, abs=0.2)
    q_prime = q * math.pi * r_o**2
    assert result.fuel_center_K - t_s == pytest.approx(q_prime / (4.0 * math.pi * k), rel=5.0e-3)


def test_uo2_expansion_matches_iaea_table1() -> None:
    # IAEA-TECDOC-1496 Section 6.1.1.3 Table 1: dL/L = 0.730 percent at 1000 K.
    ratio = uo2_length_over_l273(1000.0)
    assert (ratio - 1.0) * 100.0 == pytest.approx(0.730, abs=0.01)
    ev = evaluate_uo2_expansion(1000.0, reference_temp_K=273.0)
    assert ev.length_ratio == pytest.approx(ratio / uo2_length_over_l273(273.0))
    assert (ratio - 1.0) * 100.0 == pytest.approx(0.730, abs=0.01)
    assert ev.usable_for_final_margins
    hot = evaluate_uo2_expansion(3200.0, reference_temp_K=293.15)
    assert hot.out_of_validity_range
    assert hot.usable_for_final_margins is False
    assert hot.length_ratio == pytest.approx(
        uo2_length_over_l273(3200.0) / uo2_length_over_l273(293.15)
    )


def test_zircaloy_diametral_expansion_zero_at_300k() -> None:
    assert zircaloy_diametral_strain(300.0) == pytest.approx(0.0, abs=1.0e-6)
    ev = evaluate_zircaloy_diametral_expansion(600.0, reference_temp_K=300.0)
    expected = 1.0 + zircaloy_diametral_strain(600.0)
    assert ev.length_ratio == pytest.approx(expected)
    outside = evaluate_zircaloy_diametral_expansion(1200.0, reference_temp_K=300.0)
    assert outside.out_of_validity_range
    assert outside.usable_for_final_margins is False


def test_gap_missing_inputs_raise() -> None:
    with pytest.raises(MissingTHInputError):
        evaluate_gap_conductance(
            {"thermal_hydraulics": {}},
            gap_width_m=8.0e-5,
            fuel_surface_temp_K=800.0,
            clad_inner_temp_K=620.0,
            gap_pressure_MPa=2.0,
            fuel_outer_radius_m=0.0041,
            clad_inner_radius_m=0.00418,
            k_fuel_W_mK=3.0,
            k_clad_W_mK=16.0,
            clad_material_id="clad.zircaloy_4",
        )


def test_open_gap_helium_conductance_positive_and_components() -> None:
    result = evaluate_gap_conductance(
        _GAP_DESIGN,
        gap_width_m=8.0e-5,
        fuel_surface_temp_K=900.0,
        clad_inner_temp_K=620.0,
        gap_pressure_MPa=2.5,
        fuel_outer_radius_m=0.00409575,
        clad_inner_radius_m=0.0041783,
        k_fuel_W_mK=3.2,
        k_clad_W_mK=16.5,
        clad_material_id="clad.zircaloy_4",
    )
    assert result.gap_closed is False
    assert result.h_contact_W_m2K == 0.0
    assert result.h_gas_W_m2K > 0.0
    assert result.h_rad_W_m2K > 0.0
    assert result.h_gap_W_m2K == pytest.approx(
        result.h_gas_W_m2K + result.h_contact_W_m2K + result.h_rad_W_m2K
    )
    assert result.jump_distance_m > 0.0
    # Jump distances increase the effective gap, so h_gas < k_gas / t_gap.
    assert result.h_gas_W_m2K < result.k_gas_W_mK / result.gap_width_m


def test_ctf_table20_helium_matches_cited_expression() -> None:
    temp_K = 600.0
    t_r = temp_K * 1.8
    k_us = 1.314e-3 * t_r**0.668
    k_si = k_us * (1055.05585262 / (3600.0 * 0.3048 * (5.0 / 9.0)))
    assert ctf_table20_conductivity_W_mK("helium", temp_K) == pytest.approx(k_si)


def test_meyer_hardness_matches_ctf_eq_700() -> None:
    t = 650.0
    expected = math.exp(26.03 - 0.02639 * t + 4.3502e-5 * t**2 - 2.5621e-8 * t**3)
    assert meyer_hardness_zircaloy_Pa(t) == pytest.approx(expected)


def test_closed_gap_requires_contact_pressure_and_zirconium_clad() -> None:
    design = {
        "thermal_hydraulics": {
            "gap_fill_gas": {
                "gas_species": "helium",
                "cold_fill_pressure_MPa": 2.0,
                "fill_temperature_K": 293.15,
                "fuel_surface_roughness_m": 1.0e-6,
                "clad_surface_roughness_m": 5.0e-7,
                "fuel_emissivity": 0.8,
                "clad_emissivity": 0.7,
            }
        }
    }
    with pytest.raises(MissingTHInputError):
        evaluate_gap_conductance(
            design,
            gap_width_m=1.0e-6,
            fuel_surface_temp_K=900.0,
            clad_inner_temp_K=620.0,
            gap_pressure_MPa=2.5,
            fuel_outer_radius_m=0.0041,
            clad_inner_radius_m=0.00418,
            k_fuel_W_mK=3.2,
            k_clad_W_mK=16.5,
            clad_material_id="clad.zircaloy_4",
        )
    design["thermal_hydraulics"]["gap_fill_gas"]["contact_pressure_MPa"] = 5.0
    with pytest.raises(GapModelError, match="Zircaloy"):
        evaluate_gap_conductance(
            design,
            gap_width_m=1.0e-6,
            fuel_surface_temp_K=900.0,
            clad_inner_temp_K=620.0,
            gap_pressure_MPa=2.5,
            fuel_outer_radius_m=0.0041,
            clad_inner_radius_m=0.00418,
            k_fuel_W_mK=3.2,
            k_clad_W_mK=16.5,
            clad_material_id="clad.ss316",
        )


def test_pin_conduction_uses_temperature_dependent_k_and_gap() -> None:
    result = solve_pin_radial_conduction(
        fuel_outer_radius_m=0.00409575,
        clad_inner_radius_m=0.0041783,
        clad_outer_radius_m=0.0047498,
        linear_heat_W_m=18000.0,
        clad_outer_temp_K=600.0,
        fuel_material_id="fuel.uo2",
        clad_material_id="clad.zircaloy_4",
        porosity=0.05,
        burnup_MWd_kgU=0.0,
        irradiated=False,
        fabrication_temp_K=293.15,
        n_fuel_nodes=12,
        n_clad_nodes=4,
        temperature_tolerance_K=0.05,
        max_iterations=40,
        design=_GAP_DESIGN,
        gap_pressure_MPa=2.5,
    )
    assert result.fuel_center_K > result.fuel_surface_K > result.clad_inner_K
    assert result.gap is not None
    assert result.gap.h_gap_W_m2K > 0.0
    # Conductivity is not constant across the fuel (NN-46).
    fuel_k = result.k_W_mK[:12]
    assert max(fuel_k) - min(fuel_k) > 0.05
    k_center = evaluate_thermophysical_model(
        "uo2_iaea_1496_k_T_Bu_p",
        result.temp_K[0],
        porosity=0.05,
        burnup_MWd_kgU=0.0,
        irradiated=False,
    )
    assert fuel_k[0] == pytest.approx(k_center.value, rel=1.0e-6)
    assert result.gap_width_m is not None
    assert result.gap_width_m != pytest.approx(0.0041783 - 0.00409575)


def test_pin_conduction_missing_porosity_or_gap_pressure_raises() -> None:
    kwargs = {
        "fuel_outer_radius_m": 0.00409575,
        "clad_inner_radius_m": 0.0041783,
        "clad_outer_radius_m": 0.0047498,
        "linear_heat_W_m": 18000.0,
        "clad_outer_temp_K": 600.0,
        "fuel_material_id": "fuel.uo2",
        "clad_material_id": "clad.zircaloy_4",
        "porosity": 0.05,
        "burnup_MWd_kgU": 0.0,
        "irradiated": False,
        "fabrication_temp_K": 293.15,
        "n_fuel_nodes": 8,
        "n_clad_nodes": 3,
        "temperature_tolerance_K": 0.05,
        "max_iterations": 30,
        "design": _GAP_DESIGN,
        "gap_pressure_MPa": 2.5,
    }
    missing_p = dict(kwargs)
    missing_p["porosity"] = None
    with pytest.raises(MissingTHInputError):
        solve_pin_radial_conduction(**missing_p)
    missing_gap_p = dict(kwargs)
    missing_gap_p["gap_pressure_MPa"] = None
    with pytest.raises(MissingTHInputError):
        solve_pin_radial_conduction(**missing_gap_p)


def test_bonded_metallic_fuel_uses_bond_conductivity() -> None:
    result = solve_pin_radial_conduction(
        fuel_outer_radius_m=0.003,
        clad_inner_radius_m=0.0034,
        clad_outer_radius_m=0.0038,
        linear_heat_W_m=25000.0,
        clad_outer_temp_K=700.0,
        fuel_material_id="fuel.u10zr",
        clad_material_id="clad.ht9",
        porosity=0.0,
        burnup_MWd_kgU=0.0,
        irradiated=False,
        fabrication_temp_K=298.0,
        n_fuel_nodes=8,
        n_clad_nodes=3,
        temperature_tolerance_K=0.05,
        max_iterations=40,
        bond_material_id="coolant.sodium",
        gap_pressure_MPa=0.1,
    )
    assert result.gap is None
    assert result.fuel_center_K > result.clad_outer_K
    assert any("bonded fuel" in note for note in result.notes)


def test_triso_multilayer_conduction() -> None:
    result = solve_triso_multilayer_conduction(
        kernel_radius_m=2.125e-4,
        buffer_thickness_m=1.0e-4,
        ipyc_thickness_m=4.0e-5,
        sic_thickness_m=3.5e-5,
        opyc_thickness_m=4.0e-5,
        kernel_power_W=0.05,
        outer_temp_K=1100.0,
        kernel_material_id="fuel.triso_uo2_kernel",
        buffer_density_g_cm3=1.05,
        n_nodes_per_layer=4,
        temperature_tolerance_K=0.05,
        max_iterations=40,
        kernel_porosity=0.05,
        kernel_burnup_MWd_kgU=0.0,
        kernel_irradiated=False,
    )
    assert result.fuel_center_K > result.clad_outer_K
    assert result.gap is None
    # Buffer conductivity is much lower than SiC, so a temperature drop exists.
    assert result.fuel_center_K - result.temp_K[-1] > 1.0
