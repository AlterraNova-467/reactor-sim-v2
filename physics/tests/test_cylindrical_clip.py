"""M3-T02 tests for cylindrical clipping of rectangular lattices and radial-layer checks (G4/A2)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import openmc
import pytest

from physics.geometry.archetypes import register_builtin_archetypes
from physics.geometry.checks import run_prerun_geometry_checks
from physics.geometry.radial import RadialLayer, RadialLayerRole, RadialLayerStack
from physics.geometry.registry import DEFAULT_REGISTRY
from physics.geometry.shapes import CircularShape, SquareShape
from physics.geometry.subparts import SubPart, SubPartKind, SubPartLibrary

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def _reg() -> None:
    register_builtin_archetypes()


def _catalog_mat_ids() -> set[str]:
    ids: set[str] = set()
    for path in (REPO_ROOT / "data/materials").rglob("*.json"):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if "material_id" in rec:
            ids.add(rec["material_id"])
    return ids


def test_unclipped_lattice_crossing_radial_layer_blocks_prerun() -> None:
    lib = SubPartLibrary(
        [SubPart("pin", "Fuel Pin", SubPartKind.PIN, CircularShape(0.4), material_id="fuel.uo2")]
    )
    # 5x5 lattice, pitch=2.0 -> half-width=5.0, corner=7.071 cm > barrel r_in=5.5 cm
    cfg = {
        "pitch_cm": 2.0,
        "height_cm": 10.0,
        "coolant_material_id": "coolant.h2o",
        "map": [["pin"] * 5 for _ in range(5)],
    }
    radial = RadialLayerStack(
        core_outer_radius_cm=5.0,
        layers=(
            RadialLayer("barrel", RadialLayerRole.CORE_BARREL, 5.5, 6.0, "clad.ss304"),
        ),
    )
    report = run_prerun_geometry_checks(
        "square_pin_lattice",
        cfg,
        lib,
        {"fuel.uo2", "coolant.h2o", "clad.ss304"},
        radial_stack=radial,
    )
    assert report.run_blocked is True
    assert any(i.code == "OVERLAP_LATTICE_RADIAL_LAYER" for i in report.issues)


def test_no_silent_geometry_change_without_declared_clip() -> None:
    lib = SubPartLibrary(
        [SubPart("blk", "Block", SubPartKind.BLOCK, SquareShape(10.0), material_id="fuel.uo2")]
    )
    mats = {"fuel.uo2": openmc.Material(name="fuel.uo2")}
    cfg = {
        "block_pitch_cm": 10.0,
        "height_cm": 20.0,
        "map": [["blk", "blk"], ["blk", "blk"]],
    }
    geom = DEFAULT_REGISTRY.get("square_prismatic_block_core").build_openmc_geometry(cfg, lib, mats)
    # Corner (9.5, 9.5) is inside the 20x20 square box (r=13.44 > 10.0)
    found = geom.find((9.5, 9.5, 0.0))
    assert found and found[-1].fill.name == "fuel.uo2"


def test_clipped_lattice_excludes_corner_cells_and_fills_surrounding_material() -> None:
    lib = SubPartLibrary(
        [SubPart("blk", "Block", SubPartKind.BLOCK, SquareShape(10.0), material_id="fuel.uo2")]
    )
    mats = {
        "fuel.uo2": openmc.Material(name="fuel.uo2"),
        "coolant.h2o": openmc.Material(name="coolant.h2o"),
    }
    # 3x3 lattice, pitch=10.0: center cell corner r=7.07, edge cells r_max=15.81, corner cells r_max=21.21
    # Clip at r=16.0: center + 4 edge cells kept (r_max <= 15.81), 4 corner cells excluded
    cfg = {
        "block_pitch_cm": 10.0,
        "height_cm": 20.0,
        "map": [["blk"] * 3 for _ in range(3)],
        "cylindrical_clip": {
            "radial_layer_id": "barrel",
            "radius_cm": 16.0,
            "surrounding_material_id": "coolant.h2o",
        },
    }
    geom = DEFAULT_REGISTRY.get("square_prismatic_block_core").build_openmc_geometry(cfg, lib, mats)
    # Center and axial-neighbor cells stay fuel
    assert geom.find((0.0, 0.0, 0.0))[-1].fill.name == "fuel.uo2"
    assert geom.find((10.0, 0.0, 0.0))[-1].fill.name == "fuel.uo2"
    # Corner cell position (10.0, 10.0) is inside r=16.0 (r=14.14) but excluded -> filled with surrounding coolant
    assert geom.find((10.0, 10.0, 0.0))[-1].fill.name == "coolant.h2o"
    # Outside the clip cylinder (r=16.5) no core lattice cell exists
    assert geom.find((16.5, 0.0, 0.0)) == []


def test_clip_validation_catches_bad_layer_radius_and_material() -> None:
    lib = SubPartLibrary(
        [SubPart("blk", "Block", SubPartKind.BLOCK, SquareShape(10.0), material_id="fuel.uo2")]
    )
    radial = RadialLayerStack(
        core_outer_radius_cm=15.0,
        layers=(RadialLayer("barrel", RadialLayerRole.CORE_BARREL, 16.0, 18.0, "clad.ss304"),),
    )
    cfg = {
        "block_pitch_cm": 10.0,
        "height_cm": 20.0,
        "map": [["blk"] * 3 for _ in range(3)],
        "cylindrical_clip": {
            "radial_layer_id": "barrel",
            "radius_cm": 17.0,
            "surrounding_material_id": "missing.mat",
        },
    }
    report = run_prerun_geometry_checks(
        "square_prismatic_block_core",
        cfg,
        lib,
        {"fuel.uo2", "clad.ss304"},
        radial_stack=radial,
    )
    codes = {i.code for i in report.issues}
    assert report.run_blocked is True
    assert "CLIP_RADIUS_MISMATCH" in codes
    assert "MISSING_MATERIAL" in codes


def test_ap1000_builds_with_no_lattice_cell_inside_core_barrel_wall() -> None:
    fixture = json.loads(
        (REPO_ROOT / "tests/fixtures/feasibility/ap1000_feasibility.json").read_text(
            encoding="utf-8"
        )
    )
    lib = SubPartLibrary.from_design_dict({"hierarchy": {"sub_parts": fixture["sub_parts"]}})
    mat_ids = _catalog_mat_ids()
    mats = {mid: openmc.Material(name=mid) for mid in mat_ids}
    arch = DEFAULT_REGISTRY.get(fixture["archetype"])

    geom = arch.build_openmc_geometry(fixture["archetype_config"], lib, mats)
    # Core barrel is [169.8625, 174.9425] cm -> no lattice cell at r=172.0 cm
    assert geom.find((172.0, 0.0, 0.0)) == []
    assert geom.find((121.6, 121.6, 0.0)) == []  # r=171.97 cm on diagonal
    # Inside clip boundary between fuel assemblies and core barrel -> surrounding coolant.h2o
    assert geom.find((167.0, 0.0, 0.0))[-1].fill.name == "coolant.h2o"
    # Removing cylindrical_clip triggers OVERLAP_LATTICE_RADIAL_LAYER
    unclipped = copy.deepcopy(fixture["archetype_config"])
    del unclipped["cylindrical_clip"]
    spec = fixture["radial_stack"]
    radial = RadialLayerStack(
        core_outer_radius_cm=spec["core_outer_radius_cm"],
        layers=tuple(
            RadialLayer(l["layer_id"], RadialLayerRole(l["role"]), l["inner_radius_cm"], l["outer_radius_cm"], l.get("material_id"))
            for l in spec["layers"]
        ),
    )
    report = run_prerun_geometry_checks(
        fixture["archetype"], unclipped, lib, mat_ids, radial_stack=radial
    )
    assert report.run_blocked is True
    assert any(i.code == "OVERLAP_LATTICE_RADIAL_LAYER" for i in report.issues)
