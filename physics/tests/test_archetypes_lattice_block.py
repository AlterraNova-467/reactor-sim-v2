"""Unit tests for square/hex pin lattice and prismatic block archetypes (M2-T04)."""

from __future__ import annotations

import openmc

from physics.geometry import (
    CircularShape,
    CoolantConfiguration,
    HexagonalShape,
    SquareShape,
    SubPart,
    SubPartKind,
    SubPartLibrary,
)
from physics.geometry.archetypes import (
    HexagonalPinLatticeArchetype,
    HexagonalPrismaticBlockArchetype,
    SquarePinLatticeArchetype,
    SquarePrismaticBlockArchetype,
)
from physics.geometry.registry import DEFAULT_REGISTRY


def _dummy_materials() -> dict[str, openmc.Material]:
    m_fuel = openmc.Material(name="test_fuel")
    m_fuel.add_nuclide("U235", 0.05)
    m_fuel.add_nuclide("U238", 0.95)
    m_fuel.set_density("g/cm3", 10.0)

    m_clad = openmc.Material(name="test_clad")
    m_clad.add_element("Zr", 1.0)
    m_clad.set_density("g/cm3", 6.5)

    m_cool = openmc.Material(name="test_coolant")
    m_cool.add_element("H", 2.0)
    m_cool.add_element("O", 1.0)
    m_cool.set_density("g/cm3", 1.0)

    m_mod = openmc.Material(name="test_graphite")
    m_mod.add_element("C", 1.0)
    m_mod.set_density("g/cm3", 1.7)
    return {
        "mat_fuel": m_fuel,
        "mat_clad": m_clad,
        "mat_cool": m_cool,
        "mat_mod": m_mod,
    }


def _user_pin_library() -> SubPartLibrary:
    pellet = SubPart(
        "pellet", "User Pellet", SubPartKind.FUEL_PELLET, CircularShape(0.41), material_id="mat_fuel"
    )
    clad = SubPart(
        "clad", "User Clad", SubPartKind.STRUCTURAL_ELEMENT, CircularShape(0.475), material_id="mat_clad"
    )
    pin = SubPart(
        "fuel_pin",
        "User Fuel Pin",
        SubPartKind.PIN,
        CircularShape(0.475),
        children=("pellet", "clad"),
        coolant_config=CoolantConfiguration.FLOW_AROUND_PINS,
    )
    return SubPartLibrary([pellet, clad, pin])


def test_square_pin_lattice_builds_heterogeneous_openmc_geometry() -> None:
    arch = DEFAULT_REGISTRY.get("square_pin_lattice")
    assert isinstance(arch, SquarePinLatticeArchetype)
    lib = _user_pin_library()
    cfg = {
        "pitch_cm": 1.26,
        "height_cm": 100.0,
        "map": [["fuel_pin", "fuel_pin"], ["fuel_pin", ""]],
        "coolant_material_id": "mat_cool",
    }
    assert arch.validate_geometry(cfg, lib) == []
    geom = arch.build_openmc_geometry(cfg, lib, _dummy_materials())
    assert isinstance(geom, openmc.Geometry)
    all_cells = list(geom.get_all_cells().values())
    assert any(c.fill is None and "blank_void" in c.name for c in all_cells)
    assert any(c.fill is not None and c.name.endswith("pellet") for c in all_cells)
    assert any(c.fill is not None and c.name.endswith("clad") for c in all_cells)
    prims = arch.viewport_primitives(cfg, lib)
    assert sum(1 for p in prims if p.is_blank_cell) == 1


def test_hexagonal_pin_lattice_builds_openmc_geometry() -> None:
    arch = DEFAULT_REGISTRY.get("hexagonal_pin_lattice")
    assert isinstance(arch, HexagonalPinLatticeArchetype)
    lib = _user_pin_library()
    cfg = {
        "pitch_cm": 1.40,
        "height_cm": 100.0,
        "rings": [["fuel_pin"] * 6, ["fuel_pin"]],
        "coolant_material_id": "mat_cool",
    }
    assert arch.validate_geometry(cfg, lib) == []
    geom = arch.build_openmc_geometry(cfg, lib, _dummy_materials())
    assert isinstance(geom, openmc.Geometry)
    assert len(arch.viewport_primitives(cfg, lib)) == 7


def test_square_prismatic_block_with_multiple_channels_and_pins_inside_block() -> None:
    arch = DEFAULT_REGISTRY.get("square_prismatic_block_core")
    assert isinstance(arch, SquarePrismaticBlockArchetype)
    lib = _user_pin_library()
    cool_ch = SubPart(
        "cool_ch", "Coolant Channel", SubPartKind.CHANNEL, CircularShape(1.0), material_id="mat_cool"
    )
    block = SubPart(
        "sq_block",
        "Graphite Block",
        SubPartKind.BLOCK,
        SquareShape(25.0),
        material_id="mat_mod",
        coolant_config=CoolantConfiguration.MULTIPLE_CHANNELS_IN_BLOCKS,
    )
    lib.add(cool_ch)
    lib.add(block)

    cfg = {
        "block_pitch_cm": 25.0,
        "height_cm": 200.0,
        "map": [["sq_block", "sq_block"], ["sq_block", "sq_block"]],
        "block_channels": {
            "sq_block": [
                {"component_id": "fuel_pin", "x_cm": -4.0, "y_cm": 0.0},
                {"component_id": "cool_ch", "x_cm": 4.0, "y_cm": 0.0},
            ]
        },
        "gap_material_id": "mat_cool",
    }
    assert arch.validate_geometry(cfg, lib) == []
    geom = arch.build_openmc_geometry(cfg, lib, _dummy_materials())
    assert isinstance(geom, openmc.Geometry)
    names = [c.name for c in geom.get_all_cells().values()]
    assert any("sq_block_matrix" in n for n in names)
    assert any("sq_block_cool_ch" in n for n in names)
    assert any("sq_block_fuel_pin" in n for n in names)


def test_hexagonal_prismatic_block_with_multiple_channels() -> None:
    arch = DEFAULT_REGISTRY.get("hexagonal_prismatic_block_core")
    assert isinstance(arch, HexagonalPrismaticBlockArchetype)
    lib = _user_pin_library()
    cool_ch = SubPart(
        "he_ch", "Helium Channel", SubPartKind.CHANNEL, CircularShape(0.8), material_id="mat_cool"
    )
    hblock = SubPart(
        "hex_block",
        "Hex Graphite Block",
        SubPartKind.BLOCK,
        HexagonalShape(36.0),
        material_id="mat_mod",
        coolant_config=CoolantConfiguration.MIXED,
    )
    lib.add(cool_ch)
    lib.add(hblock)

    cfg = {
        "block_pitch_cm": 36.0,
        "height_cm": 300.0,
        "rings": [["hex_block"] * 6, ["hex_block"]],
        "block_channels": {
            "hex_block": [
                {"component_id": "fuel_pin", "x_cm": -3.0, "y_cm": 0.0},
                {"component_id": "he_ch", "x_cm": 3.0, "y_cm": 0.0},
            ]
        },
    }
    assert arch.validate_geometry(cfg, lib) == []
    geom = arch.build_openmc_geometry(cfg, lib, _dummy_materials())
    assert isinstance(geom, openmc.Geometry)
    assert len(arch.viewport_primitives(cfg, lib)) == 7
