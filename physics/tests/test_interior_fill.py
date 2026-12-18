"""M3-T01 tests for explicit interior_fill on annular channels (Nuclear engineer watch item G2)."""

from __future__ import annotations

import json
from pathlib import Path

import openmc
import pytest

from physics.geometry.archetypes import register_builtin_archetypes
from physics.geometry.checks import run_prerun_geometry_checks
from physics.geometry.registry import DEFAULT_REGISTRY
from physics.geometry.shapes import AnnularShape, CircularShape, SquareShape
from physics.geometry.subparts import SubPart, SubPartKind, SubPartLibrary

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def _reg() -> None:
    register_builtin_archetypes()


def _cell_mat_name(geom: openmc.Geometry, point: tuple[float, float, float]) -> str | None:
    found = geom.find(point)
    cell = found[-1] if found else None
    if cell is None or cell.fill is None:
        return None
    return cell.fill.name


def test_interior_fill_rejected_on_non_annular_shape() -> None:
    with pytest.raises(ValueError, match="only supported on annular"):
        SubPart(
            component_id="bad_pin",
            name="Bad Pin",
            kind=SubPartKind.PIN,
            shape=CircularShape(1.0),
            material_id="fuel.uo2",
            interior_fill="coolant.h2o",
        )


def test_annular_without_interior_fill_preserves_matrix_in_bore() -> None:
    lib = SubPartLibrary(
        [
            SubPart("tube", "Tube", SubPartKind.CHANNEL, AnnularShape(4.0, 4.4), material_id="m_clad"),
            SubPart("blk", "Block", SubPartKind.BLOCK, SquareShape(25.0), material_id="m_graphite"),
        ]
    )
    mats = {m: openmc.Material(name=m) for m in ("m_clad", "m_graphite")}
    cfg = {
        "block_pitch_cm": 25.0,
        "height_cm": 100.0,
        "map": [["blk"]],
        "block_channels": {"blk": [{"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0}]},
    }
    geom = DEFAULT_REGISTRY.get("square_prismatic_block_core").build_openmc_geometry(cfg, lib, mats)
    # Without explicit interior_fill, bore remains block matrix (no inferred coolant).
    assert _cell_mat_name(geom, (0.0, 0.0, 0.0)) == "m_graphite"
    assert _cell_mat_name(geom, (4.2, 0.0, 0.0)) == "m_clad"
    assert _cell_mat_name(geom, (8.0, 0.0, 0.0)) == "m_graphite"


def test_annular_with_interior_fill_and_nested_placements() -> None:
    lib = SubPartLibrary(
        [
            SubPart(
                "tube",
                "Tube",
                SubPartKind.CHANNEL,
                AnnularShape(4.0, 4.4),
                material_id="m_clad",
                interior_fill="m_coolant",
            ),
            SubPart(
                "carrier",
                "Carrier",
                SubPartKind.STRUCTURAL_ELEMENT,
                AnnularShape(0.625, 0.75),
                material_id="m_clad",
                interior_fill="m_inner_coolant",
            ),
            SubPart("pin", "Pin", SubPartKind.PIN, CircularShape(0.5), material_id="m_fuel"),
            SubPart("blk", "Block", SubPartKind.BLOCK, SquareShape(25.0), material_id="m_graphite"),
        ]
    )
    mats = {
        m: openmc.Material(name=m)
        for m in ("m_clad", "m_coolant", "m_inner_coolant", "m_fuel", "m_graphite")
    }
    cfg = {
        "block_pitch_cm": 25.0,
        "height_cm": 100.0,
        "map": [["blk"]],
        "block_channels": {
            "blk": [
                {"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0},
                {"component_id": "carrier", "x_cm": 0.0, "y_cm": 0.0},
                {"component_id": "pin", "x_cm": 2.0, "y_cm": 0.0},
            ]
        },
    }
    geom = DEFAULT_REGISTRY.get("square_prismatic_block_core").build_openmc_geometry(cfg, lib, mats)
    # Innermost carrier bore uses carrier's explicit interior_fill
    assert _cell_mat_name(geom, (0.0, 0.0, 0.0)) == "m_inner_coolant"
    # Carrier shell
    assert _cell_mat_name(geom, (0.68, 0.0, 0.0)) == "m_clad"
    # Tube bore outside carrier and pin uses tube's explicit interior_fill
    assert _cell_mat_name(geom, (1.1, 0.0, 0.0)) == "m_coolant"
    assert _cell_mat_name(geom, (0.0, 2.5, 0.0)) == "m_coolant"
    # Nested fuel pin inside tube bore
    assert _cell_mat_name(geom, (2.0, 0.0, 0.0)) == "m_fuel"
    # Tube shell
    assert _cell_mat_name(geom, (4.2, 0.0, 0.0)) == "m_clad"
    # Block graphite outside tube
    assert _cell_mat_name(geom, (8.0, 0.0, 0.0)) == "m_graphite"


def test_missing_interior_fill_material_blocks_prerun() -> None:
    lib = SubPartLibrary(
        [
            SubPart(
                "tube",
                "Tube",
                SubPartKind.CHANNEL,
                AnnularShape(4.0, 4.4),
                material_id="m_clad",
                interior_fill="missing.coolant",
            ),
            SubPart("blk", "Block", SubPartKind.BLOCK, SquareShape(25.0), material_id="m_graphite"),
        ]
    )
    cfg = {
        "block_pitch_cm": 25.0,
        "height_cm": 100.0,
        "map": [["blk"]],
        "block_channels": {"blk": [{"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0}]},
    }
    report = run_prerun_geometry_checks(
        "square_prismatic_block_core", cfg, lib, {"m_clad", "m_graphite"}
    )
    assert report.run_blocked is True
    assert report.missing_material_count == 1
    assert any(i.code == "MISSING_MATERIAL" and "interior_fill" in i.location for i in report.issues)


def test_rbmk1000_pressure_tube_bore_samples_coolant_not_graphite() -> None:
    fixture = json.loads(
        (REPO_ROOT / "tests/fixtures/feasibility/rbmk1000_feasibility.json").read_text(
            encoding="utf-8"
        )
    )
    lib = SubPartLibrary.from_design_dict({"hierarchy": {"sub_parts": fixture["sub_parts"]}})
    assert lib.require("rb.pressure_tube").interior_fill == "coolant.h2o"
    assert lib.require("rb.cps_tube").interior_fill == "coolant.h2o"

    mat_ids: set[str] = set()
    for path in (REPO_ROOT / "data/materials").rglob("*.json"):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if "material_id" in rec:
            mat_ids.add(rec["material_id"])
    mats = {mid: openmc.Material(name=mid) for mid in mat_ids}

    arch = DEFAULT_REGISTRY.get(fixture["archetype"])
    geom = arch.build_openmc_geometry(fixture["archetype_config"], lib, mats)

    # Find a fuel_block cell center in the 50x50 grid
    grid = fixture["archetype_config"]["map"]
    pitch = float(fixture["archetype_config"]["block_pitch_cm"])
    nrows, ncols = len(grid), len(grid[0])
    fuel_xy = None
    for r_idx, row in enumerate(grid):
        for c_idx, cid in enumerate(row):
            if cid == "rb.fuel_block":
                fuel_xy = ((c_idx - 0.5 * (ncols - 1)) * pitch, (0.5 * (nrows - 1) - r_idx) * pitch)
                break
        if fuel_xy is not None:
            break
    assert fuel_xy is not None
    fx, fy = fuel_xy

    # Bore points between carrier rod (r=0.75) and inner/outer pin rings (r=1.6, 3.1), inside r=4.0:
    # (fx + 0.85, fy) -> r=0.85 cm (between carrier rod r=0.75 and inner pin edge 0.92)
    # (fx + 0.85, fy + 0.85) -> r=1.10 cm at 90 deg (open bore between inner pins)
    # (fx, fy + 2.35) -> r=2.35 cm (between inner and outer pin rings)
    # (fx, fy) -> inside carrier rod bore (r=0 < 0.625)
    assert _cell_mat_name(geom, (fx + 0.85, fy, 0.0)) == "coolant.h2o"
    assert _cell_mat_name(geom, (fx, fy + 1.1, 0.0)) == "coolant.h2o"
    assert _cell_mat_name(geom, (fx, fy + 2.35, 0.0)) == "coolant.h2o"
    assert _cell_mat_name(geom, (fx, fy, 0.0)) == "coolant.h2o"
    # Pressure tube wall at r=4.2 cm
    assert _cell_mat_name(geom, (fx + 4.2, fy, 0.0)) == "clad.zircaloy_2"
    # Graphite block matrix outside graphite rings (r=5.7 cm)
    assert _cell_mat_name(geom, (fx + 8.0, fy, 0.0)) == "moderator.graphite_gr280"

    # G1 overlap check remains 0 OVERLAP_BLOCK_CHANNELS errors
    report = run_prerun_geometry_checks(
        fixture["archetype"], fixture["archetype_config"], lib, mat_ids
    )
    assert all(i.code != "OVERLAP_BLOCK_CHANNELS" for i in report.issues)
    assert report.run_blocked is False
