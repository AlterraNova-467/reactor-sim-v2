"""M2-T20 pre-M2 geometry feasibility check (Sections 0.8 NN-35, 0.9, 2.1, 2.3, 4.2 M2).

Builds the AP1000, RBMK-1000, and BWR/4 Mk1 benchmark cores from hidden test
fixtures using only user-defined sub-parts, the Core Archetype Registry, axial
features, control systems, and radial layers, then runs the M2-T10 pre-run
geometry and overlap checks. The fixtures live in tests/fixtures/feasibility/
and are never loaded by any user-facing catalog or Design Library.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import openmc
import pytest

from physics.geometry.archetypes import register_builtin_archetypes
from physics.geometry.axial import AxialLayer, AxialStack
from physics.geometry.checks import (
    check_block_channel_web_clearances,
    check_concentric_pin_rules,
    run_prerun_geometry_checks,
)
from physics.geometry.checks.overlap_rules import annular_shells_overlap
from physics.geometry.control.systems import (
    ControlElementPlacement,
    ControlSystem,
    ControlType,
    InsertionDirection,
    ReferenceControlState,
)
from physics.geometry.radial import RadialLayer, RadialLayerRole, RadialLayerStack
from physics.geometry.registry import DEFAULT_REGISTRY, MVP_ARCHETYPE_IDS
from physics.geometry.shapes import AnnularShape, CircularShape
from physics.geometry.subparts import SubPart, SubPartKind, SubPartLibrary

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
FIXTURE_FILES = (
    "ap1000_feasibility.json",
    "rbmk1000_feasibility.json",
    "bwr4_mk1_feasibility.json",
)


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def catalog_material_ids() -> set[str]:
    ids: set[str] = set()
    for path in (REPO_ROOT / "data" / "materials").rglob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if "material_id" in record:
            ids.add(record["material_id"])
    return ids


def build_subparts(fixture: dict[str, Any]) -> SubPartLibrary:
    design = {"hierarchy": {"sub_parts": fixture["sub_parts"]}}
    return SubPartLibrary.from_design_dict(design)


def build_axial(fixture: dict[str, Any]) -> AxialStack:
    layers = tuple(
        AxialLayer(
            layer_id=item["layer_id"],
            feature=item["feature"],
            z_bottom_cm=item["z_bottom_cm"],
            z_top_cm=item["z_top_cm"],
            material_id=item.get("material_id"),
            enrichment_wt_pct=item.get("enrichment_wt_pct"),
        )
        for item in fixture["axial_layers"]
    )
    return AxialStack(layers=layers)


def build_radial(fixture: dict[str, Any]) -> RadialLayerStack:
    spec = fixture["radial_stack"]
    layers = tuple(
        RadialLayer(
            layer_id=item["layer_id"],
            role=RadialLayerRole(item["role"]),
            inner_radius_cm=item["inner_radius_cm"],
            outer_radius_cm=item["outer_radius_cm"],
            material_id=item.get("material_id"),
        )
        for item in spec["layers"]
    )
    return RadialLayerStack(core_outer_radius_cm=spec["core_outer_radius_cm"], layers=layers)


def openmc_materials(ids: set[str]) -> dict[str, openmc.Material]:
    return {mid: openmc.Material(name=mid) for mid in ids}


def iter_cells(universe: openmc.Universe):
    for cell in universe.cells.values():
        yield cell
        fill = cell.fill
        if isinstance(fill, openmc.Universe):
            yield from iter_cells(fill)
        elif isinstance(fill, openmc.Lattice):
            seen: set[int] = set()
            for row in fill.universes:
                for univ in row:
                    if univ is not None and id(univ) not in seen:
                        seen.add(id(univ))
                        yield from iter_cells(univ)


@pytest.fixture(scope="module", autouse=True)
def _registry() -> None:
    register_builtin_archetypes()


@pytest.mark.parametrize("name", FIXTURE_FILES)
def test_fixture_is_hidden_test_only(name: str) -> None:
    fixture = load_fixture(name)
    assert fixture["fixture_class"] == "hidden_automated_test_fixture"
    assert fixture["test_only"] is True
    assert fixture["user_visible"] is False
    assert fixture["design_library_entry"] is False
    assert fixture["starter_template"] is False
    assert fixture["units"] == "nuclear-si"
    assert fixture["sources"], "every benchmark fixture must cite its public source"


def test_fixtures_are_not_reachable_from_shipped_data_or_ui() -> None:
    fixture_names = {Path(n).stem for n in FIXTURE_FILES} | {"feasibility"}
    scan_roots = [REPO_ROOT / "data", REPO_ROOT / "frontend" / "src", REPO_ROOT / "src-tauri" / "src"]
    hits: list[str] = []
    for root in scan_roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore").lower()
            for token in fixture_names:
                if token in text:
                    hits.append(f"{path.relative_to(REPO_ROOT)}: {token}")
    assert hits == [], f"Hidden feasibility fixtures referenced from shipped data or UI: {hits}"
    for path in (REPO_ROOT / "physics").rglob("*.py"):
        if "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        assert "fixtures/feasibility" not in text, f"{path} loads hidden feasibility fixtures"


@pytest.mark.parametrize("name", FIXTURE_FILES)
def test_only_user_defined_subparts_and_registered_archetype(name: str) -> None:
    fixture = load_fixture(name)
    assert fixture["archetype"] in MVP_ARCHETYPE_IDS
    for part in fixture["sub_parts"]:
        assert part["origin"] == "user_defined"
    library = build_subparts(fixture)
    assert len(library) == len(fixture["sub_parts"])
    assert library.validate_hierarchy() == []
    known = set(library_ids(library))
    for row in fixture["archetype_config"]["map"]:
        for cid in row:
            assert cid != "", "blank cells are not permitted in a benchmark fixture"
            assert cid in known


def library_ids(library: SubPartLibrary) -> list[str]:
    return [part.component_id for part in library.all_parts()]


@pytest.mark.parametrize("name", FIXTURE_FILES)
def test_benchmark_builds_openmc_geometry(name: str) -> None:
    fixture = load_fixture(name)
    library = build_subparts(fixture)
    ids = catalog_material_ids()
    archetype = DEFAULT_REGISTRY.get(fixture["archetype"])
    assert archetype.validate_geometry(fixture["archetype_config"], library) == []
    geometry = archetype.build_openmc_geometry(
        fixture["archetype_config"], library, openmc_materials(ids)
    )
    cells = list(iter_cells(geometry.root_universe))
    assert len(cells) > 0
    axial = build_axial(fixture)
    assert axial.validate() == []
    radial = build_radial(fixture)
    radial_errors = [i for i in radial.validate() if i.severity == "error"]
    assert radial_errors == []
    radial_cells = radial.build_openmc_radial_cells(
        axial.z_min_cm, axial.z_max_cm, openmc_materials(ids)
    )
    assert len(radial_cells) == len(radial.layers)


@pytest.mark.parametrize("name", FIXTURE_FILES)
def test_pin_fuel_clad_rules_pass(name: str) -> None:
    fixture = load_fixture(name)
    for check in fixture["pin_rule_checks"]:
        issues = check_concentric_pin_rules(
            check["pin_id"],
            check["fuel_outer_radius_cm"],
            check["clad_inner_radius_cm"],
            check["clad_outer_radius_cm"],
        )
        assert issues == []


def prerun(fixture: dict[str, Any]):
    return run_prerun_geometry_checks(
        fixture["archetype"],
        fixture["archetype_config"],
        build_subparts(fixture),
        catalog_material_ids(),
        axial_stack=build_axial(fixture),
        radial_stack=build_radial(fixture),
    )


def test_ap1000_prerun_checks_clean() -> None:
    report = prerun(load_fixture("ap1000_feasibility.json"))
    assert [i.code for i in report.issues] == []
    assert report.run_blocked is False
    assert report.overlap_count == 0
    # Radial layer gaps are counted as undefined regions by the M2-T10 report.
    assert report.undefined_region_count == sum(1 for i in report.issues if i.code == "RADIAL_LAYER_GAP")
    assert report.missing_material_count == 0


def test_bwr4_prerun_checks_clean() -> None:
    report = prerun(load_fixture("bwr4_mk1_feasibility.json"))
    assert [i.code for i in report.issues] == []
    assert report.run_blocked is False
    assert report.overlap_count == 0
    # Radial layer gaps are counted as undefined regions by the M2-T10 report.
    assert report.undefined_region_count == sum(1 for i in report.issues if i.code == "RADIAL_LAYER_GAP")
    assert report.missing_material_count == 0


def test_rbmk1000_prerun_has_no_block_channel_overlap_after_g1_annular_fix() -> None:
    """G1 resolved: annular channel sub-parts are checked on their true [r_in, r_out] shells.

    The fuel pins and carrier rod sit inside the bore of the pressure tube and graphite
    rings, and the nested concentric shells only touch at shared radii, so the RBMK-1000
    fixture reports 0 OVERLAP_BLOCK_CHANNELS errors. The two RADIAL_LAYER_GAP warnings
    (gap G5) remain.
    """
    fixture = load_fixture("rbmk1000_feasibility.json")
    report = prerun(fixture)
    codes = [i.code for i in report.issues]
    assert codes.count("OVERLAP_BLOCK_CHANNELS") == 0, [
        i.message for i in report.issues if i.code == "OVERLAP_BLOCK_CHANNELS"
    ]
    assert set(codes) <= {"RADIAL_LAYER_GAP"}, codes
    assert all(i.severity == "warning" for i in report.issues)
    assert report.run_blocked is False
    assert report.overlap_count == 0
    # Radial layer gaps are counted as undefined regions by the M2-T10 report.
    assert report.undefined_region_count == sum(1 for i in report.issues if i.code == "RADIAL_LAYER_GAP")
    assert report.missing_material_count == 0
    # Every fuel pin lies wholly inside the pressure tube bore.
    placements = fixture["archetype_config"]["block_channels"]["rb.fuel_block"]
    library = build_subparts(fixture)
    tube = library.require("rb.pressure_tube").shape
    for pl in placements:
        if pl["component_id"] == "rb.fuel_pin":
            dist = math.hypot(pl["x_cm"], pl["y_cm"])
            pin_r = library.require("rb.fuel_pin").shape.bounding_radius_cm()
            assert dist + pin_r < tube.inner_radius_cm


def _g1_library() -> SubPartLibrary:
    return SubPartLibrary(
        [
            SubPart("tube", "Annular Tube", SubPartKind.CHANNEL, AnnularShape(4.0, 4.4), material_id="m_tube"),
            SubPart("rings", "Annular Rings", SubPartKind.STRUCTURAL_ELEMENT, AnnularShape(4.4, 5.7), material_id="m_rings"),
            SubPart("rod", "Annular Carrier Rod", SubPartKind.STRUCTURAL_ELEMENT, AnnularShape(0.625, 0.75), material_id="m_rod"),
            SubPart("pin", "Solid Pin", SubPartKind.PIN, CircularShape(0.68), material_id="m_pin"),
            SubPart("solid", "Solid Channel", SubPartKind.CHANNEL, CircularShape(2.0), material_id="m_solid"),
        ]
    )


def _g1_overlaps(placements: list[dict[str, Any]]) -> list[str]:
    issues = check_block_channel_web_clearances("blk", "square", 25.0, placements, _g1_library())
    return [i.location for i in issues if i.code == "OVERLAP_BLOCK_CHANNELS"]


def test_g1_pin_wholly_inside_annular_bore_is_not_an_overlap() -> None:
    # Pin outer edge at 1.6 + 0.68 = 2.28 cm < tube inner radius 4.0 cm.
    assert _g1_overlaps([
        {"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "pin", "x_cm": 1.6, "y_cm": 0.0},
    ]) == []
    # Concentric solid pin inside the bore.
    assert _g1_overlaps([
        {"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "pin", "x_cm": 0.0, "y_cm": 0.0},
    ]) == []
    # Carrier rod annulus inside the bore.
    assert _g1_overlaps([
        {"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "rod", "x_cm": 0.0, "y_cm": 0.0},
    ]) == []


def test_g1_pin_intersecting_annular_shell_is_an_overlap() -> None:
    # Pin outer edge at 3.6 + 0.68 = 4.28 cm, inside the tube shell [4.0, 4.4].
    assert _g1_overlaps([
        {"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "pin", "x_cm": 3.6, "y_cm": 0.0},
    ]) == ["blk:tube[0]<->pin[1]"]
    # Pin crossing the tube from outside: centre 4.6 cm, inner edge 3.92 cm < 4.0 cm.
    assert _g1_overlaps([
        {"component_id": "pin", "x_cm": 4.6, "y_cm": 0.0},
        {"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0},
    ]) == ["blk:pin[0]<->tube[1]"]


def test_g1_pin_outside_annular_shell_is_not_an_overlap() -> None:
    # Pin inner edge at 6.5 - 0.68 = 5.82 cm > tube outer radius 4.4 cm.
    assert _g1_overlaps([
        {"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "pin", "x_cm": 6.5, "y_cm": 0.0},
    ]) == []


def test_g1_nested_concentric_annuli_touching_or_separated_are_not_overlaps() -> None:
    # Tube [4.0, 4.4] and rings [4.4, 5.7] share the radius 4.4 cm (contact only).
    assert _g1_overlaps([
        {"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "rings", "x_cm": 0.0, "y_cm": 0.0},
    ]) == []
    # Offset rings whose shell crosses the tube shell is an overlap.
    assert _g1_overlaps([
        {"component_id": "tube", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "rings", "x_cm": 1.0, "y_cm": 0.0},
    ]) == ["blk:tube[0]<->rings[1]"]


def test_g1_solid_disk_channels_keep_bounding_radius_rule() -> None:
    # Two solid disks of radius 2.0 cm with centres 3.0 cm apart overlap.
    assert _g1_overlaps([
        {"component_id": "solid", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "solid", "x_cm": 3.0, "y_cm": 0.0},
    ]) == ["blk:solid[0]<->solid[1]"]
    # Solid disk inside an annular bore is not an overlap; a solid disk crossing it is.
    assert _g1_overlaps([
        {"component_id": "rings", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "solid", "x_cm": 0.0, "y_cm": 0.0},
    ]) == []
    assert _g1_overlaps([
        {"component_id": "rings", "x_cm": 0.0, "y_cm": 0.0},
        {"component_id": "solid", "x_cm": 3.0, "y_cm": 0.0},
    ]) == ["blk:rings[0]<->solid[1]"]


def test_g1_annular_shells_overlap_predicate() -> None:
    assert annular_shells_overlap(0.0, 4.0, 4.4, 0.0, 0.68) is False
    assert annular_shells_overlap(3.6, 4.0, 4.4, 0.0, 0.68) is True
    assert annular_shells_overlap(0.0, 4.0, 4.4, 4.4, 5.7) is False
    assert annular_shells_overlap(0.0, 4.0, 4.4, 4.3, 5.7) is True
    assert annular_shells_overlap(9.0, 4.0, 4.4, 4.0, 4.4) is False
    assert annular_shells_overlap(3.0, 0.0, 2.0, 0.0, 2.0) is True


def test_ap1000_counts_match_cited_core() -> None:
    fixture = load_fixture("ap1000_feasibility.json")
    grid = fixture["archetype_config"]["map"]
    assemblies = sum(row.count("ap.assembly_envelope") for row in grid)
    assert assemblies == 157
    placements = fixture["archetype_config"]["block_channels"]["ap.assembly_envelope"]
    assert len(placements) == 289
    assert sum(1 for p in placements if p["component_id"] == "ap.fuel_rod") == 264
    assert sum(1 for p in placements if p["component_id"] == "ap.guide_thimble") == 24
    assert sum(1 for p in placements if p["component_id"] == "ap.instrument_tube") == 1
    assert fixture["archetype_config"]["height_cm"] == 426.72


def test_bwr4_counts_match_cited_core() -> None:
    fixture = load_fixture("bwr4_mk1_feasibility.json")
    grid = fixture["archetype_config"]["map"]
    assert sum(row.count("bw.channel_box") for row in grid) == 764
    assert sum(row.count("bw.reflector_cell") for row in grid) == 124
    assert len(fixture["archetype_config"]["block_channels"]["bw.channel_box"]) == 49
    assert fixture["archetype_config"]["height_cm"] == 365.76


def test_rbmk1000_bundle_has_18_pins_on_two_rings() -> None:
    fixture = load_fixture("rbmk1000_feasibility.json")
    placements = fixture["archetype_config"]["block_channels"]["rb.fuel_block"]
    pins = [p for p in placements if p["component_id"] == "rb.fuel_pin"]
    assert len(pins) == 18
    radii = sorted({round(math.hypot(p["x_cm"], p["y_cm"]), 6) for p in pins})
    assert radii == [1.6, 3.1]
    assert fixture["archetype_config"]["height_cm"] == 700.0
    assert fixture["archetype_config"]["block_pitch_cm"] == 25.0


def test_control_systems_construct_for_each_benchmark() -> None:
    ap = load_fixture("ap1000_feasibility.json")
    ap_lib = build_subparts(ap)
    rcca = ControlSystem(
        control_id="ap.rcca_bank",
        control_type=ControlType.ROD_CLUSTER,
        component_ids=("ap.guide_thimble",),
        reference_state=ReferenceControlState.ARO,
        placements=(
            ControlElementPlacement(
                component_id="ap.guide_thimble",
                x_cm=0.0,
                y_cm=0.0,
                z_bottom_cm=0.0,
                z_top_cm=426.72,
                insertion_fraction=0.0,
            ),
        ),
        core_z_bottom_cm=0.0,
        core_z_top_cm=426.72,
        insertion_direction=InsertionDirection(ap["control_insertion_direction"]),
    )
    assert rcca.validate(ap_lib) == []

    bw = load_fixture("bwr4_mk1_feasibility.json")
    bw_lib = build_subparts(bw)
    positions = bw["control_blade_positions_cm"]
    assert len(positions) == 185
    blades = ControlSystem(
        control_id="bw.cruciform_blades",
        control_type=ControlType.CRUCIFORM_BLADE,
        component_ids=("bw.control_blade",),
        reference_state=ReferenceControlState.ARI,
        placements=tuple(
            ControlElementPlacement(
                component_id="bw.control_blade",
                x_cm=x,
                y_cm=y,
                z_bottom_cm=0.0,
                z_top_cm=365.76,
                insertion_fraction=1.0,
                blade_span_cm=2.0 * 12.3825,
                blade_thickness_cm=0.79248,
            )
            for x, y in positions
        ),
        core_z_bottom_cm=0.0,
        core_z_top_cm=365.76,
        insertion_direction=InsertionDirection(bw["control_insertion_direction"]),
    )
    assert blades.validate(bw_lib) == []
    cells = blades.build_openmc_cells(bw_lib, openmc_materials(catalog_material_ids()))
    assert len(cells) == 185

    rb = load_fixture("rbmk1000_feasibility.json")
    rb_lib = build_subparts(rb)
    cps = ControlSystem(
        control_id="rb.cps_rods",
        control_type=ControlType.INDIVIDUAL_RODS,
        component_ids=("rb.cps_absorber",),
        reference_state=ReferenceControlState.ARI,
        placements=(
            ControlElementPlacement(
                component_id="rb.cps_absorber",
                x_cm=0.0,
                y_cm=0.0,
                z_bottom_cm=0.0,
                z_top_cm=700.0,
                insertion_fraction=1.0,
            ),
        ),
        core_z_bottom_cm=0.0,
        core_z_top_cm=700.0,
        insertion_direction=InsertionDirection(rb["control_insertion_direction"]),
    )
    assert cps.validate(rb_lib) == []
