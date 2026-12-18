"""Tests for M2-T16 automatic S(alpha,beta) attachment and official-library material import."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from data.nuclear_data.verify_manifest import sha256_file, verify_manifest

from physics.materials.catalog import load_material
from physics.materials.importer import MaterialImportError, import_official_material
from physics.materials.sab import (
    MissingThermalScatteringError,
    available_sab_tables_from_cross_sections_xml,
    resolve_sab_tables,
)

ENDF8_SAB_TABLES = {
    "c_H_in_H2O",
    "c_D_in_D2O",
    "c_O_in_D2O",
    "c_Graphite",
    "c_Graphite_10p",
    "c_Graphite_30p",
    "c_Be",
    "c_Be_in_BeO",
    "c_O_in_BeO",
    "c_H_in_ZrH",
    "c_Zr_in_ZrH",
    "c_H_in_YH2",
    "c_Y_in_YH2",
}


def test_sab_attaches_for_all_bound_moderators_and_reflectors() -> None:
    expected = {
        "moderator.h2o": ["c_H_in_H2O"],
        "moderator.d2o": ["c_D_in_D2O"],
        "moderator.graphite_ig110": ["c_Graphite_10p"],
        "moderator.graphite_gr280": ["c_Graphite_30p"],
        "moderator.beryllium": ["c_Be"],
        "moderator.beryllium_oxide": ["c_Be_in_BeO", "c_O_in_BeO"],
        "moderator.zrh_1_6": ["c_H_in_ZrH", "c_Zr_in_ZrH"],
        "moderator.zrh_1_8": ["c_H_in_ZrH", "c_Zr_in_ZrH"],
        "moderator.yttrium_hydride": ["c_H_in_YH2", "c_Y_in_YH2"],
        "reflector.beryllium_oxide": ["c_Be_in_BeO", "c_O_in_BeO"],
    }
    for mid, tables in expected.items():
        rec = load_material(mid)
        assert resolve_sab_tables(rec, ENDF8_SAB_TABLES, library_name="ENDF/B-VIII.0") == tables


def test_sab_blocks_run_with_clear_error_when_table_missing_no_free_gas_fallback() -> None:
    # Simulate JEFF-3.3 missing c_Be_in_BeO, c_O_in_BeO, and c_Zr_in_ZrH
    jeff33_subset = {"c_H_in_H2O", "c_D_in_D2O", "c_Graphite", "c_Be", "c_H_in_ZrH"}
    beo = load_material("moderator.beryllium_oxide")
    with pytest.raises(MissingThermalScatteringError, match="Free-gas fallback is forbidden"):
        resolve_sab_tables(beo, jeff33_subset, library_name="JEFF-3.3")

    zrh = load_material("moderator.zrh_1_6")
    with pytest.raises(MissingThermalScatteringError, match="c_Zr_in_ZrH"):
        resolve_sab_tables(zrh, jeff33_subset, library_name="JEFF-3.3")


def test_sab_cross_sections_xml_parser(tmp_path: Path) -> None:
    xml_file = tmp_path / "cross_sections.xml"
    xml_file.write_text(
        "<cross_sections>"
        "<library materials='H1' path='H1.h5' type='neutron' />"
        "<library materials='c_H_in_H2O' path='c_H_in_H2O.h5' type='thermal' />"
        "<library materials='c_Be_in_BeO' path='c_Be_in_BeO.h5' type='thermal' />"
        "</cross_sections>",
        encoding="utf-8",
    )
    found = available_sab_tables_from_cross_sections_xml(xml_file)
    assert found == {"c_H_in_H2O", "c_Be_in_BeO"}


def test_import_material_validates_schema_provenance_and_blocks_hand_defined(tmp_path: Path) -> None:
    uo2 = load_material("fuel.uo2")
    valid_src = tmp_path / "official_uo2.json"
    valid_src.write_text(json.dumps(uo2, indent=2), encoding="utf-8")
    imported = import_official_material(valid_src, tmp_path / "imported")
    assert imported.is_file()

    # Hand-defined / user-override material must be rejected
    bad = json.loads(json.dumps(uo2))
    bad["nominal_density_g_cm3"]["verification_status"] = "unverified_user_override"
    bad_src = tmp_path / "hand_defined.json"
    bad_src.write_text(json.dumps(bad, indent=2), encoding="utf-8")
    with pytest.raises(MaterialImportError, match="Hand-defined"):
        import_official_material(bad_src, tmp_path / "imported")

    # Missing citation / placeholder must be rejected
    bad2 = json.loads(json.dumps(uo2))
    bad2["source_citation"] = "TBD"
    bad2_src = tmp_path / "placeholder.json"
    bad2_src.write_text(json.dumps(bad2, indent=2), encoding="utf-8")
    with pytest.raises(MaterialImportError, match="schema/provenance validation"):
        import_official_material(bad2_src, tmp_path / "imported")


def test_nuclear_data_manifest_verifier(tmp_path: Path) -> None:
    dummy = tmp_path / "dummy.tar.xz"
    dummy.write_bytes(b"reactor-sim-v2-manifest-test")
    digest = sha256_file(dummy)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "libraries": [
                    {
                        "name": "ENDF/B-VIII.0",
                        "source_url": "https://anl.box.com/shared/static/uhbxlrx7hvxqw27psymfbhi7bx7s6u6a.xz",
                        "release_version": "ENDF/B-VIII.0 (NJOY 2016.68)",
                        "sha256": digest,
                        "license": "US DOE / NNDC public domain",
                        "local_path": str(dummy),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    assert verify_manifest(manifest, check_files=True) == []
