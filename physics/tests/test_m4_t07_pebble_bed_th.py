"""M4-T07 tests: pebble-bed heat transfer and pressure drop."""

from __future__ import annotations

import math

import pytest

from physics.thermal_hydraulics.coolant_properties import evaluate_coolant_state
from physics.thermal_hydraulics.mesh import build_th_mesh
from physics.thermal_hydraulics.pebble_bed_th import (
    ergun_pressure_gradient,
    gnielinski_packed_bed_nusselt,
    kta_pebble_bed_nusselt,
    kta_pebble_bed_pressure_gradient,
    packing_and_void_from_design,
    pebble_bed_nusselt,
    pebble_bed_pressure_drop,
    pebble_reynolds,
    solve_pebble_bed_thermal_hydraulics,
    superficial_velocity_m_s,
    wakao_nusselt,
)
from physics.thermal_hydraulics.power_mapping import MappedCellPower, MappedPowerField

MPA = 1.0e6


def _pebble_design(packing: float = 0.61, coolant: str = "coolant.helium") -> dict:
    return {
        "archetype": "pebble_bed",
        "sub_parts": [
            {
                "component_id": "peb",
                "name": "pebble",
                "kind": "fuel_pellet",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 3.0},
                "material_id": "fuel.triso",
            }
        ],
        "archetype_config": {
            "cylinder_radius_cm": 15.0,
            "cylinder_height_cm": 30.0,
            "pebble_component_id": "peb",
            "target_packing_fraction": packing,
            "seed": 1234,
            "coolant_material_id": coolant,
        },
    }


def test_pebble_bed_th_packing_fraction_from_m2_design() -> None:
    packing, eps = packing_and_void_from_design(_pebble_design(0.61))
    assert packing == pytest.approx(0.61)
    assert eps == pytest.approx(0.39)
    mesh = build_th_mesh(_pebble_design(0.61), axial_zones=3)
    col = mesh.columns[0]
    assert col.extra["packing_fraction_solid"] == pytest.approx(0.61)
    assert col.extra["void_fraction_eps"] == pytest.approx(0.39)


def test_pebble_bed_th_reynolds_uses_superficial_velocity() -> None:
    rho, mu, dp = 3.5, 4.0e-5, 0.06
    m_dot, area = 1.2, math.pi * 0.15**2
    us = superficial_velocity_m_s(m_dot, rho, area)
    assert us == pytest.approx(m_dot / (rho * area))
    re = pebble_reynolds(rho, us, dp, mu)
    assert re == pytest.approx(rho * us * dp / mu)
    # interstitial velocity would be u_s/eps; that definition is not used
    assert re != pytest.approx(rho * (us / 0.39) * dp / mu)


def test_pebble_bed_th_wakao_cited_formula() -> None:
    re, pr = 100.0, 0.70
    expected = 2.0 + 1.1 * re**0.6 * pr ** (1.0 / 3.0)
    assert wakao_nusselt(re, pr) == pytest.approx(expected)
    res = pebble_bed_nusselt(re, pr, 0.39)
    assert res.correlation == "P1-WAKAO-PEBBLE-BED"
    assert res.nusselt == pytest.approx(expected)
    assert res.usable_for_final_margins


def test_pebble_bed_th_wakao_out_of_range_flagged() -> None:
    res = pebble_bed_nusselt(10.0, 0.7, 0.39)
    assert res.out_of_validity_range
    assert not res.usable_for_final_margins
    assert res.nusselt == pytest.approx(wakao_nusselt(10.0, 0.7))


def test_pebble_bed_th_kta_and_high_flow_promotion() -> None:
    re, pr, eps = 2000.0, 0.70, 0.39
    expected = (
        1.27 * pr ** (1.0 / 3.0) * re**0.36 / eps**1.18
        + 0.033 * pr**0.5 * re**0.86 / eps**1.07
    )
    assert kta_pebble_bed_nusselt(re, pr, eps) == pytest.approx(expected)
    # Re = 9000 > 8500; Re_m = 9000/0.61 ≈ 14754, inside KTA
    promoted = pebble_bed_nusselt(9000.0, 0.70, 0.39)
    assert promoted.correlation == "P3-KTA-3102-2-PEBBLE-BED"
    assert promoted.nusselt == pytest.approx(kta_pebble_bed_nusselt(9000.0, 0.70, 0.39))


