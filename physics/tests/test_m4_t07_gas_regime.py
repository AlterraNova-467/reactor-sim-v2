"""M4-T07 tests: gas regime (He, CO2/sCO2)."""

from __future__ import annotations

import math

import pytest

from physics.thermal_hydraulics.coolant_properties import evaluate_coolant_state
from physics.thermal_hydraulics.forced_convection import gnielinski_nusselt, single_phase_nusselt
from physics.thermal_hydraulics.gas_regime import (
    GasRegimeInputError,
    JacksonCorrelationUnavailableError,
    gas_nusselt,
    jackson_2002_nusselt,
    solve_gas_channel,
    variable_property_nusselt_factor,
)
from physics.thermal_hydraulics.mesh import build_th_mesh
from physics.thermal_hydraulics.power_mapping import MappedCellPower, MappedPowerField

MPA = 1.0e6


def test_gas_regime_rejects_non_gas_coolant() -> None:
    with pytest.raises(GasRegimeInputError):
        gas_nusselt(1.0e4, 0.7, coolant_id="H2O", t_bulk_K=560.0, pressure_Pa=15.5 * MPA)


def test_gas_regime_helium_gnielinski_matches_m4_t05() -> None:
    state = evaluate_coolant_state("He", 900.0, 7.0 * MPA)
    assert state.usable_for_final_margins
    re = 2.0e4
    base = single_phase_nusselt(re, state.Pr)
    gas = gas_nusselt(
        re,
        state.Pr,
        coolant_id="He",
        t_bulk_K=900.0,
        t_wall_K=900.0,
        coolant_k_W_mK=state.k,
        hydraulic_diameter_m=0.016,
    )
    assert gas.nusselt_constant_property == pytest.approx(base.nusselt, rel=1e-14)
    assert gas.nusselt == pytest.approx(gnielinski_nusselt(re, state.Pr), rel=1e-12)
    assert gas.usable_for_final_margins
    assert gas.heat_transfer_coefficient_W_m2K == pytest.approx(gas.nusselt * state.k / 0.016)


def test_gas_regime_variable_property_correction_applies_above_1_2() -> None:
    factor, applied = variable_property_nusselt_factor(800.0, 1000.0)
    assert applied is True
    assert factor == pytest.approx((800.0 / 1000.0) ** 0.5)
    factor_lo, applied_lo = variable_property_nusselt_factor(800.0, 900.0)
    assert applied_lo is False
    assert factor_lo == 1.0
    state = evaluate_coolant_state("He", 800.0, 7.0 * MPA)
    gas = gas_nusselt(
        2.0e4, state.Pr, coolant_id="He", t_bulk_K=800.0, t_wall_K=1000.0
    )
    assert gas.variable_property_correction_applied
    assert gas.nusselt == pytest.approx(gas.nusselt_constant_property * math.sqrt(0.8))
    assert "GAS-VARIABLE-PROPERTY-CORRECTION" in gas.correlations


def test_gas_regime_near_critical_co2_is_flagged_and_jackson_unavailable() -> None:
    # M4-T04 reports T_pc(8 MPa) about 307.8 K; 308 K is inside the 30 K band.
    state = evaluate_coolant_state("CO2", 308.0, 8.0 * MPA)
    assert state.info["in_near_critical_band"] is True
    gas = gas_nusselt(
        2.0e4,
        state.Pr,
        coolant_id="sCO2",
        t_bulk_K=308.0,
        t_wall_K=320.0,
        pressure_Pa=8.0 * MPA,
    )
    assert gas.near_critical_co2
    assert gas.jackson_required
    assert gas.jackson_available is False
    assert gas.out_of_validity_range
    assert not gas.usable_for_final_margins
    assert any(f.correlation == "CO2-NEAR-CRITICAL-FLAG-BAND" for f in gas.flags)
    far = evaluate_coolant_state("CO2", 350.0, 20.0 * MPA)
    gas_far = gas_nusselt(
        2.0e4, far.Pr, coolant_id="CO2", t_bulk_K=350.0, t_wall_K=360.0, pressure_Pa=20.0 * MPA
    )
    assert gas_far.near_critical_co2 is False
    with pytest.raises(JacksonCorrelationUnavailableError):
        jackson_2002_nusselt()


def test_gas_regime_approved_pressure_band_matches_coolprop_pc() -> None:
    from CoolProp.CoolProp import PropsSI

    pc = PropsSI("Pcrit", "CO2")
    assert 0.95 * pc / MPA == pytest.approx(7.01, abs=0.01)
    assert 1.5 * pc / MPA == pytest.approx(11.07, abs=0.01)


def _hex_block_channel_design() -> dict:
    return {
        "archetype": "hexagonal_prismatic_block_core",
        "sub_parts": [
            {
                "component_id": "blk",
                "name": "block",
                "kind": "block",
                "shape": "hexagonal",
                "geometry": {"flat_to_flat_cm": 36.0},
                "material_id": "moderator.graphite_ig110",
            },
            {
                "component_id": "fuel_compact",
                "name": "fuel compact",
                "kind": "channel",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 1.3},
                "material_id": "fuel.triso",
            },
            {
                "component_id": "cool_hole",
                "name": "coolant hole",
                "kind": "channel",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.8},
                "material_id": "coolant.helium",
            },
        ],
        "archetype_config": {
            "block_pitch_cm": 36.0,
            "height_cm": 80.0,
            "rings": [["blk"]],
            "block_channels": {
                "blk": [
                    {"component_id": "cool_hole", "x_cm": 0.0, "y_cm": 0.0},
                    {"component_id": "fuel_compact", "x_cm": 3.0, "y_cm": 0.0},
                    {"component_id": "fuel_compact", "x_cm": -3.0, "y_cm": 0.0},
                ]
            },
            "gap_material_id": "coolant.helium",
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
                None,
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


def test_gas_regime_helium_channel_energy_balance() -> None:
    mesh = build_th_mesh(_hex_block_channel_design(), axial_zones=4)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, 20.0e3)
    res = solve_gas_channel(
        mesh,
        pf,
        cid,
        coolant_id="He",
        mass_flow_kg_s=0.05,
        inlet_temperature_K=800.0,
        inlet_pressure_Pa=7.0 * MPA,
    )
    assert res.cells
    assert res.outlet_temperature_K is not None
    assert res.outlet_temperature_K > 800.0
    assert all(c.nusselt is not None and c.nusselt > 0.0 for c in res.cells)
