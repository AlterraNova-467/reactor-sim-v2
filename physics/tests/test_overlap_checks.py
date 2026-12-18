"""Unit & integration tests for mathematical overlap rules and pre-run checks (M2-T10)."""

from __future__ import annotations

import copy

from physics.geometry import CircularShape, SquareShape, SubPart, SubPartKind, SubPartLibrary
from physics.geometry.checks import (
    check_block_channel_web_clearances,
    check_concentric_pin_rules,
    check_lattice_coolant_clearance,
    run_prerun_geometry_checks,
)
from physics.geometry.radial import RadialLayer, RadialLayerRole, RadialLayerStack


def test_concentric_pin_gap_thermal_and_asme_hoop_rules() -> None:
    assert check_concentric_pin_rules("pin_ok", 0.4096, 0.418, 0.475) == []

    ov = check_concentric_pin_rules("pin_ov", 0.425, 0.418, 0.475)
    assert any(i.code == "OVERLAP_FUEL_CLAD" and i.suggested_fix for i in ov)

    th = check_concentric_pin_rules(
        "pin_th",
        0.410,
        0.411,
        0.475,
        alpha_fuel_per_k=1.1e-5,
        alpha_clad_per_k=6.0e-6,
        delta_t_fuel_k=900.0,
        delta_t_clad_k=300.0,
    )
    assert any(i.code == "OVERLAP_THERMAL_GAP_CLOSURE" for i in th)

    hoop = check_concentric_pin_rules(
        "pin_hoop",
        0.40,
        0.41,
        0.415,
        delta_pressure_mpa=15.5,
        allowable_stress_mpa=120.0,
    )
    assert any(i.code == "OVERLAP_CLAD_MIN_HOOP_THICKNESS" and "ASME" in i.source_basis for i in hoop)


def test_lattice_coolant_clearance_and_block_web_rules() -> None:
    assert check_lattice_coolant_clearance("square", 1.26, 0.475) == []
    assert check_lattice_coolant_clearance("hexagonal", 1.26, 0.475) == []

    bad_lat = check_lattice_coolant_clearance("square", 0.90, 0.475)
    assert any(i.code == "OVERLAP_LATTICE_PIN_CONTACT" and i.suggested_fix for i in bad_lat)

    ch1 = SubPart("ch", "Channel", SubPartKind.CHANNEL, CircularShape(2.0), material_id="m_cool")
    blk = SubPart("blk", "Block", SubPartKind.BLOCK, SquareShape(20.0), material_id="m_mod")
    lib = SubPartLibrary([ch1, blk])

    web_issues = check_block_channel_web_clearances(
        "blk",
        "square",
        20.0,
        [
            {"component_id": "ch", "x_cm": 0.0, "y_cm": 0.0},
            {"component_id": "ch", "x_cm": 3.0, "y_cm": 0.0},
            {"component_id": "ch", "x_cm": 9.0, "y_cm": 0.0},
        ],
        lib,
    )
    assert any(i.code == "OVERLAP_BLOCK_CHANNELS" for i in web_issues)
    assert any(i.code == "OVERLAP_CHANNEL_EXCEEDS_BLOCK" for i in web_issues)


def test_prerun_checks_block_overlaps_undefined_and_missing_materials_without_auto_adjust() -> None:
    pin = SubPart("pin_1", "Fuel Pin", SubPartKind.PIN, CircularShape(0.65), material_id="mat_missing")
    lib = SubPartLibrary([pin])
    cfg = {
        "pitch_cm": 1.20,
        "height_cm": 100.0,
        "map": [["pin_1", ""], ["pin_1", "pin_1"]],
    }
    cfg_before = copy.deepcopy(cfg)

    radial = RadialLayerStack(
        core_outer_radius_cm=50.0,
        layers=(RadialLayer("refl", RadialLayerRole.REFLECTOR, 45.0, 60.0, material_id="mat_refl_missing"),),
    )
    report = run_prerun_geometry_checks(
        "square_pin_lattice",
        cfg,
        lib,
        available_material_ids={"mat_water"},
        radial_stack=radial,
    )
    assert report.run_blocked is True
    assert report.overlap_count >= 1
    assert report.undefined_region_count >= 1
    assert report.missing_material_count >= 2
    assert cfg == cfg_before
