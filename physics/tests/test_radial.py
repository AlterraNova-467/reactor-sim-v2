"""Unit tests for user-defined radial layers out to external building (M2-T07)."""

from __future__ import annotations

import openmc
import pytest

from physics.geometry.radial import RadialLayer, RadialLayerRole, RadialLayerStack


def test_full_radial_stack_out_to_building_and_tally_bins() -> None:
    layers = (
        RadialLayer("refl", RadialLayerRole.REFLECTOR, 150.0, 175.0, "m_ref"),
        RadialLayer("barrel", RadialLayerRole.CORE_BARREL, 175.0, 180.0, "m_ss"),
        RadialLayer("downcomer", RadialLayerRole.DOWNCOMER, 180.0, 200.0, "m_h2o"),
        RadialLayer("rpv", RadialLayerRole.PRESSURE_VESSEL, 200.0, 222.0, "m_sa508"),
        RadialLayer("tshield", RadialLayerRole.THERMAL_SHIELD, 222.0, 232.0, "m_ss"),
        RadialLayer("bshield", RadialLayerRole.BIOLOGICAL_SHIELD, 232.0, 382.0, "m_conc"),
        RadialLayer("building", RadialLayerRole.BUILDING_STRUCTURE, 382.0, 482.0, "m_conc"),
    )
    stack = RadialLayerStack(core_outer_radius_cm=150.0, layers=layers)
    assert stack.validate() == []
    assert stack.outermost_radius_cm == pytest.approx(482.0)

    cells = stack.build_openmc_radial_cells(-200.0, 200.0, {})
    assert len(cells) == 7
    assert "bshield" in cells
    assert isinstance(cells["building"], openmc.Cell)

    bins = stack.tally_radial_bins_cm()
    assert bins == [0.0, 150.0, 175.0, 180.0, 200.0, 222.0, 232.0, 382.0, 482.0]


def test_radial_overlap_and_invalid_radii_rejected() -> None:
    with pytest.raises(ValueError, match="outer_radius_cm"):
        RadialLayer("bad", RadialLayerRole.REFLECTOR, 100.0, 100.0)

    overlap = RadialLayerStack(
        core_outer_radius_cm=100.0,
        layers=(
            RadialLayer("refl", RadialLayerRole.REFLECTOR, 100.0, 120.0),
            RadialLayer("barrel", RadialLayerRole.CORE_BARREL, 115.0, 125.0),
        ),
    )
    issues = overlap.validate()
    assert any(i.code == "RADIAL_LAYER_OVERLAP" for i in issues)

    core_overlap = RadialLayerStack(
        core_outer_radius_cm=100.0,
        layers=(RadialLayer("refl", RadialLayerRole.REFLECTOR, 90.0, 120.0),),
    )
    assert any(i.code == "RADIAL_OVERLAP_WITH_CORE" for i in core_overlap.validate())