def test_pebble_bed_th_gnielinski_packed_bed_yuan_eq8() -> None:
    re, pr, eps = 1.0e4, 0.70, 0.39
    re_i = re / eps
    nu_lam = 0.664 * re_i**0.5 * pr ** (1.0 / 3.0)
    nu_turb = 0.037 * re_i**0.8 * pr / (1.0 + 2.443 * re_i ** (-0.1) * (pr ** (2.0 / 3.0) - 1.0))
    expected = (1.0 + 1.5 * (1.0 - eps)) * (2.0 + math.sqrt(nu_lam**2 + nu_turb**2))
    nu, det = gnielinski_packed_bed_nusselt(re, pr, eps)
    assert nu == pytest.approx(expected)
    assert det["Re_i"] == pytest.approx(re_i)


def test_pebble_bed_th_kta_pressure_drop_and_ergun_comparison() -> None:
    rho, mu, us, dp, eps = 3.5, 4.0e-5, 2.0, 0.06, 0.39
    re = rho * us * dp / mu
    re_m = re / (1.0 - eps)
    expected = (320.0 / re_m + 6.0 / re_m**0.1) * ((1.0 - eps) / eps**3) * (rho * us**2 / (2.0 * dp))
    assert kta_pebble_bed_pressure_gradient(re_m, eps, rho, us, dp) == pytest.approx(expected)
    ergun = ergun_pressure_gradient(mu, rho, us, dp, eps)
    expected_e = 150.0 * (mu * us / dp**2) * (1.0 - eps) ** 2 / eps**3 + 1.75 * (
        rho * us**2 / dp
    ) * (1.0 - eps) / eps**3
    assert ergun == pytest.approx(expected_e)
    area = 1.0
    m_dot = rho * us * area
    res = pebble_bed_pressure_drop(
        rho_kg_m3=rho,
        mu_Pa_s=mu,
        mass_flow_kg_s=m_dot,
        bed_area_m2=area,
        pebble_diameter_m=dp,
        void_fraction=eps,
    )
    assert res.pressure_gradient_Pa_m == pytest.approx(expected)
    assert res.ergun_pressure_gradient_Pa_m == pytest.approx(ergun)
    assert res.usable_for_final_margins


def test_pebble_bed_th_kta_eps_out_of_range_flagged() -> None:
    # packing 0.20 -> eps 0.80, outside KTA 0.36-0.42
    res = pebble_bed_pressure_drop(
        rho_kg_m3=3.5,
        mu_Pa_s=4.0e-5,
        mass_flow_kg_s=1.0,
        bed_area_m2=1.0,
        pebble_diameter_m=0.06,
        void_fraction=0.80,
    )
    assert res.out_of_validity_range
    assert not res.usable_for_final_margins
    assert any(f.variable == "eps" for f in res.flags)


def _power_field(mesh, q_total: float) -> MappedPowerField:
    cells = []
    n = len(mesh.cells)
    for c in mesh.cells:
        q = q_total / n
        cells.append(
            MappedCellPower(
                c.channel_id,
                dict(c.radial_position),
                c.axial_zone,
                q,
                0.0,
                q / c.heat_source_volume_m3 if c.heat_source_volume_m3 else None,
                q / c.dz_m / 1000.0,
                q / c.heated_area_m2 if c.heated_area_m2 > 0 else None,
            )
        )
    total = sum(x.Q_W for x in cells)
    return MappedPowerField(
        cells=tuple(cells),
        core_thermal_power_W=total,
        mapped_power_sum_W=total,
        conservation_relative_residual=0.0,
        source_tally_power_W=total,
        source_tally_relative_residual=0.0,
        normalization_relative_tolerance=1e-6,
        power_source="analytic test power field",
        usable_for_final_margins=True,
        margin_usability_reason="test field",
        verified=True,
        accuracy_tier="screening",
        source_converged=True,
        tally_warnings=(),
        hot_channel_id=None,
        hot_pin_q_prime_kW_m=None,
        hot_pin_q_prime_std_kW_m=None,
        hot_pin_reference_match=None,
    )


def test_pebble_bed_th_helium_solver_uses_design_packing() -> None:
    design = _pebble_design(0.61)
    mesh = build_th_mesh(design, axial_zones=3)
    pf = _power_field(mesh, 30.0e3)
    state = evaluate_coolant_state("He", 900.0, 7.0 * MPA)
    assert state.usable_for_final_margins
    res = solve_pebble_bed_thermal_hydraulics(
        mesh,
        pf,
        coolant_id="He",
        mass_flow_kg_s=0.8,
        inlet_temperature_K=900.0,
        inlet_pressure_Pa=7.0 * MPA,
        design=design,
    )
    assert res.packing_fraction_solid == pytest.approx(0.61)
    assert res.void_fraction == pytest.approx(0.39)
    assert res.cells
    assert all(c.nusselt is not None and c.nusselt > 2.0 for c in res.cells)
    assert all(c.T_pebble_surface_K is not None for c in res.cells)
