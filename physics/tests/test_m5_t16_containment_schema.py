"""M5-T16: containment and internals sub-part schema and records.

Every JSON document built in this module is a SCHEMA-TEST STRUCTURAL FIXTURE.
Numeric values exercise schema structure and closed-form geometry only. They
are not plant dimensions, physics results, or design data.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from data.schema_validator import schema_errors

from physics.geometry.plant_subparts import (
    SOURCE_TO_BE_IDENTIFIED,
    MissingPlantDimensionError,
    PlantSubPart,
    PlantSubPartKind,
    PlantSubPartLibrary,
)
from physics.geometry.shapes import (
    BoxShape,
    DomeShape,
    LightbulbShape,
    SphereShape,
    TorusShape,
)
from physics.geometry.subparts import SubPartLibrary
from physics.materials.catalog import load_all_materials

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
FIXTURE_FILES = (
    "ap1000_feasibility.json",
    "rbmk1000_feasibility.json",
    "bwr4_mk1_feasibility.json",
)
OFFICIAL_MANIFEST = REPO_ROOT / "data" / "nuclear_data_manifest.json"

PLANT_KINDS = tuple(kind.value for kind in PlantSubPartKind)
NEW_SHAPES = ("sphere", "dome", "lightbulb", "torus", "box")

KIND_ROLE_SHAPE = {
    "containment_shell": ("drywell", "lightbulb"),
    "suppression_pool": ("mark_i_torus", "torus"),
    "pool": ("irwst", "box"),
    "building": ("reactor_building", "box"),
    "jet_pump": ("bwr_jet_pump", "circular"),
    "steam_separator": ("bwr_steam_separator", "circular"),
    "steam_dryer": ("bwr_steam_dryer", "circular"),
    "circulation_loop": ("bwr_recirculation_loop", "annular"),
    "circulation_pump": ("ap1000_canned_motor_rcp", "circular"),
    "steam_generator_internals": ("ap1000_steam_generator_internals", "circular"),
    "distribution_header": ("rbmk_group_distribution_header", "annular"),
}

SHAPE_GEOMETRY = {
    "sphere": {"radius_cm": 2.0},
    "dome": {"sphere_radius_cm": 3.0, "cap_height_cm": 1.0},
    "lightbulb": {
        "sphere_radius_cm": 4.0,
        "cylinder_radius_cm": 2.0,
        "cylinder_height_cm": 5.0,
    },
    "torus": {"major_radius_cm": 5.0, "minor_radius_cm": 1.0},
    "box": {"length_cm": 2.0, "width_cm": 3.0, "height_cm": 4.0},
    "circular": {"outer_radius_cm": 1.5, "height_cm": 6.0},
    "annular": {"inner_radius_cm": 1.0, "outer_radius_cm": 1.5, "height_cm": 6.0},
}


def _cited_source() -> dict[str, str]:
    return {
        "document": "schema-test structural fixture (no plant claim)",
        "identifier": "schema-test-structural-fixture",
        "table_or_figure": "schema-test structural fixture",
        "page": "schema-test structural fixture",
    }


def _cited(value: float) -> dict[str, Any]:
    return {"value": value, "source": _cited_source()}


def _cited_geometry(shape: str) -> dict[str, Any]:
    raw = SHAPE_GEOMETRY[shape]
    return {key: _cited(float(val)) for key, val in raw.items()}


def _plant_record(
    kind: str,
    plant_role: str,
    shape: str,
    *,
    unidentified: bool = False,
) -> dict[str, Any]:
    if unidentified:
        geometry = {
            key: {"source": SOURCE_TO_BE_IDENTIFIED} for key in SHAPE_GEOMETRY[shape]
        }
    else:
        geometry = _cited_geometry(shape)
    return {
        "component_id": f"user-{kind}",
        "name": f"User {kind}",
        "kind": kind,
        "plant_role": plant_role,
        "shape": shape,
        "geometry": geometry,
        "origin": "user_defined",
    }


def _design_with_plant(records: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "design_id": "schema-test-structural-fixture-plant",
        "name": "Schema-test structural fixture (not a design)",
        "units": "nuclear-si",
        "archetype": "square_pin_lattice",
        "hierarchy": {
            "sub_parts": [
                {
                    "component_id": "fixture-sub-part-a",
                    "name": "Schema-test structural fixture sub-part",
                    "kind": "other_user_defined",
                    "shape": "user_defined",
                    "geometry": {"fixture_dimension_cm": 1},
                }
            ],
            "plant_subparts": records,
        },
        "materials": {"references": []},
        "thermal_hydraulics": {},
        "power_conversion": {},
        "content_hash": "0" * 64,
    }


def _core_build_design() -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "design_id": "m5-t16-core-geometry",
        "name": "M5-T16 core geometry identity fixture",
        "units": "nuclear-si",
        "archetype": "square_pin_lattice",
        "hierarchy": {
            "sub_parts": [
                {
                    "component_id": "fuel_pin",
                    "name": "Fuel Pin",
                    "kind": "pin",
                    "shape": "circular",
                    "geometry": {"outer_radius_cm": 0.4},
                    "material_id": "fuel.uo2",
                    "origin": "user_defined",
                }
            ]
        },
        "archetype_config": {
            "pitch_cm": 1.26,
            "height_cm": 20.0,
            "coolant_material_id": "coolant.h2o",
            "map": [["fuel_pin"]],
        },
        "materials": {"references": []},
        "thermal_hydraulics": {},
        "power_conversion": {},
        "content_hash": "0" * 64,
    }


def _catalog_sab_tables() -> list[str]:
    tables: set[str] = set()
    for record in load_all_materials().values():
        sab = record.get("s_alpha_beta_table", {})
        if isinstance(sab, dict) and sab.get("applies") and sab.get("table"):
            tables.add(str(sab["table"]))
        secondary = (
            record.get("thermophysical_properties", {})
            .get("secondary_sab_table", {})
            .get("value")
        )
        if isinstance(secondary, str) and secondary.strip():
            tables.add(secondary.strip())
    return sorted(tables)


def _official_cross_sections_present() -> bool:
    if not OFFICIAL_MANIFEST.is_file():
        return False
    manifest = json.loads(OFFICIAL_MANIFEST.read_text(encoding="utf-8"))
    for entry in manifest.get("libraries", []):
        if entry.get("role") == "primary":
            return Path(str(entry.get("local_path", ""))).is_file()
    return False


def _nuclear_manifest(tmp_path: Path) -> Path:
    if _official_cross_sections_present():
        return OFFICIAL_MANIFEST
    xml_path = tmp_path / "cross_sections.xml"
    tables = " ".join(_catalog_sab_tables())
    xml_path.write_text(
        '<?xml version="1.0"?>\n'
        "<cross_sections>\n"
        f'  <library materials="{tables}" type="thermal" path="synthetic.h5"/>\n'
        "</cross_sections>\n",
        encoding="utf-8",
    )
    manifest_path = tmp_path / "nuclear_data_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "libraries": [
                    {
                        "name": "ENDF/B-VIII.0",
                        "role": "primary",
                        "local_path": str(xml_path),
                        "sha256": "",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return manifest_path


@pytest.mark.parametrize("kind", PLANT_KINDS)
def test_each_new_kind_validates(kind: str) -> None:
    plant_role, shape = KIND_ROLE_SHAPE[kind]
    design = _design_with_plant([_plant_record(kind, plant_role, shape)])
    assert schema_errors("design.schema.json", design) == []
    loaded = PlantSubPart.from_design_dict(design["hierarchy"]["plant_subparts"][0])
    assert loaded.kind.value == kind
    assert loaded.plant_role == plant_role


@pytest.mark.parametrize("shape", NEW_SHAPES)
def test_each_new_shape_validates(shape: str) -> None:
    design = _design_with_plant([_plant_record("containment_shell", "user_shell", shape)])
    assert schema_errors("design.schema.json", design) == []
    loaded = PlantSubPart.from_design_dict(design["hierarchy"]["plant_subparts"][0])
    built = loaded.resolved_shape()
    assert built.shape_kind == shape


def test_unknown_plant_fields_are_rejected() -> None:
    record = _plant_record("containment_shell", "drywell", "sphere")
    record["template_id"] = "starter"
    design = _design_with_plant([record])
    assert schema_errors("design.schema.json", design)
    with pytest.raises(ValueError, match="Unknown plant sub-part field"):
        PlantSubPart.from_design_dict(record)

    record = _plant_record("containment_shell", "drywell", "sphere")
    record["geometry"]["unknown_radius_cm"] = _cited(1.0)
    design = _design_with_plant([record])
    assert schema_errors("design.schema.json", design)


def test_source_to_be_identified_validates_and_value_stays_absent() -> None:
    record = _plant_record("pool", "irwst", "box", unidentified=True)
    design = _design_with_plant([record])
    assert schema_errors("design.schema.json", design) == []
    loaded = PlantSubPart.from_design_dict(record)
    for key, cited in loaded.geometry.items():
        assert cited["source"] == SOURCE_TO_BE_IDENTIFIED
        assert "value" not in cited
        assert key in record["geometry"]
        assert "value" not in record["geometry"][key]
    with pytest.raises(MissingPlantDimensionError):
        loaded.resolved_shape()


def test_unidentified_source_with_value_is_rejected() -> None:
    record = _plant_record("pool", "irwst", "box", unidentified=True)
    record["geometry"]["length_cm"]["value"] = 2.0
    design = _design_with_plant([record])
    assert schema_errors("design.schema.json", design)
    with pytest.raises(ValueError, match="value must stay absent"):
        PlantSubPart.from_design_dict(record)


def test_dimension_without_source_object_is_rejected() -> None:
    record = _plant_record("containment_shell", "drywell", "sphere")
    record["geometry"]["radius_cm"] = {"value": 2.0}
    design = _design_with_plant([record])
    assert schema_errors("design.schema.json", design)
    with pytest.raises(ValueError, match="missing a source object"):
        PlantSubPart.from_design_dict(record)

    record = _plant_record("containment_shell", "drywell", "sphere")
    record["geometry"]["radius_cm"] = 2.0
    design = _design_with_plant([record])
    assert schema_errors("design.schema.json", design)
    with pytest.raises(TypeError, match="cited object"):
        PlantSubPart.from_design_dict(record)


def test_irwst_is_pool_not_suppression_pool() -> None:
    record = _plant_record("suppression_pool", "irwst", "box")
    with pytest.raises(ValueError, match="IRWST is a pool equivalent"):
        PlantSubPart.from_design_dict(record)
    ok = _plant_record("pool", "irwst", "box")
    assert schema_errors("design.schema.json", _design_with_plant([ok])) == []


def test_sphere_volume_and_area_match_closed_form() -> None:
    radius = 2.0
    shape = SphereShape(radius_cm=radius)
    assert shape.volume_cm3() == pytest.approx((4.0 / 3.0) * math.pi * radius**3)
    assert shape.surface_area_cm2() == pytest.approx(4.0 * math.pi * radius**2)


def test_dome_volume_and_area_match_closed_form() -> None:
    radius = 3.0
    height = 1.0
    shape = DomeShape(sphere_radius_cm=radius, cap_height_cm=height)
    base = math.sqrt(height * (2.0 * radius - height))
    expected_volume = (1.0 / 3.0) * math.pi * height**2 * (3.0 * radius - height)
    assert shape.volume_cm3() == pytest.approx(expected_volume)
    assert shape.surface_area_cm2() == pytest.approx(2.0 * math.pi * radius * height)
    assert shape.closed_surface_area_cm2() == pytest.approx(
        2.0 * math.pi * radius * height + math.pi * base**2
    )


def test_lightbulb_volume_and_area_match_closed_form() -> None:
    sphere_radius = 4.0
    cylinder_radius = 2.0
    cylinder_height = 5.0
    shape = LightbulbShape(
        sphere_radius_cm=sphere_radius,
        cylinder_radius_cm=cylinder_radius,
        cylinder_height_cm=cylinder_height,
    )
    join = math.sqrt(sphere_radius**2 - cylinder_radius**2)
    cap_height = sphere_radius - join
    sphere_volume = (4.0 / 3.0) * math.pi * sphere_radius**3
    cylinder_volume = math.pi * cylinder_radius**2 * cylinder_height
    cap_volume = (1.0 / 3.0) * math.pi * cap_height**2 * (3.0 * sphere_radius - cap_height)
    assert shape.volume_cm3() == pytest.approx(sphere_volume + cylinder_volume - cap_volume)
    expected_area = (
        4.0 * math.pi * sphere_radius**2
        - 2.0 * math.pi * sphere_radius * cap_height
        + 2.0 * math.pi * cylinder_radius * cylinder_height
        + math.pi * cylinder_radius**2
    )
    assert shape.surface_area_cm2() == pytest.approx(expected_area)


def test_torus_volume_and_area_match_closed_form() -> None:
    major = 5.0
    minor = 1.0
    shape = TorusShape(major_radius_cm=major, minor_radius_cm=minor)
    assert shape.volume_cm3() == pytest.approx(2.0 * math.pi**2 * major * minor**2)
    assert shape.surface_area_cm2() == pytest.approx(4.0 * math.pi**2 * major * minor)


def test_box_volume_and_area_match_closed_form() -> None:
    length = 2.0
    width = 3.0
    height = 4.0
    shape = BoxShape(length_cm=length, width_cm=width, height_cm=height)
    assert shape.volume_cm3() == pytest.approx(length * width * height)
    assert shape.surface_area_cm2() == pytest.approx(
        2.0 * (length * width + length * height + width * height)
    )


def test_plant_library_starts_empty_no_templates() -> None:
    lib = PlantSubPartLibrary()
    assert len(lib) == 0
    assert lib.all_parts() == ()


def test_existing_core_subparts_and_fixtures_are_unaffected() -> None:
    design = _core_build_design()
    assert schema_errors("design.schema.json", design) == []
    before_parts = SubPartLibrary.from_design_dict(design)
    before_ids = [part.component_id for part in before_parts.all_parts()]

    with_plant = copy.deepcopy(design)
    with_plant["hierarchy"]["plant_subparts"] = [
        _plant_record("containment_shell", "drywell", "lightbulb")
    ]
    assert schema_errors("design.schema.json", with_plant) == []
    after_parts = SubPartLibrary.from_design_dict(with_plant)
    assert [part.component_id for part in after_parts.all_parts()] == before_ids
    from physics.neutronics.model_builder import _extract_subparts_list

    assert _extract_subparts_list(with_plant) == _extract_subparts_list(design)
    assert with_plant["hierarchy"].get("radial_layers") == design["hierarchy"].get("radial_layers")
    assert "radial_stack" not in with_plant
    plant_lib = PlantSubPartLibrary.from_design_dict(with_plant)
    assert len(plant_lib) == 1

    for fixture_name in FIXTURE_FILES:
        fixture = json.loads((FIXTURE_DIR / fixture_name).read_text(encoding="utf-8"))
        assert "plant_subparts" not in fixture
        hierarchy = fixture.get("hierarchy")
        if isinstance(hierarchy, dict):
            assert "plant_subparts" not in hierarchy
        wrapped = {
            "hierarchy": {
                "sub_parts": list(fixture.get("sub_parts", [])),
            }
        }
        before = SubPartLibrary.from_design_dict(wrapped)
        wrapped_with_plant = copy.deepcopy(wrapped)
        wrapped_with_plant["hierarchy"]["plant_subparts"] = [
            _plant_record("building", "reactor_building", "box")
        ]
        after = SubPartLibrary.from_design_dict(wrapped_with_plant)
        assert [part.component_id for part in after.all_parts()] == [
            part.component_id for part in before.all_parts()
        ]


def test_core_geometry_export_unchanged_when_plant_subparts_are_present(tmp_path: Path) -> None:
    openmc = pytest.importorskip("openmc")
    from physics.neutronics.model_builder import build_full_core_openmc_model

    design = _core_build_design()
    with_plant = copy.deepcopy(design)
    with_plant["hierarchy"]["plant_subparts"] = [
        _plant_record("containment_shell", "steel_containment_vessel", "sphere"),
        _plant_record("pool", "irwst", "box"),
    ]
    assert schema_errors("design.schema.json", with_plant) == []
    manifest = _nuclear_manifest(tmp_path)
    openmc.reset_auto_ids()
    baseline = build_full_core_openmc_model(
        design,
        jobs_root=tmp_path / "baseline",
        run_id="m5_t16_baseline",
        manifest_path=manifest,
        batches=4,
        inactive=1,
        particles=10,
    )
    openmc.reset_auto_ids()
    planted = build_full_core_openmc_model(
        with_plant,
        jobs_root=tmp_path / "planted",
        run_id="m5_t16_planted",
        manifest_path=manifest,
        batches=4,
        inactive=1,
        particles=10,
    )
    assert baseline.geometry_xml.read_text(encoding="utf-8") == planted.geometry_xml.read_text(
        encoding="utf-8"
    )
    xml_text = planted.geometry_xml.read_text(encoding="utf-8")
    assert "user-containment_shell" not in xml_text
    assert "user-pool" not in xml_text
