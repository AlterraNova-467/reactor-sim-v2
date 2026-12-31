"""M5-T29: reconcile design.schema.json radial layers with pre-run and the model builder."""

from __future__ import annotations

import copy
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
from data.schema_validator import schema_errors

from physics.geometry.archetypes.clipping import parse_cylindrical_clip
from physics.geometry.radial import RadialLayer, RadialLayerRole, RadialLayerStack
from physics.geometry.radial.resolve import RadialStackResolveError, resolve_radial_stack
from physics.materials.catalog import load_all_materials
from physics.optimizers.criticality_search import _scale_radial, _set_clip_radius
from physics.optimizers.parameters import ParameterRef, reflector_layers, set_reflector_thickness
from physics.optimizers.toggle_manager import _strip
from physics.prerun.registry import run_prerun_gate

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
FIXTURE_FILES = (
    "ap1000_feasibility.json",
    "rbmk1000_feasibility.json",
    "bwr4_mk1_feasibility.json",
)
OFFICIAL_MANIFEST = REPO_ROOT / "data" / "nuclear_data_manifest.json"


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
    """Use the official library when present; otherwise a SAB-only synthetic manifest."""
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


def _schema_valid_hierarchy_design() -> dict[str, Any]:
    """Strictly schema-valid design with radial layers only in hierarchy.radial_layers.

    Numeric values are reused from the existing compact pin-lattice test fixture in
    physics/tests/test_reactivity_coefficients.py. They are not new physics claims.
    """
    return {
        "schema_version": "1.0.0",
        "design_id": "m5-t29-hierarchy-radial",
        "name": "M5-T29 hierarchy radial reconciliation fixture",
        "units": "nuclear-si",
        "archetype": "square_pin_lattice",
        "archetype_config": {
            "pitch_cm": 1.5,
            "height_cm": 40.0,
            "coolant_material_id": "coolant.h2o",
            "map": [
                ["pin.fuel", "pin.fuel"],
                ["pin.fuel", "pin.fuel"],
            ],
            "cylindrical_clip": {
                "radial_layer_id": "water_reflector",
                "radius_cm": 3.0,
                "surrounding_material_id": "coolant.h2o",
            },
        },
        "hierarchy": {
            "sub_parts": [
                {
                    "component_id": "pin.fuel",
                    "name": "UO2 fuel pin",
                    "kind": "fuel_pellet",
                    "shape": "circular",
                    "geometry": {"outer_radius_cm": 0.50},
                    "origin": "user_defined",
                    "material_id": "fuel.uo2",
                    "enrichment_wt_pct": 4.5,
                }
            ],
            "radial_layers": [
                {
                    "layer_id": "water_reflector",
                    "role": "reflector",
                    "inner_radius_cm": 3.0,
                    "outer_radius_cm": 6.0,
                    "material_id": "reflector.h2o",
                }
            ],
        },
        "materials": {
            "references": [
                {
                    "material_id": "fuel.uo2",
                    "provenance": {
                        "source": "M2 catalog record fuel.uo2",
                        "page_or_table_ref": "data/materials/fuels/uo2.json",
                        "date_added": "2026-12-31",
                        "verification_status": "verified",
                    },
                },
                {
                    "material_id": "coolant.h2o",
                    "provenance": {
                        "source": "M2 catalog record coolant.h2o",
                        "page_or_table_ref": "data/materials/coolants/h2o.json",
                        "date_added": "2026-12-31",
                        "verification_status": "verified",
                    },
                },
                {
                    "material_id": "reflector.h2o",
                    "provenance": {
                        "source": "M2 catalog record reflector.h2o",
                        "page_or_table_ref": "data/materials/reflectors/h2o.json",
                        "date_added": "2026-12-31",
                        "verification_status": "verified",
                    },
                },
            ]
        },
        "thermal_hydraulics": {},
        "power_conversion": {},
        "content_hash": "0" * 64,
    }


def _legacy_equivalent(design: dict[str, Any]) -> dict[str, Any]:
    legacy = copy.deepcopy(design)
    layers = legacy["hierarchy"].pop("radial_layers")
    clip_r = float(legacy["archetype_config"]["cylindrical_clip"]["radius_cm"])
    legacy["radial_stack"] = {"core_outer_radius_cm": clip_r, "layers": layers}
    return legacy


def _legacy_parse_fixture_stack(fixture: dict[str, Any]) -> RadialLayerStack:
    """Pre-change parser: read only top-level radial_stack."""
    spec = fixture["radial_stack"]
    layers = tuple(
        RadialLayer(
            layer_id=item["layer_id"],
            role=RadialLayerRole(item["role"]),
            inner_radius_cm=float(item["inner_radius_cm"]),
            outer_radius_cm=float(item["outer_radius_cm"]),
            material_id=item.get("material_id"),
        )
        for item in spec.get("layers", [])
    )
    return RadialLayerStack(
        core_outer_radius_cm=float(spec["core_outer_radius_cm"]),
        layers=layers,
    )


