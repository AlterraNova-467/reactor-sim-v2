"""M3-T03 tests for BWR square-annulus channel box wall (B1) and bottom-entry blades (B4)."""

from __future__ import annotations

import json
from pathlib import Path

import openmc
import pytest

from physics.geometry.archetypes import register_builtin_archetypes
from physics.geometry.checks import run_prerun_geometry_checks
from physics.geometry.control import (
    ControlElementPlacement,
    ControlSystem,
    ControlType,
    InsertionDirection,
    ReferenceControlState,
)
from physics.geometry.registry import DEFAULT_REGISTRY
from physics.geometry.shapes import CircularShape, SquareShape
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


def test_bwr4_channel_box_wall_is_distinct_zircaloy4_region() -> None:
    fixture = json.loads(
        (REPO_ROOT / "tests/fixtures/feasibility/bwr4_mk1_feasibility.json").read_text(
            encoding="utf-8"
        )
    )
    lib = SubPartLibrary.from_design_dict({"hierarchy": {"sub_parts": fixture["sub_parts"]}})
    mat_ids: set[str] = set()
    for path in (REPO_ROOT / "data/materials").rglob("*.json"):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if "material_id" in rec:
            mat_ids.add(rec["material_id"])
    mats = {mid: openmc.Material(name=mid) for mid in mat_ids}

    arch = DEFAULT_REGISTRY.get(fixture["archetype"])
    geom = arch.build_openmc_geometry(fixture["archetype_config"], lib, mats)

    grid = fixture["archetype_config"]["map"]
    pitch = float(fixture["archetype_config"]["block_pitch_cm"])
    nrows, ncols = len(grid), len(grid[0])
    box_xy = None
    for r_idx, row in enumerate(grid):
        for c_idx, cid in enumerate(row):
            if cid == "bw.channel_box":
                box_xy = ((c_idx - 0.5 * (ncols - 1)) * pitch, (0.5 * (nrows - 1) - r_idx) * pitch)
                break
        if box_xy is not None:
            break
    assert box_xy is not None
    bx, by = box_xy

    # Inside channel wall (inner half-width = 13.40612/2 = 6.70306 cm; outermost pin edge = 6.33857 cm):
    assert _cell_mat_name(geom, (bx + 6.55, by, 0.0)) == "coolant.h2o"
    # Inside Zircaloy-4 channel wall [6.70306, 6.90626] cm:
    assert _cell_mat_name(geom, (bx + 6.80, by, 0.0)) == "clad.zircaloy_4"
    # Outside channel wall (bypass water [6.90626, 7.62] cm):
    assert _cell_mat_name(geom, (bx + 7.30, by, 0.0)) == "coolant.h2o"


def test_block_wall_overlap_and_missing_material_block_prerun() -> None:
    lib = SubPartLibrary(
        [
            SubPart("pin", "Pin", SubPartKind.PIN, CircularShape(0.7), material_id="fuel.uo2"),
            SubPart("blk", "Box", SubPartKind.BLOCK, SquareShape(10.0), material_id="coolant.h2o"),
        ]
    )
    cfg = {
        "block_pitch_cm": 10.0,
        "height_cm": 20.0,
        "map": [["blk"]],
        "block_channels": {"blk": [{"component_id": "pin", "x_cm": 4.2, "y_cm": 0.0}]},
        "block_walls": {
            "blk": {
                "inner_width_cm": 9.0,
                "outer_width_cm": 9.6,
                "material_id": "missing.zirc",
            }
        },
    }
    report = run_prerun_geometry_checks(
        "square_prismatic_block_core", cfg, lib, {"fuel.uo2", "coolant.h2o"}
    )
    codes = {i.code for i in report.issues}
    assert report.run_blocked is True
    assert "OVERLAP_CHANNEL_EXCEEDS_BLOCK" in codes
    assert "MISSING_MATERIAL" in codes


def test_bottom_entry_blade_partial_insertion_and_ari_unchanged() -> None:
    lib = SubPartLibrary(
        [
            SubPart(
                "blade",
                "Cruciform Blade",
                SubPartKind.CONTROL_ELEMENT,
                CircularShape(1.0),
                material_id="absorber.b4c",
            )
        ]
    )
    mats = {"absorber.b4c": openmc.Material(name="absorber.b4c")}

    pl_partial = ControlElementPlacement(
        component_id="blade",
        x_cm=0.0,
        y_cm=0.0,
        z_bottom_cm=0.0,
        z_top_cm=365.76,
        insertion_fraction=0.4,
        blade_span_cm=24.765,
        blade_thickness_cm=0.79248,
    )
    assert pl_partial.active_z_bounds(InsertionDirection.BOTTOM_ENTRY) == pytest.approx((0.0, 146.304))
    assert pl_partial.active_z_bounds(InsertionDirection.TOP_ENTRY) == pytest.approx((219.456, 365.76))

    sys_bottom = ControlSystem(
        control_id="bwr_bottom",
        control_type=ControlType.CRUCIFORM_BLADE,
        component_ids=("blade",),
        reference_state=ReferenceControlState.USER_DEFINED_POSITION,
        placements=(pl_partial,),
        core_z_bottom_cm=0.0,
        core_z_top_cm=365.76,
        insertion_direction=InsertionDirection.BOTTOM_ENTRY,
    )
    cells = sys_bottom.build_openmc_cells(lib, mats)
    assert len(cells) == 1
    geom = openmc.Geometry(cells)
    assert geom.find((0.0, 0.0, 50.0))[-1].fill.name == "absorber.b4c"
    assert geom.find((0.0, 0.0, 300.0)) == []

    pl_ari = ControlElementPlacement(
        component_id="blade",
        x_cm=0.0,
        y_cm=0.0,
        z_bottom_cm=0.0,
        z_top_cm=365.76,
        insertion_fraction=1.0,
        blade_span_cm=24.765,
        blade_thickness_cm=0.79248,
    )
    assert pl_ari.active_z_bounds(InsertionDirection.BOTTOM_ENTRY) == (0.0, 365.76)
    assert pl_ari.active_z_bounds(InsertionDirection.TOP_ENTRY) == (0.0, 365.76)


def test_missing_insertion_direction_is_rejected_not_defaulted() -> None:
    lib = SubPartLibrary(
        [
            SubPart(
                "blade",
                "Cruciform Blade",
                SubPartKind.CONTROL_ELEMENT,
                CircularShape(1.0),
                material_id="absorber.b4c",
            )
        ]
    )
    sys_no_dir = ControlSystem(
        control_id="no_dir",
        control_type=ControlType.CRUCIFORM_BLADE,
        component_ids=("blade",),
        reference_state=ReferenceControlState.ARI,
        placements=(
            ControlElementPlacement(
                "blade", 0.0, 0.0, 0.0, 365.76, insertion_fraction=1.0, blade_span_cm=24.0, blade_thickness_cm=0.8
            ),
        ),
        core_z_bottom_cm=0.0,
        core_z_top_cm=365.76,
    )
    issues = sys_no_dir.validate(lib)
    assert any(i.code == "MISSING_INSERTION_DIRECTION" for i in issues)
    with pytest.raises(ValueError, match="insertion_direction"):
        sys_no_dir.build_openmc_cells(lib, {"absorber.b4c": openmc.Material(name="absorber.b4c")})
