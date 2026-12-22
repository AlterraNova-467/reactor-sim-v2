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


@pytest.mark.parametrize(
    "fixture_name",
    [
        "ap1000_feasibility.json",
        "rbmk1000_feasibility.json",
        "bwr4_mk1_feasibility.json",
    ],
)
def test_production_settings_xml_sets_source_rejection_fraction_0_001(
    fixture_name: str,
    tmp_path: Path,
) -> None:
    from physics.neutronics.model_builder import DEFAULT_SOURCE_REJECTION_FRACTION

    assert DEFAULT_SOURCE_REJECTION_FRACTION == 0.001
    snapshot = json.loads((FIXTURE_DIR / fixture_name).read_text(encoding="utf-8"))
    result = build_full_core_openmc_model(
        snapshot,
        jobs_root=tmp_path,
        run_id=f"m3_t23_srf_{Path(fixture_name).stem}",
        batches=6,
        inactive=2,
        particles=50,
    )
    text = result.settings_xml.read_text(encoding="utf-8")
    assert "<source_rejection_fraction>0.001</source_rejection_fraction>" in text
    prov = json.loads((result.job_folder.root / "provenance.json").read_text(encoding="utf-8"))
    assert prov["source_rejection_fraction"] == 0.001


def test_source_rejection_fraction_override_and_validation(tmp_path: Path) -> None:
    snapshot = json.loads((FIXTURE_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))
    result = build_full_core_openmc_model(
        snapshot,
        jobs_root=tmp_path,
        run_id="m3_t23_srf_override",
        batches=6,
        inactive=2,
        particles=50,
        source_rejection_fraction=0.01,
    )
    assert "<source_rejection_fraction>0.01</source_rejection_fraction>" in result.settings_xml.read_text(
        encoding="utf-8"
    )
    for bad in (0.0, 1.0, -0.1, 1.5):
        with pytest.raises(ValueError):
            build_full_core_openmc_model(
                snapshot,
                jobs_root=tmp_path,
                run_id="m3_t23_srf_bad",
                batches=6,
                inactive=2,
                particles=50,
                source_rejection_fraction=bad,
            )


def test_source_rejection_failure_diagnostic() -> None:
    from physics.neutronics.runner import classify_openmc_failure

    msg = (
        " ERROR: Too few source sites satisfied the constraints (minimum source rejection "
        "fraction = 0.001). Please check your source definition or set a lower value of "
        "Settings.source_rejection_fraction."
    )
    code, reason = classify_openmc_failure(1, msg)
    assert code == "source_rejection"
    assert "fissionable" in reason
    assert "source box" in reason
    assert "source_rejection_fraction = 0.001" in reason


def test_live_openmc_rbmk1000_production_path_records_source_rejection_fraction(tmp_path: Path) -> None:
    import jsonschema

    from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue

    design = json.loads((FIXTURE_DIR / "rbmk1000_feasibility.json").read_text(encoding="utf-8"))
    cfg = EigenvalueRunConfig(batches=4, inactive=1, particles=200, seed=1, threads=4)
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", "m3_t23_rbmk_srf", cfg)
    assert res.status == "completed", res.failure_reason
    settings_text = (res.job_dir / "openmc_xml" / "settings.xml").read_text(encoding="utf-8")
    assert "<source_rejection_fraction>0.001</source_rejection_fraction>" in settings_text
    prov = json.loads((res.job_dir / "provenance.json").read_text(encoding="utf-8"))
    assert prov["source_rejection_fraction"] == 0.001
    schema = json.loads((REPO_ROOT / "docs" / "schemas" / "provenance.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(prov)


def test_live_openmc_standard_style_trigger_extends_past_batches_floor(tmp_path: Path) -> None:
    from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue

    design = json.loads((FIXTURE_DIR / "bwr4_mk1_feasibility.json").read_text(encoding="utf-8"))
    # Unreachable threshold forces the std-dev trigger to extend the run from the floor (6 batches)
    # up to trigger_max_batches (10), exercising the final-statepoint handling (M3-T23).
    cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=100,
        seed=2,
        threads=4,
        keff_trigger_std_dev=1.0e-9,
        trigger_max_batches=10,
        trigger_batch_interval=1,
        timeout_s=None,
    )
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", "m3_t23_trigger_floor", cfg)
    assert res.status == "completed", res.failure_reason
    assert res.statepoint_path is not None
    assert res.completed_batches == 10, (res.completed_batches, res.statepoint_path)
    assert res.statepoint_path.name == "statepoint.10.h5"