def _radial_cell_signature(geometry_xml: Path) -> list[tuple[str, str]]:
    root = ET.parse(geometry_xml).getroot()
    found: list[tuple[str, str]] = []
    for cell in root.findall("cell"):
        name = cell.attrib.get("name", "")
        if name.startswith("radial_"):
            found.append((name, cell.attrib.get("material", ""), cell.attrib.get("region", "")))
    return found


def test_strict_schema_accepts_reconciled_fields() -> None:
    design = _schema_valid_hierarchy_design()
    assert schema_errors("design.schema.json", design) == []
    legacy = _legacy_equivalent(design)
    assert schema_errors("design.schema.json", legacy) == []


def test_schema_rejects_unknown_archetype_config_key() -> None:
    design = _schema_valid_hierarchy_design()
    design["archetype_config"]["not_a_builder_field"] = 1.0
    errors = schema_errors("design.schema.json", design)
    assert errors


def test_hierarchy_only_design_passes_prerun(tmp_path: Path) -> None:
    design = _schema_valid_hierarchy_design()
    clip = parse_cylindrical_clip(design["archetype_config"])
    assert clip is not None
    assert clip.radius_cm == pytest.approx(3.0)
    report = run_prerun_gate(design, manifest_path=_nuclear_manifest(tmp_path))
    assert report.run_blocked is False
    assert report.error_count == 0


def test_missing_hierarchy_radial_material_blocks_prerun(tmp_path: Path) -> None:
    design = _schema_valid_hierarchy_design()
    del design["hierarchy"]["radial_layers"][0]["material_id"]
    report = run_prerun_gate(design, manifest_path=_nuclear_manifest(tmp_path))
    assert report.run_blocked is True
    assert any(f.code == "UNDEFINED_RADIAL_MATERIAL" for f in report.findings)


def test_missing_hierarchy_radial_radius_blocks_prerun(tmp_path: Path) -> None:
    design = _schema_valid_hierarchy_design()
    del design["hierarchy"]["radial_layers"][0]["outer_radius_cm"]
    report = run_prerun_gate(design, manifest_path=_nuclear_manifest(tmp_path))
    assert report.run_blocked is True
    assert any(f.code == "RADIAL_LAYER_RADIUS_MISSING" for f in report.findings)


def test_conflicting_hierarchy_and_radial_stack_fail_closed() -> None:
    design = _schema_valid_hierarchy_design()
    design["radial_stack"] = {
        "core_outer_radius_cm": 3.0,
        "layers": [
            {
                "layer_id": "water_reflector",
                "role": "reflector",
                "inner_radius_cm": 3.0,
                "outer_radius_cm": 7.0,
                "material_id": "reflector.h2o",
            }
        ],
    }
    with pytest.raises(RadialStackResolveError) as exc:
        resolve_radial_stack(design)
    assert exc.value.code == "radial_layers_conflict"


def test_agreeing_hierarchy_and_radial_stack_are_accepted() -> None:
    design = _schema_valid_hierarchy_design()
    agreeing = _legacy_equivalent(design)
    design["radial_stack"] = agreeing["radial_stack"]
    stack = resolve_radial_stack(design)
    assert stack is not None
    assert stack.layers[0].layer_id == "water_reflector"
    assert stack.core_outer_radius_cm == pytest.approx(3.0)


def test_end_to_end_hierarchy_export_matches_legacy_radial_stack(tmp_path: Path) -> None:
    pytest.importorskip("openmc")
    from physics.neutronics.model_builder import build_full_core_openmc_model
    from physics.neutronics.shielding import inspect_radial_cells

    manifest = _nuclear_manifest(tmp_path)
    hierarchy_design = _schema_valid_hierarchy_design()
    assert schema_errors("design.schema.json", hierarchy_design) == []
    prerun = run_prerun_gate(hierarchy_design, manifest_path=manifest)
    assert prerun.run_blocked is False

    hierarchy_result = build_full_core_openmc_model(
        hierarchy_design,
        jobs_root=tmp_path / "hierarchy",
        run_id="m5_t29_hierarchy",
        manifest_path=manifest,
        batches=4,
        inactive=1,
        particles=10,
    )
    legacy_design = _legacy_equivalent(hierarchy_design)
    legacy_result = build_full_core_openmc_model(
        legacy_design,
        jobs_root=tmp_path / "legacy",
        run_id="m5_t29_legacy",
        manifest_path=manifest,
        batches=4,
        inactive=1,
        particles=10,
    )
    hierarchy_cells = inspect_radial_cells(
        hierarchy_result.geometry_xml, hierarchy_result.materials_xml
    )
    legacy_cells = inspect_radial_cells(legacy_result.geometry_xml, legacy_result.materials_xml)
    assert hierarchy_cells
    assert [c.layer_id for c in hierarchy_cells] == [c.layer_id for c in legacy_cells]
    assert [c.inner_radius_cm for c in hierarchy_cells] == [c.inner_radius_cm for c in legacy_cells]
    assert [c.outer_radius_cm for c in hierarchy_cells] == [c.outer_radius_cm for c in legacy_cells]
    assert _radial_cell_signature(hierarchy_result.geometry_xml)
    assert "radial_reflector_water_reflector" in hierarchy_result.geometry_xml.read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("fixture_name", FIXTURE_FILES)
