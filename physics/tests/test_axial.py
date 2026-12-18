"""Unit tests for axial features and contiguous axial stack builder (M2-T05)."""

from __future__ import annotations

import openmc
import pytest

from physics.geometry.axial import AxialFeatureKind, AxialLayer, AxialStack


def test_full_axial_stack_all_seven_feature_types() -> None:
    layers = (
        AxialLayer("lref", AxialFeatureKind.LOWER_REFLECTOR, -30.0, 0.0, material_id="m_ref"),
        AxialLayer("bot_cap", AxialFeatureKind.END_CAP, 0.0, 2.0, material_id="m_clad"),
        AxialLayer("bot_blanket", AxialFeatureKind.AXIAL_BLANKET, 2.0, 17.0, material_id="m_blanket"),
        AxialLayer("zone_1", AxialFeatureKind.ENRICHMENT_ZONE, 17.0, 117.0, material_id="m_u3", enrichment_wt_pct=3.1),
        AxialLayer("grid_1", AxialFeatureKind.SPACER_GRID, 117.0, 121.0, material_id="m_grid"),
        AxialLayer("zone_2", AxialFeatureKind.ENRICHMENT_ZONE, 121.0, 221.0, material_id="m_u4", enrichment_wt_pct=4.5),
        AxialLayer("plenum", AxialFeatureKind.GAS_PLENUM, 221.0, 241.0, material_id="m_he"),
        AxialLayer("top_cap", AxialFeatureKind.END_CAP, 241.0, 243.0, material_id="m_clad"),
        AxialLayer("uref", AxialFeatureKind.UPPER_REFLECTOR, 243.0, 273.0, material_id="m_ref"),
    )
    stack = AxialStack(layers)
    assert stack.validate() == []
    assert stack.total_height_cm == pytest.approx(303.0)

    cyl = openmc.ZCylinder(r=1.0, boundary_type="vacuum")
    cells = stack.build_openmc_axial_cells(-cyl, {})
    assert len(cells) == len(layers)
    geom = openmc.Geometry(cells)
    assert isinstance(geom, openmc.Geometry)


def test_axial_rejects_inverted_bounds_and_invalid_enrichment() -> None:
    with pytest.raises(ValueError, match="z_top_cm"):
        AxialLayer("bad", AxialFeatureKind.END_CAP, 10.0, 10.0)
    with pytest.raises(ValueError, match="z_top_cm"):
        AxialLayer("bad2", AxialFeatureKind.END_CAP, 12.0, 5.0)
    with pytest.raises(ValueError, match="enrichment_wt_pct"):
        AxialLayer("bad_enr", AxialFeatureKind.ENRICHMENT_ZONE, 0.0, 10.0, enrichment_wt_pct=105.0)


def test_axial_detects_gaps_overlaps_and_missing_enrichment() -> None:
    gap_stack = AxialStack(
        (
            AxialLayer("a", AxialFeatureKind.LOWER_REFLECTOR, 0.0, 10.0),
            AxialLayer("b", AxialFeatureKind.END_CAP, 12.0, 15.0),
        )
    )
    assert any(i.code == "AXIAL_GAP" for i in gap_stack.validate())

    overlap_stack = AxialStack(
        (
            AxialLayer("a", AxialFeatureKind.LOWER_REFLECTOR, 0.0, 10.0),
            AxialLayer("b", AxialFeatureKind.END_CAP, 9.5, 15.0),
        )
    )
    assert any(i.code == "AXIAL_OVERLAP" for i in overlap_stack.validate())

    no_enr = AxialStack((AxialLayer("z1", AxialFeatureKind.ENRICHMENT_ZONE, 0.0, 50.0),))
    assert any(i.code == "MISSING_ENRICHMENT_WT_PCT" for i in no_enr.validate())
