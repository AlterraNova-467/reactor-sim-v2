"""Unit tests for pebble-bed random packing and concentric rings archetype (M2-T08)."""

from __future__ import annotations

import math

import openmc
import pytest

from physics.geometry import AnnularShape, CircularShape, SubPart, SubPartKind, SubPartLibrary
from physics.geometry.archetypes import ConcentricRingsArchetype, PebbleBedArchetype
from physics.geometry.packing import compute_packing_fraction_range, pack_pebbles_in_cylinder
from physics.geometry.registry import DEFAULT_REGISTRY, MVP_ARCHETYPE_IDS


def test_all_six_mvp_archetypes_registered() -> None:
    for aid in MVP_ARCHETYPE_IDS:
        assert aid in DEFAULT_REGISTRY


def test_pebble_packing_reproducible_from_seed_and_non_overlapping() -> None:
    pf_range = compute_packing_fraction_range(20.0, 40.0, 3.0)
    assert 0.0 < pf_range.min_computed_pf < pf_range.max_geometric_pf < math.pi / (3.0 * math.sqrt(2.0))

    res1 = pack_pebbles_in_cylinder(20.0, 40.0, 3.0, target_packing_fraction=0.25, seed=42)
    res2 = pack_pebbles_in_cylinder(20.0, 40.0, 3.0, target_packing_fraction=0.25, seed=42)
    res3 = pack_pebbles_in_cylinder(20.0, 40.0, 3.0, target_packing_fraction=0.25, seed=99)
    assert res1.centers_cm == res2.centers_cm
    assert res1.centers_cm != res3.centers_cm
    assert res1.pebble_count > 0

    # Verify zero sphere-sphere overlap and wall clearance
    for i, c1 in enumerate(res1.centers_cm):
        assert math.hypot(c1[0], c1[1]) <= 20.0 - 3.0 + 1e-9
        assert abs(c1[2]) <= 20.0 - 3.0 + 1e-9
        for c2 in res1.centers_cm[i + 1 :]:
            assert math.dist(c1, c2) >= 6.0 - 1e-9


def test_pebble_bed_archetype_builds_openmc_geometry() -> None:
    arch = DEFAULT_REGISTRY.get("pebble_bed")
    assert isinstance(arch, PebbleBedArchetype)
    m_fuel = openmc.Material(name="pebble_fuel")
    m_fuel.add_element("C", 1.0)
    m_fuel.set_density("g/cm3", 1.7)
    m_he = openmc.Material(name="he")
    m_he.add_element("He", 1.0)
    m_he.set_density("g/cm3", 0.005)

    peb = SubPart("peb_1", "User Pebble", SubPartKind.FUEL_PELLET, CircularShape(3.0), material_id="m_fuel")
    lib = SubPartLibrary([peb])
    cfg = {
        "cylinder_radius_cm": 15.0,
        "cylinder_height_cm": 30.0,
        "pebble_component_id": "peb_1",
        "target_packing_fraction": 0.20,
        "seed": 1234,
        "coolant_material_id": "m_he",
    }
    assert arch.validate_geometry(cfg, lib) == []
    geom = arch.build_openmc_geometry(cfg, lib, {"m_fuel": m_fuel, "m_he": m_he})
    assert isinstance(geom, openmc.Geometry)
    assert len(arch.viewport_primitives(cfg, lib)) > 0

    bad_cfg = {**cfg, "target_packing_fraction": 0.90}
    assert any(i.code == "PACKING_FRACTION_OUT_OF_RANGE" for i in arch.validate_geometry(bad_cfg, lib))


def test_concentric_rings_archetype_builds_openmc_geometry_with_blank_ring() -> None:
    arch = DEFAULT_REGISTRY.get("concentric_rings")
    assert isinstance(arch, ConcentricRingsArchetype)
    m_f = openmc.Material(name="ring_fuel")
    m_f.add_nuclide("U235", 1.0)
    m_f.set_density("g/cm3", 10.0)
    inner = SubPart("r_inner", "Inner Fuel Ring", SubPartKind.FUEL_PELLET, CircularShape(5.0), material_id="m_f")
    outer = SubPart("r_outer", "Outer Fuel Ring", SubPartKind.FUEL_PELLET, AnnularShape(10.0, 15.0), material_id="m_f")
    lib = SubPartLibrary([inner, outer])

    cfg = {
        "height_cm": 80.0,
        "rings": [
            {"ring_id": "ring_0", "inner_radius_cm": 0.0, "outer_radius_cm": 5.0, "component_id": "r_inner"},
            {"ring_id": "ring_1_blank", "inner_radius_cm": 5.0, "outer_radius_cm": 10.0, "component_id": ""},
            {"ring_id": "ring_2", "inner_radius_cm": 10.0, "outer_radius_cm": 15.0, "component_id": "r_outer"},
        ],
    }
    assert arch.validate_geometry(cfg, lib) == []
    geom = arch.build_openmc_geometry(cfg, lib, {"m_f": m_f})
    assert isinstance(geom, openmc.Geometry)
    cells = list(geom.get_all_cells().values())
    assert any(c.fill is None and "blank_void" in c.name for c in cells)
    prims = arch.viewport_primitives(cfg, lib)
    assert sum(1 for p in prims if p.is_blank_cell) == 1

    with pytest.raises(ValueError, match="packing_fraction"):
        pack_pebbles_in_cylinder(20.0, 40.0, 3.0, target_packing_fraction=0.95, seed=1)