def test_feasibility_fixtures_resolve_identically_to_pre_change_parser(fixture_name: str) -> None:
    fixture = json.loads((FIXTURE_DIR / fixture_name).read_text(encoding="utf-8"))
    before = _legacy_parse_fixture_stack(fixture)
    after = resolve_radial_stack(fixture)
    assert after is not None
    assert after.core_outer_radius_cm == before.core_outer_radius_cm
    assert len(after.layers) == len(before.layers)
    for got, expected in zip(after.layers, before.layers, strict=True):
        assert got.layer_id == expected.layer_id
        assert got.role == expected.role
        assert got.inner_radius_cm == expected.inner_radius_cm
        assert got.outer_radius_cm == expected.outer_radius_cm
        assert got.material_id == expected.material_id


@pytest.mark.parametrize("fixture_name", FIXTURE_FILES)
def test_feasibility_fixtures_export_same_radial_cells_as_legacy_path(
    fixture_name: str, tmp_path: Path
) -> None:
    pytest.importorskip("openmc")
    from physics.neutronics.model_builder import build_full_core_openmc_model
    from physics.neutronics.shielding import inspect_radial_cells

    fixture = json.loads((FIXTURE_DIR / fixture_name).read_text(encoding="utf-8"))
    manifest = _nuclear_manifest(tmp_path)
    result = build_full_core_openmc_model(
        fixture,
        jobs_root=tmp_path,
        run_id=f"m5_t29_{Path(fixture_name).stem}",
        manifest_path=manifest,
        batches=4,
        inactive=1,
        particles=10,
    )
    cells = inspect_radial_cells(result.geometry_xml, result.materials_xml)
    exported_ids = {cell.layer_id for cell in cells}
    expected_ids = [item["layer_id"] for item in fixture["radial_stack"]["layers"]]
    assert expected_ids
    assert set(expected_ids) <= exported_ids
    xml_text = result.geometry_xml.read_text(encoding="utf-8")
    for layer in fixture["radial_stack"]["layers"]:
        assert f"radial_{layer['role']}_{layer['layer_id']}" in xml_text


def test_shielding_coefficients_coupling_and_optimizers_resolve_hierarchy_layers() -> None:
    design = _schema_valid_hierarchy_design()
    stack = resolve_radial_stack(design)
    assert stack is not None
    assert stack.layers[0].role == RadialLayerRole.REFLECTOR

    from physics.neutronics.coefficients import (
        _detect_material_roles,
        _void_radial_reflector_layers,
    )

    catalog = load_all_materials()
    roles = _detect_material_roles(design, catalog)
    assert "reflector.h2o" in roles["reflector"]

    from physics.coupling.distributed import _structure_material_ids

    structure_ids = _structure_material_ids(design, catalog)
    assert isinstance(structure_ids, list)

    voided, voided_ids = _void_radial_reflector_layers(design)
    assert voided_ids == ["water_reflector"]
    assert voided["hierarchy"]["radial_layers"][0]["material_id"] is None
    assert "radial_stack" not in voided

    layers = reflector_layers(design)
    assert layers[0]["layer_id"] == "water_reflector"
    set_reflector_thickness(design, 4.0)
    assert design["hierarchy"]["radial_layers"][0]["outer_radius_cm"] == pytest.approx(7.0)

    scaled = _schema_valid_hierarchy_design()
    _scale_radial(scaled, 2.0)
    assert scaled["hierarchy"]["radial_layers"][0]["inner_radius_cm"] == pytest.approx(6.0)
    assert scaled["hierarchy"]["radial_layers"][0]["outer_radius_cm"] == pytest.approx(12.0)
    assert scaled["archetype_config"]["cylindrical_clip"]["radius_cm"] == pytest.approx(6.0)

    clipped = _schema_valid_hierarchy_design()
    _set_clip_radius(clipped, 3.5)
    assert clipped["hierarchy"]["radial_layers"][0]["inner_radius_cm"] == pytest.approx(3.5)

    stripped = _strip(design, ParameterRef(shortcut="reflector_thickness_cm"))
    assert stripped["hierarchy"]["radial_layers"][0]["outer_radius_cm"] is None


def test_shielding_reads_hierarchy_radial_layers() -> None:
    from physics.neutronics.shielding import _radial_stack_from_design

    stack = _radial_stack_from_design(_schema_valid_hierarchy_design())
    assert stack.layers[0].layer_id == "water_reflector"
