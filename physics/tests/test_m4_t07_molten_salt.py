"""M4-T07 tests: molten-salt regime (FLiBe, FLiNaK, FLiBe-UF4)."""

from __future__ import annotations

import pytest

from physics.materials.thermophysical_registry import SourceCoefficientsUnavailableError
from physics.thermal_hydraulics.coolant_properties import evaluate_coolant_state
from physics.thermal_hydraulics.forced_convection import single_phase_nusselt
from physics.thermal_hydraulics.mesh import build_th_mesh
from physics.thermal_hydraulics.molten_salt import (
    APPROVAL_EXAMPLE_ADIABATIC_COEFFICIENT,
    POPPENDIEK_ADIABATIC_COEFFICIENT,
    MoltenSaltInputError,
    freezing_flag,
    fuel_salt_internal_generation,
    laminar_adiabatic_generation_wall_minus_bulk_K,
    molten_salt_nusselt,
    poppendiek_F,
    poppendiek_wall_minus_bulk_K,
    sieder_tate_factor,
    solve_molten_salt_channel,
)
from physics.thermal_hydraulics.power_mapping import MappedCellPower, MappedPowerField

MPA = 1.0e6


def test_molten_salt_flibe_properties_and_sieder_tate() -> None:
    state = evaluate_coolant_state("FLiBe", 900.0, 0.2 * MPA)
    assert state.usable_for_final_margins
    assert state.k == pytest.approx(1.0)
    re = 1.0e4
    base = single_phase_nusselt(re, state.Pr)
    # heating: wall hotter, viscosity lower, (mu_b/mu_w)^0.14 > 1
    wall = evaluate_coolant_state("FLiBe", 950.0, 0.2 * MPA)
    factor = sieder_tate_factor(mu_bulk=state.mu, mu_wall=wall.mu)
    assert factor == pytest.approx((state.mu / wall.mu) ** 0.14)
    res = molten_salt_nusselt(
        re,
        state.Pr,
        coolant_id="FLiBe",
        t_bulk_K=900.0,
        t_wall_K=950.0,
        pressure_Pa=0.2 * MPA,
        coolant_k_W_mK=state.k,
        hydraulic_diameter_m=0.02,
    )
    assert res.nusselt_uncorrected == pytest.approx(base.nusselt, rel=1e-12)
    assert res.sieder_tate_factor == pytest.approx(factor, rel=1e-12)
    assert res.nusselt == pytest.approx(base.nusselt * factor, rel=1e-12)
    pr_factor = sieder_tate_factor(pr_bulk=state.Pr, pr_wall=wall.Pr, method="prandtl_ratio")
    assert pr_factor == pytest.approx((state.Pr / wall.Pr) ** 0.11)


def test_molten_salt_flinak_uses_ornl_properties() -> None:
    state = evaluate_coolant_state("FLiNaK", 973.15, 0.2 * MPA)
    assert state.rho is not None and state.mu is not None
    res = molten_salt_nusselt(
        8000.0,
        state.Pr,
        coolant_id="FLiNaK",
        t_bulk_K=973.15,
        t_wall_K=1000.0,
        pressure_Pa=0.2 * MPA,
    )
    assert res.nusselt > 0.0
    assert "MOLTEN-SALT-SIEDER-TATE" in res.correlations


def test_molten_salt_freezing_flag_below_cited_melting_point() -> None:
    assert freezing_flag("FLiBe", 731.0) is not None
    assert freezing_flag("FLiBe", 732.0) is None
    assert freezing_flag("FLiNaK", 726.0) is not None
    assert freezing_flag("FLiNaK", 727.0) is None
    res = molten_salt_nusselt(
        5000.0, 10.0, coolant_id="FLiBe", t_bulk_K=720.0, t_wall_K=740.0, pressure_Pa=0.2 * MPA
    )
    assert res.out_of_validity_range
    assert not res.usable_for_final_margins
    assert any("melting" in str(f.valid_range) or "freezing" in f.correlation.lower() or f.correlation == "MOLTEN-SALT-FREEZING" for f in res.flags)


def test_molten_salt_flibe_uf4_properties_refused() -> None:
    with pytest.raises(SourceCoefficientsUnavailableError):
        evaluate_coolant_state("FLiBe-UF4", 900.0, 0.2 * MPA)
    with pytest.raises(SourceCoefficientsUnavailableError):
        molten_salt_nusselt(
            5000.0, 10.0, coolant_id="FLiBe-UF4", t_bulk_K=900.0, t_wall_K=920.0, pressure_Pa=0.2 * MPA
        )


