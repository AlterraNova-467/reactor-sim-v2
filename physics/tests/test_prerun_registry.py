"""M3-T05 tests for the ordered pre-run gate registry (existing M2 checks only, extensible)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from physics.prerun import (
    PreRunBlockedError,
    PreRunCheckContext,
    PreRunFinding,
    build_default_prerun_registry,
    launch_gated_openmc_model_build,
    run_prerun_gate,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"


def test_default_registry_order_and_zero_weapons_limit_content() -> None:
    registry = build_default_prerun_registry()
    assert registry.registered_rule_ids() == (
        "blank_cells",
        "geometry_overlaps_and_regions",
        "missing_materials",
        "thermal_scattering_sab",
    )
    # Confirm zero weapons-limit rules, criteria, messages, or M2-T21 references exist in physics/prerun/
    for path in (REPO_ROOT / "physics/prerun").rglob("*.py"):
        text = path.read_text(encoding="utf-8").lower()
        for forbidden in ("weapon", "m2-t21", "m2_t21", "w1", "w2", "w3", "w4", "w5", "proliferation"):
            assert forbidden not in text, f"Forbidden token {forbidden!r} found in {path}"


def test_custom_rule_registers_through_single_interface_and_runs_in_order() -> None:
    class CustomAuditRule:
        rule_id = "custom_audit"
        order = 25

        def evaluate(self, ctx: PreRunCheckContext) -> list[PreRunFinding]:
            return [
                PreRunFinding(
                    rule_id=self.rule_id,
                    code="CUSTOM_WARNING",
                    severity="warning",
                    message=f"Checked {ctx.archetype_id}",
                    location="core",
                    suggested_fix="No action needed",
                )
            ]

    registry = build_default_prerun_registry()
    registry.register(CustomAuditRule())
    assert registry.registered_rule_ids() == (
        "blank_cells",
        "geometry_overlaps_and_regions",
        "custom_audit",
        "missing_materials",
        "thermal_scattering_sab",
    )
    snapshot = json.loads((FIXTURE_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))
    report = run_prerun_gate(snapshot, registry=registry)
    assert report.run_blocked is False
    assert any(f.code == "CUSTOM_WARNING" and f.rule_id == "custom_audit" for f in report.findings)


@pytest.mark.parametrize(
    ("fixture_name", "expected_warning_codes"),
    [
        ("ap1000_feasibility.json", set()),
        ("bwr4_mk1_feasibility.json", set()),
        ("rbmk1000_feasibility.json", {"RADIAL_LAYER_GAP"}),
    ],
)
def test_feasibility_fixtures_pass_ordered_prerun_gate(
    fixture_name: str,
    expected_warning_codes: set[str],
) -> None:
    snapshot = json.loads((FIXTURE_DIR / fixture_name).read_text(encoding="utf-8"))
    report = run_prerun_gate(snapshot)
    assert report.run_blocked is False
    assert report.error_count == 0
    assert {f.code for f in report.findings} == expected_warning_codes


def test_blocked_design_creates_no_job_folder(tmp_path: Path) -> None:
    # Blank cell + missing material + missing S(alpha,beta) under ENDF/B-VII.1
    blocked_snapshot = {
        "archetype": "square_pin_lattice",
        "sub_parts": [
            {
                "component_id": "pin_yh2",
                "name": "YH2 Pin",
                "kind": "moderator_element",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.4},
                "material_id": "moderator.yttrium_hydride",
            },
            {
                "component_id": "pin_bad",
                "name": "Bad Material Pin",
                "kind": "pin",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.4},
                "material_id": "fuel.does_not_exist",
            },
        ],
        "archetype_config": {
            "pitch_cm": 1.26,
            "height_cm": 20.0,
            "coolant_material_id": "coolant.h2o",
            "map": [["pin_yh2", ""], ["pin_bad", "pin_yh2"]],
        },
    }
    with pytest.raises(PreRunBlockedError) as exc_info:
        launch_gated_openmc_model_build(
            blocked_snapshot,
            jobs_root=tmp_path,
            run_id="blocked_run_001",
            library_name="ENDF/B-VII.1",
        )
    codes = {f.code for f in exc_info.value.report.findings}
    assert "UNDEFINED_BLANK_CELLS" in codes
    assert "MISSING_MATERIAL" in codes
    assert "MISSING_THERMAL_SCATTERING" in codes
    assert all(f.suggested_fix for f in exc_info.value.report.findings if f.severity == "error")
    # Critical: no job folder created when blocked
    assert not (tmp_path / "blocked_run_001").exists()


def test_clean_design_passes_gate_and_creates_job_folder(tmp_path: Path) -> None:
    clean_snapshot = {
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
            "map": [["fuel_pin", "fuel_pin"], ["fuel_pin", "fuel_pin"]],
        },
    }
    report, result = launch_gated_openmc_model_build(
        clean_snapshot,
        jobs_root=tmp_path,
        run_id="clean_run_001",
        batches=10,
        inactive=5,
        particles=20,
    )
    assert report.ok is True
    assert result.job_folder.root.is_dir()
    assert result.materials_xml.is_file()
    assert result.geometry_xml.is_file()
