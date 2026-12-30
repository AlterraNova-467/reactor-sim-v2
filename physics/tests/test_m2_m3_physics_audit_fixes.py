"""Regression tests for the M2/M3 physics audit P0 and P1 findings."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import openmc
import pytest

from physics.geometry.archetypes import register_builtin_archetypes
from physics.geometry.archetypes.builders import (
    build_subpart_universe,
    build_triso_particle_universe,
)
from physics.geometry.extent import (
    CoreExtentError,
    align_axial_stack_to_active_height,
    resolve_core_bounding_box,
    resolve_core_height_cm,
)
from physics.geometry.packing.triso_packing import pack_triso_in_cylinder, pack_triso_in_sphere
from physics.geometry.registry import DEFAULT_REGISTRY
from physics.geometry.shapes import CircularShape, TrisoChannelShape
from physics.geometry.subparts import SubPart, SubPartKind, SubPartLibrary
from physics.materials.catalog import load_material
from physics.neutronics.axial_attach import parse_axial_stack
from physics.neutronics.materials_builder import (
    CatalogRangeError,
    MissingIsotopicVectorError,
    build_openmc_material,
)
from physics.neutronics.model_builder import build_full_core_openmc_model
from physics.neutronics.shielding import inspect_radial_cells
from physics.neutronics.tallies import _resolve_instance_xy_cm
from physics.neutronics.tallies import resolve_core_bounding_box as tally_bbox

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"

# AGR-1 TRISO dimensions already used by physics/tests/test_subparts.py.
TRISO_KERNEL_RADIUS_CM = 0.02125
TRISO_BUFFER_THICKNESS_CM = 0.01
TRISO_IPYC_THICKNESS_CM = 0.004
TRISO_SIC_THICKNESS_CM = 0.0035
TRISO_OPYC_THICKNESS_CM = 0.004
TRISO_COMPACT_RADIUS_CM = 0.6225


def _sab_tables() -> set[str]:
    return {
        "c_H_in_H2O",
        "c_D_in_D2O",
        "c_O_in_D2O",
        "c_Graphite_10p",
        "c_Graphite_30p",
        "c_Be",
        "c_Be_in_BeO",
        "c_O_in_BeO",
    }


def _build_catalog_material(material_id: str, **kwargs: Any):
    return build_openmc_material(
        load_material(material_id),
        available_sab_tables=_sab_tables(),
        library_name="ENDF/B-VIII.0",
        **kwargs,
    )


def _nuclide_percents(mat: openmc.Material) -> dict[str, float]:
    return {entry.name: float(entry.percent) for entry in mat.nuclides}


def _nuclide_names(mat: openmc.Material) -> set[str]:
    return {entry.name for entry in mat.nuclides}


def _triso_shape(**overrides: Any) -> TrisoChannelShape:
    payload = {
        "kernel_radius_cm": TRISO_KERNEL_RADIUS_CM,
        "buffer_thickness_cm": TRISO_BUFFER_THICKNESS_CM,
        "ipyc_thickness_cm": TRISO_IPYC_THICKNESS_CM,
        "sic_thickness_cm": TRISO_SIC_THICKNESS_CM,
        "opyc_thickness_cm": TRISO_OPYC_THICKNESS_CM,
        "kernel_material_id": "fuel.triso_uco_kernel",
        "buffer_material_id": "fuel.triso_buffer_pyc",
        "ipyc_material_id": "fuel.triso_ipyc",
        "sic_material_id": "fuel.triso_sic",
        "opyc_material_id": "fuel.triso_opyc",
    }
    payload.update(overrides)
    return TrisoChannelShape(**payload)


def _dummy_materials(ids: list[str]) -> dict[str, openmc.Material]:
    mats: dict[str, openmc.Material] = {}
    for mid in ids:
        mat = openmc.Material(name=mid)
        mat.add_element("C", 1.0)
        mat.set_density("g/cm3", 1.0)
        mats[mid] = mat
    return mats


def test_p0_1_axial_layers_reach_exported_geometry_for_feasibility_fixtures(tmp_path: Path) -> None:
    expected = {
        "ap1000_feasibility.json": (
            "ap.lower_reflector",
            "ap.active_fuel",
            "ap.upper_reflector",
        ),
        "bwr4_mk1_feasibility.json": ("bw.active_fuel", "bw.gas_plenum"),
        "rbmk1000_feasibility.json": (
            "rb.lower_reflector",
            "rb.active_core",
            "rb.upper_reflector",
        ),
    }
    for fixture_name, layer_ids in expected.items():
        snapshot = json.loads((FIXTURE_DIR / fixture_name).read_text(encoding="utf-8"))
        result = build_full_core_openmc_model(
            snapshot,
            jobs_root=tmp_path,
            run_id=f"audit_p0_1_{Path(fixture_name).stem}",
            batches=4,
            inactive=1,
            particles=20,
        )
        geom_text = result.geometry_xml.read_text(encoding="utf-8")
        for layer_id in layer_ids:
            assert layer_id in geom_text, f"{fixture_name} missing axial layer {layer_id}"
        stack = parse_axial_stack(snapshot)
        assert stack is not None
        height = resolve_core_height_cm(snapshot["archetype_config"])
        aligned = align_axial_stack_to_active_height(stack, height)
        fuel_layers = [layer for layer in aligned.layers if layer.feature.value == "enrichment_zone"]
        assert fuel_layers
        assert min(layer.z_bottom_cm for layer in fuel_layers) == pytest.approx(-0.5 * height)
        assert max(layer.z_top_cm for layer in fuel_layers) == pytest.approx(0.5 * height)
        openmc.reset_auto_ids()
        mats = openmc.Materials.from_xml(str(result.materials_xml))
        geom = openmc.Geometry.from_xml(str(result.geometry_xml), materials=mats)
        root_names = [str(cell.name or "") for cell in geom.root_universe.cells.values()]
        for layer in aligned.layers:
            assert any(layer.layer_id in name for name in root_names)
        settings = openmc.Settings.from_xml(str(result.settings_xml))
        source_box = settings.source[0].space
        assert source_box.lower_left[2] == pytest.approx(-0.45 * height)
        assert source_box.upper_right[2] == pytest.approx(0.45 * height)


def test_p0_1_multi_zone_enrichment_builds_distinct_fuel_materials(tmp_path: Path) -> None:
    snapshot = {
        "archetype": "square_pin_lattice",
        "sub_parts": [
            {
                "component_id": "fuel_pin",
                "name": "Fuel Pin",
                "kind": "pin",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.4},
                "material_id": "fuel.uo2",
                "enrichment_wt_pct": 3.1,
            }
        ],
        "archetype_config": {
            "pitch_cm": 1.26,
            "height_cm": 20.0,
            "coolant_material_id": "coolant.h2o",
            "map": [["fuel_pin"]],
        },
        "axial_layers": [
            {
                "layer_id": "zone_low",
                "feature": "enrichment_zone",
                "z_bottom_cm": -10.0,
                "z_top_cm": 0.0,
                "material_id": "fuel.uo2",
                "enrichment_wt_pct": 3.1,
            },
            {
                "layer_id": "zone_high",
                "feature": "enrichment_zone",
                "z_bottom_cm": 0.0,
                "z_top_cm": 10.0,
                "material_id": "fuel.uo2",
                "enrichment_wt_pct": 4.5,
            },
        ],
    }
    result = build_full_core_openmc_model(
        snapshot,
        jobs_root=tmp_path,
        run_id="audit_p0_1_multizone",
        batches=4,
        inactive=1,
        particles=20,
    )
    assert "fuel.uo2" in result.material_records
    assert "fuel.uo2__zone_high" in result.material_records
    low = _nuclide_percents(result.material_records["fuel.uo2"].openmc_material)
    high = _nuclide_percents(result.material_records["fuel.uo2__zone_high"].openmc_material)
    assert high["U235"] > low["U235"]


def test_p0_2_mox_requires_cited_pu_vector_and_never_adds_elemental_pu() -> None:
    with pytest.raises(MissingIsotopicVectorError, match="Elemental Pu"):
        _build_catalog_material("fuel.mox")

    built = _build_catalog_material("fuel.mox", pu_preset_id="mox_pu_fuel_grade")
    names = _nuclide_names(built.openmc_material)
    assert "Pu239" in names
    assert "Pu240" in names
    assert built.isotopics_provenance["pu_vector"]["preset_id"] == "mox_pu_fuel_grade"
    assert "Pu" not in names

    power = _build_catalog_material("fuel.mox", pu_preset_id="mox_pu_power_grade")
    assert power.isotopics_provenance["pu_vector"]["preset_id"] == "mox_pu_power_grade"
    fuel_pu = _nuclide_percents(built.openmc_material)
    power_pu = _nuclide_percents(power.openmc_material)
    assert fuel_pu["Pu239"] > power_pu["Pu239"]


def test_p1_5_at_percent_fuels_apply_enrichment() -> None:
    natural_uco = _build_catalog_material("fuel.triso_uco_kernel")
    enriched_uco = _build_catalog_material("fuel.triso_uco_kernel", enrichment_wt_pct=15.5)
    natural = _nuclide_percents(natural_uco.openmc_material)
    enriched = _nuclide_percents(enriched_uco.openmc_material)
    assert enriched["U235"] > natural["U235"]
    assert "uranium_enrichment" in enriched_uco.isotopics_provenance
    assert enriched_uco.isotopics_provenance["uranium_enrichment"]["uranium_vector_basis"] == "at%"

    natural_salt = _build_catalog_material("fuel.flibe_uf4")
    enriched_salt = _build_catalog_material("fuel.flibe_uf4", enrichment_wt_pct=19.75)
    assert _nuclide_percents(enriched_salt.openmc_material)["U235"] > _nuclide_percents(
        natural_salt.openmc_material
    )["U235"]


def test_p1_3_pebble_bed_height_uses_cylinder_height_cm() -> None:
    cfg = {"cylinder_radius_cm": 15.0, "cylinder_height_cm": 30.0}
    assert resolve_core_height_cm(cfg) == pytest.approx(30.0)
    ll, ur, _asm = resolve_core_bounding_box(cfg, archetype_id="pebble_bed")
    assert ll[2] == pytest.approx(-15.0)
    assert ur[2] == pytest.approx(15.0)
    tally_ll, tally_ur, _ = tally_bbox(cfg, archetype_id="pebble_bed")
    assert tally_ll[2] == pytest.approx(-15.0)
    assert tally_ur[2] == pytest.approx(15.0)


def test_p1_3_pebble_bed_neutronics_model_builds(tmp_path: Path) -> None:
    snapshot = {
        "archetype": "pebble_bed",
        "sub_parts": [
            {
                "component_id": "peb_1",
                "name": "Graphite pebble",
                "kind": "fuel_pellet",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 3.0},
                "material_id": "fuel.uo2",
                "enrichment_wt_pct": 8.0,
            }
        ],
        "archetype_config": {
            "cylinder_radius_cm": 12.0,
            "cylinder_height_cm": 24.0,
            "pebble_component_id": "peb_1",
            "target_packing_fraction": 0.20,
            "seed": 7,
            "coolant_material_id": "coolant.helium",
        },
    }
    result = build_full_core_openmc_model(
        snapshot,
        jobs_root=tmp_path,
        run_id="audit_p1_3_pebble",
        batches=4,
        inactive=1,
        particles=20,
    )
    settings = result.settings_xml.read_text(encoding="utf-8")
    assert result.geometry_xml.is_file()
    assert "pebble_bed_core" in result.geometry_xml.read_text(encoding="utf-8")
    assert "<source " in settings or "<space" in settings


def test_p1_2_bounding_boxes_come_from_archetype_geometry_not_50_cm() -> None:
    hex_cfg = {
        "pitch_cm": 1.26,
        "height_cm": 20.0,
        "orientation": "y",
        "rings": [["p"] * 6, ["p"]],
    }
    ll, ur, asm = resolve_core_bounding_box(hex_cfg, archetype_id="hexagonal_pin_lattice")
    flat_to_flat = (2 * 2 - 1) * 1.26
    half_corner = flat_to_flat / math.sqrt(3.0)
    half_ftf = 0.5 * flat_to_flat
    assert ll[0] == pytest.approx(-half_corner)
    assert ur[0] == pytest.approx(half_corner)
    assert ur[1] == pytest.approx(half_ftf)
    assert ur[0] != pytest.approx(50.0)
    assert asm == (3, 3)

    pebble_ll, pebble_ur, _ = resolve_core_bounding_box(
        {"cylinder_radius_cm": 18.5, "cylinder_height_cm": 40.0},
        archetype_id="pebble_bed",
    )
    assert pebble_ur[0] == pytest.approx(18.5)
    assert pebble_ll[0] == pytest.approx(-18.5)

    rings_ll, rings_ur, _ = resolve_core_bounding_box(
        {
            "height_cm": 80.0,
            "rings": [
                {"outer_radius_cm": 5.0},
                {"outer_radius_cm": 15.0},
            ],
        },
        archetype_id="concentric_rings",
    )
    assert rings_ur[0] == pytest.approx(15.0)
    assert rings_ll[0] == pytest.approx(-15.0)

    with pytest.raises(CoreExtentError, match="hardcoded core_radius_cm fallback"):
        resolve_core_bounding_box({"height_cm": 10.0}, archetype_id="unknown")


def test_p1_1_hex_lattice_instance_coordinates_match_openmc_geometry() -> None:
    register_builtin_archetypes()
    fuel = openmc.Material(name="fuel.uo2")
    fuel.add_nuclide("U235", 1.0)
    fuel.set_density("g/cm3", 10.0)
    coolant = openmc.Material(name="coolant.h2o")
    coolant.add_element("O", 1.0)
    coolant.set_density("g/cm3", 1.0)
    pin = SubPart(
        "hex_pin",
        "Hex pin",
        SubPartKind.PIN,
        CircularShape(0.40),
        material_id="fuel.uo2",
    )
    lib = SubPartLibrary([pin])
    pitch = 1.26
    cfg = {
        "pitch_cm": pitch,
        "height_cm": 10.0,
        "orientation": "y",
        "coolant_material_id": "coolant.h2o",
        "rings": [["hex_pin"] * 6, ["hex_pin"]],
    }
    geom = DEFAULT_REGISTRY.get("hexagonal_pin_lattice").build_openmc_geometry(
        cfg, lib, {"fuel.uo2": fuel, "coolant.h2o": coolant}
    )
    geom.determine_paths()
    cells = geom.get_all_cells()
    lattices = geom.get_all_lattices()
    fuel_cells = [
        cell
        for cell in cells.values()
        if isinstance(cell.fill, openmc.Material) and cell.fill.name == "fuel.uo2"
    ]
    assert fuel_cells
    resolved: list[tuple[float, float]] = []
    for cell in fuel_cells:
        for path in cell.paths:
            resolved.append(_resolve_instance_xy_cm(path, cells, lattices))
    assert len(resolved) == 7
    expected_outer = []
    for i0, i1 in ((1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1)):
        expected_outer.append(
            (
                math.sqrt(0.75) * pitch * i0,
                (0.5 * i0 + i1) * pitch,
            )
        )
    rounded = {(round(x, 8), round(y, 8)) for x, y in resolved}
    assert (0.0, 0.0) in rounded
    for xy in expected_outer:
        assert (round(xy[0], 8), round(xy[1], 8)) in rounded


def _hex_radial_design() -> dict[str, Any]:
    return {
        "archetype": "hexagonal_pin_lattice",
        "sub_parts": [
            {
                "component_id": "hex_pin",
                "name": "Hex fuel pin",
                "kind": "pin",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.40},
                "material_id": "fuel.uo2",
                "enrichment_wt_pct": 4.5,
            }
        ],
        "archetype_config": {
            "pitch_cm": 1.26,
            "height_cm": 12.0,
            "orientation": "y",
            "coolant_material_id": "coolant.h2o",
            "rings": [["hex_pin"] * 6, ["hex_pin"]],
        },
        "radial_stack": {
            "core_outer_radius_cm": 2.20,
            "layers": [
                {
                    "layer_id": "hex_reflector",
                    "role": "reflector",
                    "inner_radius_cm": 2.20,
                    "outer_radius_cm": 6.20,
                    "material_id": "reflector.h2o",
                }
            ],
        },
    }


def test_p1_4_radial_layers_attach_on_hex_pebble_and_concentric_cores(tmp_path: Path) -> None:
    hex_result = build_full_core_openmc_model(
        _hex_radial_design(),
        jobs_root=tmp_path,
        run_id="audit_p1_4_hex",
        batches=4,
        inactive=1,
        particles=20,
    )
    hex_cells = inspect_radial_cells(hex_result.geometry_xml, hex_result.materials_xml)
    assert any(cell.layer_id == "hex_reflector" for cell in hex_cells)

    pebble = {
        "archetype": "pebble_bed",
        "sub_parts": [
            {
                "component_id": "peb_1",
                "name": "Pebble",
                "kind": "fuel_pellet",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 3.0},
                "material_id": "fuel.uo2",
                "enrichment_wt_pct": 8.0,
            }
        ],
        "archetype_config": {
            "cylinder_radius_cm": 12.0,
            "cylinder_height_cm": 24.0,
            "pebble_component_id": "peb_1",
            "target_packing_fraction": 0.20,
            "seed": 11,
            "coolant_material_id": "coolant.helium",
        },
        "radial_stack": {
            "core_outer_radius_cm": 12.0,
            "layers": [
                {
                    "layer_id": "peb_reflector",
                    "role": "reflector",
                    "inner_radius_cm": 12.0,
                    "outer_radius_cm": 20.0,
                    "material_id": "reflector.graphite_ig110",
                }
            ],
        },
    }
    pebble_result = build_full_core_openmc_model(
        pebble,
        jobs_root=tmp_path,
        run_id="audit_p1_4_pebble",
        batches=4,
        inactive=1,
        particles=20,
    )
    pebble_cells = inspect_radial_cells(pebble_result.geometry_xml, pebble_result.materials_xml)
    assert any(cell.layer_id == "peb_reflector" for cell in pebble_cells)

    rings = {
        "archetype": "concentric_rings",
        "sub_parts": [
            {
                "component_id": "r_inner",
                "name": "Inner fuel",
                "kind": "fuel_pellet",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 5.0},
                "material_id": "fuel.uo2",
                "enrichment_wt_pct": 4.5,
            }
        ],
        "archetype_config": {
            "height_cm": 20.0,
            "rings": [
                {
                    "ring_id": "ring_0",
                    "inner_radius_cm": 0.0,
                    "outer_radius_cm": 5.0,
                    "component_id": "r_inner",
                }
            ],
        },
        "radial_stack": {
            "core_outer_radius_cm": 5.0,
            "layers": [
                {
                    "layer_id": "ring_reflector",
                    "role": "reflector",
                    "inner_radius_cm": 5.0,
                    "outer_radius_cm": 9.0,
                    "material_id": "reflector.h2o",
                }
            ],
        },
    }
    rings_result = build_full_core_openmc_model(
        rings,
        jobs_root=tmp_path,
        run_id="audit_p1_4_rings",
        batches=4,
        inactive=1,
        particles=20,
    )
    rings_cells = inspect_radial_cells(rings_result.geometry_xml, rings_result.materials_xml)
    assert any(cell.layer_id == "ring_reflector" for cell in rings_cells)


def test_p1_6_li7_enrichment_and_d2o_purity_apply_catalog_ranges() -> None:
    flibe = load_material("coolant.flibe")
    lo, hi = flibe["thermophysical_properties"]["li7_enrichment_range_at_pct"]["value"]
    built = _build_catalog_material("coolant.flibe", li7_enrichment_at_pct=float(hi))
    names = _nuclide_names(built.openmc_material)
    assert "Li6" in names
    assert "Li7" in names
    assert built.isotopics_provenance["li7_enrichment"]["li7_enrichment_at_pct"] == pytest.approx(float(hi))

    with pytest.raises(CatalogRangeError, match="outside the cited catalog range"):
        _build_catalog_material("coolant.flibe", li7_enrichment_at_pct=float(hi) + 0.001)
    with pytest.raises(CatalogRangeError, match="outside the cited catalog range"):
        _build_catalog_material("coolant.flibe", li7_enrichment_at_pct=float(lo) - 0.01)

    salt = _build_catalog_material("fuel.flibe_uf4", li7_enrichment_at_pct=99.95, enrichment_wt_pct=19.75)
    salt_names = _nuclide_names(salt.openmc_material)
    assert "Li7" in salt_names

    d2o = load_material("moderator.d2o")
    dlo, dhi = d2o["thermophysical_properties"]["d2o_purity_range_wt_pct"]["value"]
    purity = 0.5 * (float(dlo) + float(dhi))
    built_d2o = _build_catalog_material("moderator.d2o", d2o_purity_wt_pct=purity)
    d2o_names = _nuclide_names(built_d2o.openmc_material)
    assert "H1" in d2o_names
    assert "H2" in d2o_names
    coolant_d2o = _build_catalog_material("coolant.d2o", d2o_purity_wt_pct=purity)
    assert "H1" in _nuclide_names(coolant_d2o.openmc_material)

    with pytest.raises(CatalogRangeError, match="outside the cited catalog range"):
        _build_catalog_material("moderator.d2o", d2o_purity_wt_pct=float(dlo) - 0.1)


def test_p1_7_triso_coatings_and_dispersion_are_explicit() -> None:
    shape = _triso_shape()
    mats = _dummy_materials(
        [
            "fuel.triso_uco_kernel",
            "fuel.triso_buffer_pyc",
            "fuel.triso_ipyc",
            "fuel.triso_sic",
            "fuel.triso_opyc",
            "moderator.graphite_ig110",
        ]
    )
    univ = build_triso_particle_universe(shape, mats, name="triso_p")
    cell_names = {cell.name for cell in univ.cells.values()}
    for layer in ("kernel", "buffer", "ipyc", "sic", "opyc"):
        assert f"triso_p_{layer}" in cell_names
        cell = next(c for c in univ.cells.values() if c.name == f"triso_p_{layer}")
        assert isinstance(cell.fill, openmc.Material)

    bare = TrisoChannelShape(
        kernel_radius_cm=TRISO_KERNEL_RADIUS_CM,
        buffer_thickness_cm=TRISO_BUFFER_THICKNESS_CM,
        ipyc_thickness_cm=TRISO_IPYC_THICKNESS_CM,
        sic_thickness_cm=TRISO_SIC_THICKNESS_CM,
        opyc_thickness_cm=TRISO_OPYC_THICKNESS_CM,
    )
    with pytest.raises(ValueError, match="missing coating material ids"):
        build_triso_particle_universe(bare, mats, name="bare")

    particle = SubPart(
        "triso_particle",
        "TRISO particle",
        SubPartKind.FUEL_PELLET,
        shape,
        material_id="fuel.triso_uco_kernel",
    )
    pebble = SubPart(
        "pebble",
        "Pebble",
        SubPartKind.FUEL_PELLET,
        CircularShape(3.0),
        material_id="moderator.graphite_ig110",
        children=("triso_particle",),
    )
    lib = SubPartLibrary([particle, pebble])
    with pytest.raises(ValueError, match="packing_fraction and seed"):
        build_subpart_universe(pebble, lib, mats)

    packed_shape = _triso_shape(packing_fraction=0.05, seed=3)
    packed_particle = SubPart(
        "triso_particle",
        "TRISO particle",
        SubPartKind.FUEL_PELLET,
        packed_shape,
        material_id="fuel.triso_uco_kernel",
    )
    packed_lib = SubPartLibrary([packed_particle, pebble])
    pebble_univ = build_subpart_universe(pebble, packed_lib, mats)
    fills = [cell.fill for cell in pebble_univ.cells.values()]
    assert any(isinstance(fill, openmc.Lattice) for fill in fills)

    sphere_pack = pack_triso_in_sphere(
        sphere_radius_cm=3.0,
        particle_radius_cm=shape.particle_outer_radius_cm,
        packing_fraction=0.05,
        seed=3,
    )
    assert sphere_pack.particle_count > 0
    cyl_pack = pack_triso_in_cylinder(
        cylinder_radius_cm=TRISO_COMPACT_RADIUS_CM,
        cylinder_height_cm=1.0,
        particle_radius_cm=shape.particle_outer_radius_cm,
        packing_fraction=0.05,
        seed=3,
    )
    assert cyl_pack.particle_count > 0
