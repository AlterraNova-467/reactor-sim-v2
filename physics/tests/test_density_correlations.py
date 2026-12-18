"""Tests for M2-T14 density and thermophysical correlations with validity bounds."""

from __future__ import annotations

import pytest

from physics.materials.catalog import load_all_materials, load_material
from physics.materials.density import (
    CORRELATION_REGISTRY,
    OutOfBoundsWarningError,
    evaluate_material_density,
)
from physics.materials.thermophysical import (
    coolprop_coolant_state,
    lbe_oecd_nea_2015_state,
    ss316_thermal_conductivity_W_mK,
    uo2_thermal_conductivity_W_mK,
    zircaloy4_thermal_conductivity_W_mK,
)


def test_every_catalog_material_has_registered_density_correlation() -> None:
    catalog = load_all_materials()
    assert len(catalog) >= 67
    for mid, rec in catalog.items():
        cid = rec["density_correlation"]["correlation_id"]
        assert cid in CORRELATION_REGISTRY, f"{mid} references unregistered correlation {cid!r}"
        t_nom = float(rec["nominal_temp_K"]["value"])
        t_min, t_max = rec["valid_temp_range_K"]
        p_min, p_max = rec["valid_pressure_range_MPa"]
        t_eval = min(max(t_nom, t_min), t_max)
        p_eval = min(max(0.101325, p_min), p_max)
        ev = evaluate_material_density(rec, t_eval, p_eval)
        assert ev.density_g_cm3 is not None and ev.density_g_cm3 > 0.0
        assert ev.verification_status == "verified"
        assert not ev.extrapolated


def test_ui_envelope_hard_rejection() -> None:
    h2o = load_material("coolant.h2o")
    with pytest.raises(ValueError, match="outside allowed UI range"):
        evaluate_material_density(h2o, 0.0, 15.5)
    with pytest.raises(ValueError, match="outside allowed UI range"):
        evaluate_material_density(h2o, 5001.0, 15.5)
    with pytest.raises(ValueError, match="outside allowed UI range"):
        evaluate_material_density(h2o, 580.0, -0.1)
    with pytest.raises(ValueError, match="outside allowed UI range"):
        evaluate_material_density(h2o, 580.0, 50.1)


def test_physical_out_of_bounds_warn_clamp_manual_override_cancel() -> None:
    lbe = load_material("coolant.lbe")
    # Valid T=[400, 1100] K; request T=1400 K (inside UI envelope, outside physical bound)
    with pytest.raises(OutOfBoundsWarningError) as exc_info:
        evaluate_material_density(lbe, 1400.0, 0.1, policy="warn")
    assert exc_info.value.choices == ("clamp", "manual_override", "cancel")

    clamped = evaluate_material_density(lbe, 1400.0, 0.1, policy="clamp")
    assert clamped.clamped is True
    assert clamped.extrapolated is True
    assert clamped.verification_status == "extrapolated"
    assert clamped.evaluated_temp_K == 1100.0
    assert clamped.density_g_cm3 == pytest.approx((11096.0 - 1.3236 * 1100.0) / 1000.0, rel=1e-6)

    override = evaluate_material_density(
        lbe, 1400.0, 0.1, policy="manual_override", manual_density_g_cm3=9.25
    )
    assert override.is_per_design_override is True
    assert override.extrapolated is True
    assert override.verification_status == "unverified_user_override"
    assert override.density_g_cm3 == 9.25

    cancelled = evaluate_material_density(lbe, 1400.0, 0.1, policy="cancel")
    assert cancelled.cancelled is True
    assert cancelled.density_g_cm3 is None


def test_coolprop_and_thermophysical_non_constant_conductivity() -> None:
    pwr_h2o = coolprop_coolant_state("Water", 580.0, 15.5)
    assert 0.70 < pwr_h2o.density_g_cm3 < 0.74
    assert pwr_h2o.saturation_temp_K is not None and 615.0 < pwr_h2o.saturation_temp_K < 620.0

    # Non-constant conductivity checks + fresh vs irradiated UO2 burnup degradation
    k_fresh_600 = uo2_thermal_conductivity_W_mK(600.0, burnup_MWd_kgU=0.0, porosity=0.05, irradiated=False)
    k_fresh_1500 = uo2_thermal_conductivity_W_mK(1500.0, burnup_MWd_kgU=0.0, porosity=0.05, irradiated=False)
    assert k_fresh_600 > k_fresh_1500 > 2.0

    k_irr_600 = uo2_thermal_conductivity_W_mK(600.0, burnup_MWd_kgU=40.0, porosity=0.05, irradiated=True)
    assert k_irr_600 < k_fresh_600

    assert zircaloy4_thermal_conductivity_W_mK(600.0) != zircaloy4_thermal_conductivity_W_mK(1200.0)
    assert ss316_thermal_conductivity_W_mK(400.0) < ss316_thermal_conductivity_W_mK(1000.0)

    lbe_600 = lbe_oecd_nea_2015_state(600.0)
    lbe_900 = lbe_oecd_nea_2015_state(900.0)
    assert lbe_600.thermal_conductivity_W_mK < lbe_900.thermal_conductivity_W_mK
