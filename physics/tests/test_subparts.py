"""Unit tests for bottom-up modular sub-parts and shared shape interface (M2-T02)."""

from __future__ import annotations

import math

import openmc
import pytest

from physics.geometry import (
    AnnularShape,
    CircularShape,
    CoolantConfiguration,
    HexagonalShape,
    PlateShape,
    SquareShape,
    SubPart,
    SubPartKind,
    SubPartLibrary,
    TrisoChannelShape,
    UserDefinedShape,
    c_to_k,
    cm_to_m,
    cm_to_mm,
    k_to_c,
    m_to_cm,
    mm_to_cm,
    shape_from_dict,
    validate_positive_geometry_params,
)
from physics.geometry.shapes import BoxShape, DomeShape, LightbulbShape, SphereShape, TorusShape


def test_subpart_library_starts_empty_no_templates() -> None:
    lib = SubPartLibrary()
    assert len(lib) == 0
    assert lib.all_parts() == ()


def test_nuclear_si_unit_conversions() -> None:
    assert mm_to_cm(12.6) == pytest.approx(1.26)
    assert cm_to_mm(1.26) == pytest.approx(12.6)
    assert m_to_cm(3.66) == pytest.approx(366.0)
    assert cm_to_m(366.0) == pytest.approx(3.66)
    assert c_to_k(20.0) == pytest.approx(293.15)
    assert k_to_c(293.15) == pytest.approx(20.0)
    with pytest.raises(ValueError):
        c_to_k(-300.0)


def test_all_modular_shapes_and_openmc_regions() -> None:
    circ = CircularShape(outer_radius_cm=0.41)
    assert circ.cross_sectional_area_cm2() == pytest.approx(math.pi * 0.41**2)
    assert isinstance(circ.build_openmc_region(z_bounds=(0.0, 100.0)), openmc.Region)

    ann = AnnularShape(inner_radius_cm=0.418, outer_radius_cm=0.475)
    assert ann.bounding_radius_cm() == pytest.approx(0.475)
    assert isinstance(ann.build_openmc_region(), openmc.Region)

    sq = SquareShape(width_cm=1.26)
    assert sq.cross_sectional_area_cm2() == pytest.approx(1.26**2)
    assert isinstance(sq.build_openmc_region(), openmc.Region)

    hx = HexagonalShape(flat_to_flat_cm=36.0, orientation="y")
    assert hx.edge_length_cm == pytest.approx(36.0 / math.sqrt(3.0))
    assert isinstance(hx.build_openmc_region(), openmc.Region)

    plate = PlateShape(thickness_cm=0.127, width_cm=7.0, length_cm=60.0)
    assert plate.cross_sectional_area_cm2() == pytest.approx(0.127 * 7.0)
    assert isinstance(plate.build_openmc_region(), openmc.Region)

    triso = TrisoChannelShape(
        kernel_radius_cm=0.02125,
        buffer_thickness_cm=0.01,
        ipyc_thickness_cm=0.004,
        sic_thickness_cm=0.0035,
        opyc_thickness_cm=0.004,
        compact_radius_cm=0.6225,
    )
    assert triso.particle_outer_radius_cm == pytest.approx(0.04275)
    assert isinstance(triso.build_openmc_region(z_bounds=(0.0, 5.0)), openmc.Region)

    cad_ext = UserDefinedShape(
        bounding_radius_override_cm=2.5,
        parameters={"salt_channel_radius_cm": 1.25},
        cad_step_ref="future_v21_msr_channel.step",
    )
    assert cad_ext.to_dict()["cad_step_ref"] == "future_v21_msr_channel.step"
    assert isinstance(cad_ext.build_openmc_region(), openmc.Region)


def test_negative_and_zero_geometry_parameters_rejected() -> None:
    with pytest.raises(ValueError):
        CircularShape(outer_radius_cm=0.0)
    with pytest.raises(ValueError):
        CircularShape(outer_radius_cm=-0.5)
    with pytest.raises(ValueError):
        AnnularShape(inner_radius_cm=0.5, outer_radius_cm=0.4)
    with pytest.raises(ValueError):
        PlateShape(thickness_cm=0.1, width_cm=-2.0, length_cm=10.0)

    errs = validate_positive_geometry_params({"outer_radius_cm": -1.0, "z_bottom_cm": -50.0})
    assert len(errs) == 1
    assert "outer_radius_cm" in errs[0]


