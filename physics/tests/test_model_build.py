"""M3-T04 tests for full-core 3D OpenMC model builder and job-folder XML writer."""

from __future__ import annotations

import json
from pathlib import Path

import openmc
import pytest

from physics.materials.sab import MissingThermalScatteringError
from physics.neutronics import build_full_core_openmc_model

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"


@pytest.mark.parametrize(
    "fixture_name",
    [
        "ap1000_feasibility.json",
        "rbmk1000_feasibility.json",
        "bwr4_mk1_feasibility.json",
    ],
)
def test_feasibility_benchmarks_build_valid_openmc_xml_into_job_folder(
    fixture_name: str,
    tmp_path: Path,
) -> None:
    snapshot = json.loads((FIXTURE_DIR / fixture_name).read_text(encoding="utf-8"))
    run_id = f"m3_t04_{Path(fixture_name).stem}"
    result = build_full_core_openmc_model(
        snapshot,
        jobs_root=tmp_path,
        run_id=run_id,
        batches=15,
        inactive=5,
        particles=50,
    )

    assert result.full_core_enforced is True
    assert result.library.name == "ENDF/B-VIII.0"
    assert result.library.role == "primary"
    assert result.materials_xml.is_file()
    assert result.geometry_xml.is_file()
    assert result.settings_xml.is_file()
    assert result.tallies_xml.is_file()

    # Provenance records primary library, input_design hash, and material densities
    ok, _, _ = result.job_folder.verify_input_design_hash()
    assert ok is True
    prov = json.loads(result.job_folder.provenance_path.read_text(encoding="utf-8"))
    assert prov["nuclear_data_library"]["name"] == "ENDF/B-VIII.0"
    assert prov["full_core_3d"] is True

    # OpenMC 0.16.0 parses every exported XML back cleanly without errors
    openmc.reset_auto_ids()
    reloaded_mats = openmc.Materials.from_xml(str(result.materials_xml))
    reloaded_geom = openmc.Geometry.from_xml(str(result.geometry_xml), materials=reloaded_mats)
    reloaded_settings = openmc.Settings.from_xml(str(result.settings_xml))
    reloaded_tallies = openmc.Tallies.from_xml(str(result.tallies_xml))

    assert len(reloaded_mats) == len(result.material_records)
    assert reloaded_geom.root_universe is not None
    assert reloaded_settings.run_mode == "eigenvalue"
    assert reloaded_settings.batches == 15
    assert isinstance(reloaded_tallies, openmc.Tallies)

    # Verify S(alpha,beta) was attached to H2O / graphite moderators
    mat_by_name = {m.name: m for m in reloaded_mats}
    if "coolant.h2o" in mat_by_name:
        assert any(s[0] == "c_H_in_H2O" for s in mat_by_name["coolant.h2o"]._sab)
    if "moderator.graphite_gr280" in mat_by_name:
        assert any("Graphite" in s[0] for s in mat_by_name["moderator.graphite_gr280"]._sab)


def test_openmc_xml_blocks_when_required_sab_missing_in_selected_library(tmp_path: Path) -> None:
    """YH2 requires c_H_in_YH2 / c_Y_in_YH2, absent in ENDF/B-VII.1 -> must block, never free-gas."""
    snapshot = {
        "archetype": "square_pin_lattice",
        "sub_parts": [
            {
                "component_id": "pin_yh2",
                "name": "YH2 Moderator Pin",
                "kind": "moderator_element",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.4},
                "material_id": "moderator.yttrium_hydride",
            }
        ],
        "archetype_config": {
            "pitch_cm": 1.26,
            "height_cm": 20.0,
            "coolant_material_id": "coolant.h2o",
            "map": [["pin_yh2"]],
        },
    }
    with pytest.raises(MissingThermalScatteringError, match="Free-gas fallback is forbidden"):
        build_full_core_openmc_model(
            snapshot,
            jobs_root=tmp_path,
            run_id="m3_t04_yh2_vii1",
            library_name="ENDF/B-VII.1",
        )
    # Blocked before creating job folder
    assert not (tmp_path / "m3_t04_yh2_vii1").exists()


def test_openmc_xml_rejects_reflective_sector_and_preserves_blank_void_cells(tmp_path: Path) -> None:
    base = {
        "archetype": "square_pin_lattice",
        "sub_parts": [
            {
                "component_id": "fuel_pin",
                "name": "Fuel Pin",
                "kind": "pin",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.4},
                "material_id": "fuel.uo2",
            }
        ],
        "archetype_config": {
            "pitch_cm": 1.26,
            "height_cm": 20.0,
            "coolant_material_id": "coolant.h2o",
            "map": [["fuel_pin", ""], ["fuel_pin", "fuel_pin"]],
        },
    }
    # Reflective sector reduction must be rejected
    refl = json.loads(json.dumps(base))
    refl["archetype_config"]["boundary_type"] = "reflective"
    with pytest.raises(ValueError, match="Reflective-sector boundary reduction is forbidden"):
        build_full_core_openmc_model(refl, jobs_root=tmp_path, run_id="m3_t04_refl")

    # Blank cell stays void (fill=None), never placeholder material
    res = build_full_core_openmc_model(
        base,
        jobs_root=tmp_path,
        run_id="m3_t04_blank",
        temperature_overrides_K={"fuel.uo2": 900.0},
    )
    assert res.material_records["fuel.uo2"].temperature_K == 900.0
    openmc.reset_auto_ids()
    reloaded_mats = openmc.Materials.from_xml(str(res.materials_xml))
    reloaded_geom = openmc.Geometry.from_xml(str(res.geometry_xml), materials=reloaded_mats)
    # Top-right cell (0.63, 0.63, 0.0) is blank -> fill is None (void)
    found = reloaded_geom.find((0.63, 0.63, 0.0))
    assert found and found[-1].fill is None