def test_molten_salt_poppendiek_adiabatic_generation() -> None:
    q3, radius, k = 1.0e7, 0.01, 1.0
    dt = laminar_adiabatic_generation_wall_minus_bulk_K(q3, radius, k)
    assert POPPENDIEK_ADIABATIC_COEFFICIENT == pytest.approx(1.0 / 16.0)
    assert dt == pytest.approx(q3 * radius**2 / (16.0 * k))
    # Approval example 11/48 is recorded and is not the adiabatic solution.
    assert APPROVAL_EXAMPLE_ADIABATIC_COEFFICIENT == pytest.approx(11.0 / 48.0)
    assert dt != pytest.approx(APPROVAL_EXAMPLE_ADIABATIC_COEFFICIENT * q3 * radius**2 / k)
    # F = 1 adiabatic; F = 0 when all generation leaves at the wall.
    assert poppendiek_F(q3, radius, 0.0) == pytest.approx(1.0)
    q_wall = q3 * radius / 2.0
    assert poppendiek_F(q3, radius, q_wall) == pytest.approx(0.0)
    dt_f0 = poppendiek_wall_minus_bulk_K(q3, radius, k, wall_heat_flux_W_m2=q_wall)
    assert dt_f0 == pytest.approx((q3 * radius**2 / k) * (0.0 - 8.0) / 48.0)
    gen = fuel_salt_internal_generation(
        reynolds=1000.0,
        volumetric_generation_W_m3=q3,
        radius_m=radius,
        conductivity_W_mK=k,
        wall_heat_flux_W_m2=0.0,
    )
    assert gen.available
    assert gen.wall_minus_bulk_K == pytest.approx(dt)
    turb = fuel_salt_internal_generation(
        reynolds=1.0e4,
        volumetric_generation_W_m3=q3,
        radius_m=radius,
        conductivity_W_mK=k,
    )
    assert not turb.available
    annular = fuel_salt_internal_generation(
        reynolds=1000.0,
        volumetric_generation_W_m3=q3,
        radius_m=radius,
        conductivity_W_mK=k,
        geometry="annulus",
    )
    assert not annular.available


def _rings_design(material_id: str) -> dict:
    return {
        "archetype": "concentric_rings",
        "thermal_hydraulics": {"regimes": ["molten_salt"]},
        "sub_parts": [
            {
                "component_id": "salt_inner",
                "name": "inner salt channel",
                "kind": "channel",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 5.0},
                "material_id": material_id,
            },
            {
                "component_id": "salt_outer",
                "name": "outer salt channel",
                "kind": "channel",
                "shape": "annular",
                "geometry": {"inner_radius_cm": 10.0, "outer_radius_cm": 15.0},
                "material_id": material_id,
            },
        ],
        "archetype_config": {
            "height_cm": 80.0,
            "rings": [
                {"ring_id": "r0", "inner_radius_cm": 0.0, "outer_radius_cm": 5.0, "component_id": "salt_inner"},
                {"ring_id": "r1", "inner_radius_cm": 5.0, "outer_radius_cm": 10.0, "component_id": ""},
                {"ring_id": "r2", "inner_radius_cm": 10.0, "outer_radius_cm": 15.0, "component_id": "salt_outer"},
            ],
        },
    }


def _power_field(mesh, q_channel: float) -> MappedPowerField:
    cells = []
    for c in mesh.cells:
        n = sum(1 for x in mesh.cells if x.channel_id == c.channel_id)
        q = q_channel / n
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


def test_molten_salt_flibe_circular_channel() -> None:
    mesh = build_th_mesh(_rings_design("coolant.flibe"), axial_zones=4)
    cid = "ring_r0"
    pf = _power_field(mesh, 5.0e3)
    res = solve_molten_salt_channel(
        mesh,
        pf,
        cid,
        coolant_id="FLiBe",
        mass_flow_kg_s=2.0,
        inlet_temperature_K=900.0,
        inlet_pressure_Pa=0.2 * MPA,
    )
    assert res.available
    assert res.cells
    assert all(c.nusselt is not None and c.nusselt > 0.0 for c in res.cells)


def test_molten_salt_channel_refuses_flibe_uf4() -> None:
    mesh = build_th_mesh(_rings_design("fuel.flibe_uf4"), axial_zones=4)
    pf = _power_field(mesh, 5.0e3)
    res = solve_molten_salt_channel(
        mesh,
        pf,
        "ring_r0",
        coolant_id="FLiBe-UF4",
        mass_flow_kg_s=2.0,
        inlet_temperature_K=900.0,
        inlet_pressure_Pa=0.2 * MPA,
        wall_boundary="adiabatic",
    )
    assert res.available is False
    assert res.usable_for_final_margins is False
    assert "FLiBe-UF4" in (res.unavailable_reason or "")


def test_molten_salt_rejects_unknown_coolant() -> None:
    with pytest.raises(MoltenSaltInputError):
        molten_salt_nusselt(1000.0, 1.0, coolant_id="He", t_bulk_K=900.0)
