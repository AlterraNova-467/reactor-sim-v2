"""Blank-cell handling and core growth regression suite (Sections 0.9 and 2.3, M2-T09).

Required Section 2.3 regression checks:
1. Blank core grown twice stays uniformly void (in design map AND OpenMC physics model).
2. Patterned core grown extends seamlessly.
3. Running with a void cell is blocked with warning and quick-fix metadata.
4. Zero placeholder material (e.g. boric acid) is ever inserted.
"""

from __future__ import annotations

import openmc

from physics.geometry import CircularShape, SubPart, SubPartKind, SubPartLibrary
from physics.geometry.archetypes import SquarePinLatticeArchetype
from physics.geometry.blank_cells import (
    check_blank_cells_before_run,
    grow_hex_core,
    grow_square_core,
)


def test_blank_core_grown_twice_stays_uniformly_void() -> None:
    blank = [["", ""], ["", ""]]
    grown_once = grow_square_core(blank, add_rows=1, add_cols=1)
    grown_twice = grow_square_core(grown_once, add_rows=2, add_cols=2)
    assert len(grown_twice) == 5
    assert all(len(row) == 5 for row in grown_twice)
    assert all(cell == "" for row in grown_twice for cell in row)

    # Verify OpenMC physics model keeps every cell strictly void (fill=None)
    arch = SquarePinLatticeArchetype()
    cfg = {"pitch_cm": 1.26, "height_cm": 100.0, "map": grown_twice}
    geom = arch.build_openmc_geometry(cfg, SubPartLibrary(), {})
    for cell in geom.get_all_cells().values():
        if "blank_void" in cell.name:
            assert cell.fill is None

    # Hex blank core grown twice stays uniformly void
    hex_blank = [[""] * 6, [""]]
    hex_g2 = grow_hex_core(grow_hex_core(hex_blank, add_rings=1), add_rings=1)
    assert len(hex_g2) == 4
    assert all(cell == "" for ring in hex_g2 for cell in ring)


def test_patterned_core_grown_extends_seamlessly() -> None:
    checker = [["pin_a", "pin_b"], ["pin_b", "pin_a"]]
    grown = grow_square_core(checker, add_rows=2, add_cols=2)
    assert grown == [
        ["pin_a", "pin_b", "pin_a", "pin_b"],
        ["pin_b", "pin_a", "pin_b", "pin_a"],
        ["pin_a", "pin_b", "pin_a", "pin_b"],
        ["pin_b", "pin_a", "pin_b", "pin_a"],
    ]

    hex_pat = [["pin_a", "pin_b"] * 3, ["pin_a"]]
    hex_grown = grow_hex_core(hex_pat, add_rings=1)
    assert len(hex_grown) == 3
    assert len(hex_grown[0]) == 12
    assert hex_grown[0] == ["pin_a", "pin_b"] * 6


def test_running_with_void_cell_is_blocked_and_clears_when_filled() -> None:
    pin = SubPart("pin_a", "Pin A", SubPartKind.PIN, CircularShape(0.45), material_id="m_fuel")
    lib = SubPartLibrary([pin])

    cfg_with_blank = {"pitch_cm": 1.26, "height_cm": 100.0, "map": [["pin_a", ""], ["pin_a", "pin_a"]]}
    report = check_blank_cells_before_run("square_pin_lattice", cfg_with_blank)
    assert report.run_blocked is True
    assert report.blank_count == 1
    assert "void" in report.warning_message.lower()
    assert "Fill 1 blank cell" in report.quick_fix_label

    cfg_filled = {"pitch_cm": 1.26, "height_cm": 100.0, "map": [["pin_a", "pin_a"], ["pin_a", "pin_a"]]}
    report_ok = check_blank_cells_before_run("square_pin_lattice", cfg_filled)
    assert report_ok.run_blocked is False
    assert report_ok.blank_count == 0

    m_f = openmc.Material(name="f")
    m_f.add_nuclide("U235", 1.0)
    m_f.set_density("g/cm3", 10.0)
    geom = SquarePinLatticeArchetype().build_openmc_geometry(cfg_filled, lib, {"m_fuel": m_f})
    assert isinstance(geom, openmc.Geometry)