def test_subpart_hierarchy_roundtrip_and_cycle_detection() -> None:
    pellet = SubPart(
        component_id="u_pellet",
        name="User Fuel Pellet",
        kind=SubPartKind.FUEL_PELLET,
        shape=CircularShape(outer_radius_cm=0.4096),
        material_id="mat_fuel_user",
        enrichment_wt_pct=4.5,
    )
    pin = SubPart(
        component_id="u_pin",
        name="User Fuel Pin",
        kind=SubPartKind.PIN,
        shape=CircularShape(outer_radius_cm=0.475),
        children=("u_pellet",),
        coolant_config=CoolantConfiguration.FLOW_AROUND_PINS,
    )
    lib = SubPartLibrary([pellet, pin])
    assert lib.validate_hierarchy() == []

    # Round-trip via design dict
    design = {"hierarchy": {"sub_parts": [pellet.to_design_dict(), pin.to_design_dict()]}}
    lib2 = SubPartLibrary.from_design_dict(design)
    assert len(lib2) == 2
    assert isinstance(lib2.require("u_pellet").shape, CircularShape)

    # Cycle detection
    a = SubPart("a", "A", SubPartKind.BLOCK, shape_from_dict("square", {"width_cm": 10.0}), children=("b",))
    b = SubPart("b", "B", SubPartKind.PIN, shape_from_dict("circular", {"outer_radius_cm": 0.5}), children=("a",))
    cycle_errs = SubPartLibrary([a, b]).validate_hierarchy()
    assert any("Circular" in e for e in cycle_errs)


def test_m5_t16_containment_shapes_volume_and_area_closed_form() -> None:
    sphere = SphereShape(radius_cm=2.0)
    assert sphere.volume_cm3() == pytest.approx((4.0 / 3.0) * math.pi * 8.0)
    assert sphere.surface_area_cm2() == pytest.approx(16.0 * math.pi)
    assert isinstance(sphere.build_openmc_region(), openmc.Region)

    dome = DomeShape(sphere_radius_cm=3.0, cap_height_cm=1.0)
    assert dome.volume_cm3() == pytest.approx((1.0 / 3.0) * math.pi * 1.0 * (9.0 - 1.0))
    assert dome.surface_area_cm2() == pytest.approx(2.0 * math.pi * 3.0 * 1.0)
    assert isinstance(dome.build_openmc_region(), openmc.Region)

    lightbulb = LightbulbShape(
        sphere_radius_cm=4.0,
        cylinder_radius_cm=2.0,
        cylinder_height_cm=5.0,
    )
    join = math.sqrt(16.0 - 4.0)
    cap_height = 4.0 - join
    expected_volume = (
        (4.0 / 3.0) * math.pi * 64.0
        + math.pi * 4.0 * 5.0
        - (1.0 / 3.0) * math.pi * cap_height**2 * (12.0 - cap_height)
    )
    assert lightbulb.volume_cm3() == pytest.approx(expected_volume)
    assert isinstance(lightbulb.build_openmc_region(), openmc.Region)

    torus = TorusShape(major_radius_cm=5.0, minor_radius_cm=1.0)
    assert torus.volume_cm3() == pytest.approx(2.0 * math.pi**2 * 5.0)
    assert torus.surface_area_cm2() == pytest.approx(4.0 * math.pi**2 * 5.0)
    assert isinstance(torus.build_openmc_region(), openmc.Region)

    box = BoxShape(length_cm=2.0, width_cm=3.0, height_cm=4.0)
    assert box.volume_cm3() == pytest.approx(24.0)
    assert box.surface_area_cm2() == pytest.approx(2.0 * (6.0 + 8.0 + 12.0))
    assert isinstance(box.build_openmc_region(), openmc.Region)
    assert shape_from_dict("sphere", {"radius_cm": 2.0}).shape_kind == "sphere"
