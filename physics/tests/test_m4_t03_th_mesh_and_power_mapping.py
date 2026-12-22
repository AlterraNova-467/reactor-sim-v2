"""M4-T03 tests: full-core 3D TH mesh, channel map, power mapping and explicit TH inputs."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest

from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.neutronics.tallies import TallyConfig
from physics.thermal_hydraulics import (
    MissingTHInputError,
    PowerConservationError,
    PowerMappingError,
    THMeshError,
    build_th_mesh,
    map_power,
    require_emissivity,
    require_form_loss_coefficients,
    require_gap_fill_gas,
    require_natural_circulation_loop,
    require_surface_roughness_m,
    require_th_inputs,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
SCHEMA_PATH = REPO_ROOT / "docs" / "schemas" / "design.schema.json"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _pin_parts(prefix: str, r_fuel: float, r_gap: float, r_clad: float) -> list[dict[str, Any]]:
    return [
        {
            "component_id": f"{prefix}.pellet",
            "name": "pellet",
            "kind": "fuel_pellet",
            "shape": "circular",
            "geometry": {"outer_radius_cm": r_fuel},
            "material_id": "fuel.uo2",
        },
        {
            "component_id": f"{prefix}.gap",
            "name": "gap",
            "kind": "other_user_defined",
            "shape": "annular",
            "geometry": {"inner_radius_cm": r_fuel, "outer_radius_cm": r_gap},
            "material_id": "coolant.helium",
        },
        {
            "component_id": f"{prefix}.clad",
            "name": "clad",
            "kind": "pin",
            "shape": "annular",
            "geometry": {"inner_radius_cm": r_gap, "outer_radius_cm": r_clad},
            "material_id": "clad.zircaloy_4",
        },
        {
            "component_id": f"{prefix}.rod",
            "name": "rod",
            "kind": "pin",
            "shape": "circular",
            "geometry": {"outer_radius_cm": r_clad},
            "material_id": "coolant.h2o",
            "children": [f"{prefix}.pellet", f"{prefix}.gap", f"{prefix}.clad"],
        },
    ]


def _square_pin_design() -> dict[str, Any]:
    ap = _load("ap1000_feasibility.json")
    parts = {p["component_id"]: p for p in ap["sub_parts"]}
    r_fuel = parts["ap.pellet"]["geometry"]["outer_radius_cm"]
    r_gap = parts["ap.gap"]["geometry"]["outer_radius_cm"]
    r_clad = parts["ap.clad"]["geometry"]["outer_radius_cm"]
    pitch = ap["cited_dimensions"]["rod_pitch_cm"]
    height = ap["cited_dimensions"]["active_fuel_height_cm"]
    return {
        "archetype": "square_pin_lattice",
        "sub_parts": _pin_parts("sq", r_fuel, r_gap, r_clad),
        "archetype_config": {
            "pitch_cm": pitch,
            "height_cm": height,
            "map": [["sq.rod", "sq.rod", "sq.rod"], ["sq.rod", "sq.rod", "sq.rod"]],
            "coolant_material_id": "coolant.h2o",
        },
    }


def _hex_pin_design(orientation: str = "y") -> dict[str, Any]:
    d = _square_pin_design()
    d["archetype"] = "hexagonal_pin_lattice"
    cfg = d["archetype_config"]
    d["archetype_config"] = {
        "pitch_cm": cfg["pitch_cm"],
        "height_cm": cfg["height_cm"],
        "rings": [["sq.rod"] * 6, ["sq.rod"]],
        "orientation": orientation,
        "coolant_material_id": "coolant.h2o",
    }
    return d


def _pebble_design() -> dict[str, Any]:
    return {
        "archetype": "pebble_bed",
        "sub_parts": [
            {
                "component_id": "peb",
                "name": "pebble",
                "kind": "fuel_pellet",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 3.0},
                "material_id": "fuel.triso",
            }
        ],
        "archetype_config": {
            "cylinder_radius_cm": 15.0,
            "cylinder_height_cm": 30.0,
            "pebble_component_id": "peb",
            "target_packing_fraction": 0.20,
            "seed": 1234,
            "coolant_material_id": "coolant.helium",
        },
    }


def _rings_design() -> dict[str, Any]:
    return {
        "archetype": "concentric_rings",
        "thermal_hydraulics": {"regimes": ["molten_salt"]},
        "sub_parts": [
            {
                "component_id": "salt_inner",
                "name": "inner salt channel",
                "kind": "channel",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 5.0},
                "material_id": "fuel.flibe_uf4",
            },
            {
                "component_id": "salt_outer",
                "name": "outer salt channel",
                "kind": "channel",
                "shape": "annular",
                "geometry": {"inner_radius_cm": 10.0, "outer_radius_cm": 15.0},
                "material_id": "fuel.flibe_uf4",
            },
        ],
        "archetype_config": {
            "height_cm": 80.0,
            "rings": [
                {"ring_id": "r0", "inner_radius_cm": 0.0, "outer_radius_cm": 5.0, "component_id": "salt_inner"},
                {"ring_id": "r1", "inner_radius_cm": 5.0, "outer_radius_cm": 10.0, "component_id": ""},
                {"ring_id": "r2", "inner_radius_cm": 10.0, "outer_radius_cm": 15.0, "component_id": "salt_outer"},
            ],
        },
    }


def _hex_block_channel_design() -> dict[str, Any]:
    """Hexagonal block core with separate fuel channels and coolant channels in each block."""
    return {
        "archetype": "hexagonal_prismatic_block_core",
        "sub_parts": [
            {
                "component_id": "blk",
                "name": "block",
                "kind": "block",
                "shape": "hexagonal",
                "geometry": {"flat_to_flat_cm": 36.0},
                "material_id": "moderator.graphite_ig110",
            },
            {
                "component_id": "fuel_compact",
                "name": "fuel compact",
                "kind": "channel",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 1.3},
                "material_id": "fuel.triso",
            },
            {
                "component_id": "cool_hole",
                "name": "coolant hole",
                "kind": "channel",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.8},
                "material_id": "coolant.helium",
            },
        ],
        "archetype_config": {
            "block_pitch_cm": 36.0,
            "height_cm": 80.0,
            "rings": [["blk"]],
            "block_channels": {
                "blk": [
                    {"component_id": "cool_hole", "x_cm": 0.0, "y_cm": 0.0},
                    {"component_id": "fuel_compact", "x_cm": 3.0, "y_cm": 0.0},
                    {"component_id": "fuel_compact", "x_cm": -3.0, "y_cm": 0.0},
                ]
            },
            "gap_material_id": "coolant.helium",
        },
    }


# --------------------------------------------------------------------------------------
# Mesh: all four geometry types
# --------------------------------------------------------------------------------------


def test_th_mesh_square_pin_lattice_subchannel_and_axial_zones() -> None:
    d = _square_pin_design()
    mesh = build_th_mesh(d, axial_zones=10)
    assert mesh.geometry_type == "pin_lattice_square"
    assert len(mesh.columns) == 6
    assert len(mesh.cells) == 60
    pitch = d["archetype_config"]["pitch_cm"]
    r_o = 0.47498
    a_flow = (pitch**2 - math.pi * r_o**2) * 1e-4
    perim = 2 * math.pi * r_o * 1e-2
    for col in mesh.columns:
        assert col.flow_area_m2 == pytest.approx(a_flow, rel=1e-12)
        assert col.wetted_perimeter_m == pytest.approx(perim, rel=1e-12)
        assert col.heated_perimeter_m == pytest.approx(perim, rel=1e-12)
        assert col.hydraulic_diameter_m == pytest.approx(4 * a_flow / perim, rel=1e-12)
        assert col.fuel_cross_section_m2 == pytest.approx(math.pi * 0.409575**2 * 1e-4, rel=1e-12)
    h = d["archetype_config"]["height_cm"]
    assert mesh.axial_zone_edges_cm[0] == pytest.approx(-h / 2)
    assert mesh.axial_zone_edges_cm[-1] == pytest.approx(h / 2)
    assert mesh.axial_zone_count == 10
    zones = sorted({c.axial_zone for c in mesh.cells})
    assert zones == list(range(10))
    ids = {c.channel_id for c in mesh.cells}
    assert len(ids) == 6
    for c in mesh.cells:
        assert c.dz_m == pytest.approx(h / 10 / 100)
        assert set(c.radial_position) == {"row", "column"}
    centres = sorted((round(c.x_cm, 9), round(c.y_cm, 9)) for c in mesh.columns)
    assert len(set(centres)) == 6


def test_th_mesh_hexagonal_pin_lattice_subchannel() -> None:
    for orient in ("y", "x"):
        d = _hex_pin_design(orient)
        mesh = build_th_mesh(d, axial_zones=12)
        assert mesh.geometry_type == "pin_lattice_hexagonal"
        assert len(mesh.columns) == 7
        pitch = d["archetype_config"]["pitch_cm"]
        r_o = 0.47498
        a_flow = (math.sqrt(3) / 2 * pitch**2 - math.pi * r_o**2) * 1e-4
        perim = 2 * math.pi * r_o * 1e-2
        for col in mesh.columns:
            assert col.flow_area_m2 == pytest.approx(a_flow, rel=1e-12)
            assert col.hydraulic_diameter_m == pytest.approx(4 * a_flow / perim, rel=1e-12)
        radii = sorted(round(math.hypot(c.x_cm, c.y_cm), 9) for c in mesh.columns)
        assert radii[0] == 0.0
        assert all(r == pytest.approx(pitch, rel=1e-12) for r in radii[1:])


def test_th_mesh_block_cores_hidden_fixtures_pins_and_tubes() -> None:
    ap = build_th_mesh(_load("ap1000_feasibility.json"), axial_zones=12)
    assert ap.geometry_type == "block_core"
    assert len(ap.columns) == 41448
    assert len(ap.cells) == 41448 * 12
    c0 = ap.columns[0]
    p = c0.extra["pin_pitch_cm"]
    assert p == pytest.approx(1.25984, rel=1e-9)
    assert c0.extra["pin_arrangement"] == "square"
    assert c0.flow_area_m2 == pytest.approx((p**2 - math.pi * 0.47498**2) * 1e-4, rel=1e-12)

    bw = build_th_mesh(_load("bwr4_mk1_feasibility.json"), axial_zones=10)
    assert len(bw.columns) == 37436
    assert bw.columns[0].extra["block_coolant_region"] == "channel_box_interior"

    rb = build_th_mesh(_load("rbmk1000_feasibility.json"), axial_zones=16)
    assert len(rb.columns) == 28098
    r0 = rb.columns[0]
    assert r0.coolant_region == "coolant_tube_shared"
    assert r0.extra["fuel_pins_in_tube"] == 18
    a_tube = math.pi * 4.0**2 - 18 * math.pi * 0.68**2 - math.pi * (0.75**2 - 0.625**2)
    p_tube = 2 * math.pi * 4.0 + 18 * 2 * math.pi * 0.68 + 2 * math.pi * 0.75
    assert r0.extra["tube_flow_area_m2"] == pytest.approx(a_tube * 1e-4, rel=1e-12)
    assert r0.hydraulic_diameter_m == pytest.approx(4 * a_tube / p_tube * 1e-2, rel=1e-12)
    assert r0.flow_area_m2 == pytest.approx(a_tube / 18 * 1e-4, rel=1e-12)


def test_th_mesh_hex_block_core_fuel_and_coolant_channels() -> None:
    mesh = build_th_mesh(_hex_block_channel_design(), axial_zones=10)
    assert mesh.geometry_type == "block_core"
    assert len(mesh.columns) == 2
    for col in mesh.columns:
        assert col.coolant_region == "associated_coolant_channel"
        assert col.extra["fuel_channels_per_coolant_channel"] == 2
        a = math.pi * 0.8**2 * 1e-4
        per = 2 * math.pi * 0.8 * 1e-2
        assert col.hydraulic_diameter_m == pytest.approx(4 * a / per, rel=1e-12)
        assert col.flow_area_m2 == pytest.approx(a / 2, rel=1e-12)


def test_th_mesh_pebble_bed_zones_packing_and_superficial_area() -> None:
    d = _pebble_design()
    mesh = build_th_mesh(d, axial_zones=10, radial_zone_edges_cm=[0.0, 7.5, 15.0])
    assert mesh.geometry_type == "pebble_bed"
    assert len(mesh.columns) == 2
    assert len(mesh.cells) == 20
    for col in mesh.columns:
        assert col.extra["void_fraction_eps"] == pytest.approx(0.8)
        assert col.extra["pebble_diameter_cm"] == pytest.approx(6.0)
        assert col.extra["bed_superficial_area_m2"] == pytest.approx(math.pi * 15.0**2 * 1e-4)
        assert col.hydraulic_diameter_m == pytest.approx(0.06)
    inner = mesh.columns[0]
    assert inner.extra["zone_superficial_area_m2"] == pytest.approx(math.pi * 7.5**2 * 1e-4)
    assert inner.flow_area_m2 == pytest.approx(math.pi * 7.5**2 * 0.8 * 1e-4)
    assert mesh.axial_zone_edges_cm[0] == pytest.approx(-15.0)
    full = build_th_mesh(d, axial_zones=10)
    assert len(full.columns) == 1


def test_th_mesh_molten_salt_concentric_channels() -> None:
    mesh = build_th_mesh(_rings_design(), axial_zones=10)
    assert mesh.geometry_type == "molten_salt_channel"
    assert [c.channel_id for c in mesh.columns] == ["ring_r0", "ring_r2"]
    inner, outer = mesh.columns
    assert inner.hydraulic_diameter_m == pytest.approx(0.10)
    assert inner.flow_area_m2 == pytest.approx(math.pi * 5.0**2 * 1e-4)
    assert outer.hydraulic_diameter_m == pytest.approx(2 * (15.0 - 10.0) * 1e-2)
    assert outer.flow_area_m2 == pytest.approx(math.pi * (15.0**2 - 10.0**2) * 1e-4)
    assert outer.wetted_perimeter_m == pytest.approx(2 * math.pi * 25.0 * 1e-2)
    assert all(c.extra["fuel_bearing"] for c in mesh.columns)


def test_th_mesh_axial_zones_never_defaulted_and_match_tally_edges() -> None:
    d = _square_pin_design()
    with pytest.raises(THMeshError, match="Axial zones are not defined"):
        build_th_mesh(d)
    edges = list(np.linspace(-d["archetype_config"]["height_cm"] / 2, d["archetype_config"]["height_cm"] / 2, 15))
    mesh = build_th_mesh(d, axial_zone_edges_cm=edges)
    assert mesh.axial_zone_count == 14
    bare = copy.deepcopy(d)
    assert "axial_layers" not in bare


def test_th_mesh_marks_non_fuel_axial_layers() -> None:
    d = _load("ap1000_feasibility.json")
    mesh = build_th_mesh(d, axial_zones=12)
    assert all(mesh.axial_zone_is_fuel)


# --------------------------------------------------------------------------------------
# Power mapping from live M3 runs
# --------------------------------------------------------------------------------------


def _run(design: dict[str, Any], tmp_path: Path, run_id: str, power_w: float, zones: int) -> Path:
    tcfg = TallyConfig(
        enable_tallies=True,
        axial_zones=zones,
        mesh_xy_dimension=(4, 4),
        radial_rings=4,
        thermal_power_W=power_w,
        enable_spectrum=False,
        preset="quick",
    )
    cfg = EigenvalueRunConfig(
        batches=4,
        inactive=1,
        particles=40,
        seed=7,
        accuracy_tier="screening",
        threads=2,
        tally_config=tcfg,
        thermal_power_W=power_w,
    )
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", run_id, cfg)
    assert res.status == "completed"
    return Path(res.job_dir)


@pytest.fixture(scope="module")
def bwr_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _run(_load("bwr4_mk1_feasibility.json"), tmp_path_factory.mktemp("bwr"), "m4t03_bwr", 3.0e9, 10)


@pytest.fixture(scope="module")
def rbmk_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _run(_load("rbmk1000_feasibility.json"), tmp_path_factory.mktemp("rbmk"), "m4t03_rbmk", 3.2e9, 12)


def _mapped(job: Path, design: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    ts = json.loads((job / "tally_summary.json").read_text(encoding="utf-8"))
    edges = ts["pin_cell_fission_power"]["hot_pin_axial_power"]["z_edges_cm"]
    mesh = build_th_mesh(design, axial_zone_edges_cm=edges)
    field = map_power(mesh, ts, statepoint_path=job / "openmc_xml" / "statepoint.4.h5")
    return field, ts


@pytest.mark.parametrize("which", ["bwr", "rbmk"])
def test_power_mapping_conservation_and_hot_pin_lhgr(
    which: str, bwr_run: Path, rbmk_run: Path
) -> None:
    job, design, n_pins = (
        (bwr_run, _load("bwr4_mk1_feasibility.json"), 37436)
        if which == "bwr"
        else (rbmk_run, _load("rbmk1000_feasibility.json"), 28098)
    )
    field, ts = _mapped(job, design)
    p_core = ts["normalization"]["thermal_power_W"]
    assert field.core_thermal_power_W == p_core
    assert field.mapped_power_sum_W == pytest.approx(p_core, rel=1e-6)
    assert field.conservation_relative_residual <= 1e-6
    assert len({c.channel_id for c in field.cells}) == n_pins
    ref = ts["peaking_and_hot_pin"]["hot_pin_axial_lhgr"]
    assert ref["unit"] == "kW/m"
    assert field.hot_pin_reference_match is not None
    assert field.hot_pin_reference_match["exact_match"] is True
    assert list(field.hot_pin_q_prime_kW_m or ()) == list(ref["q_prime"])
    assert list(field.hot_pin_q_prime_std_kW_m or ()) == list(ref["q_prime_std_dev"])
    lookup = field.cell_lookup()
    hot = [lookup[(field.hot_channel_id, iz)] for iz in range(len(ref["q_prime"]))]
    for iz, cell in enumerate(hot):
        assert cell.Q_W == pytest.approx(ref["zone_power"][iz], rel=1e-12, abs=0.0)
        if cell.Q_W > 0:
            assert cell.q_triple_prime_W_m3 is not None and cell.q_triple_prime_W_m3 > 0
            assert cell.q_double_prime_W_m2 is not None and cell.q_double_prime_W_m2 > 0


def test_power_mapping_q_definitions_consistent(bwr_run: Path) -> None:
    design = _load("bwr4_mk1_feasibility.json")
    ts = json.loads((bwr_run / "tally_summary.json").read_text(encoding="utf-8"))
    edges = ts["pin_cell_fission_power"]["hot_pin_axial_power"]["z_edges_cm"]
    mesh = build_th_mesh(design, axial_zone_edges_cm=edges)
    field = map_power(mesh, ts, statepoint_path=bwr_run / "openmc_xml" / "statepoint.4.h5")
    cells = {(c.channel_id, c.axial_zone): c for c in mesh.cells}
    checked = 0
    for mc in field.cells:
        if mc.Q_W <= 0:
            continue
        gc = cells[(mc.channel_id, mc.axial_zone)]
        assert mc.q_triple_prime_W_m3 == pytest.approx(mc.Q_W / gc.fuel_volume_m3, rel=1e-12)
        assert mc.q_double_prime_W_m2 == pytest.approx(mc.Q_W / gc.heated_area_m2, rel=1e-12)
        checked += 1
    assert checked > 0


def test_power_mapping_propagates_not_usable_for_final_margins(bwr_run: Path) -> None:
    field, ts = _mapped(bwr_run, _load("bwr4_mk1_feasibility.json"))
    assert ts["peaking_and_hot_pin"]["usable_for_final_margins"] is False
    assert field.usable_for_final_margins is False
    assert "NOT USABLE" in field.margin_usability_reason
    assert field.verified is False

    # Even if a peaking payload claimed usability, an Unverified run stays unusable.
    ts2 = copy.deepcopy(ts)
    ts2["peaking_and_hot_pin"]["usable_for_final_margins"] = True
    ts2["verified"] = False
    edges = ts["pin_cell_fission_power"]["hot_pin_axial_power"]["z_edges_cm"]
    mesh = build_th_mesh(_load("bwr4_mk1_feasibility.json"), axial_zone_edges_cm=edges)
    f2 = map_power(mesh, ts2, statepoint_path=bwr_run / "openmc_xml" / "statepoint.4.h5")
    assert f2.usable_for_final_margins is False

    # Missing M3 usability status is treated as not usable.
    ts3 = copy.deepcopy(ts)
    ts3.pop("peaking_and_hot_pin")
    ts3.pop("verified")
    f3 = map_power(mesh, ts3, statepoint_path=bwr_run / "openmc_xml" / "statepoint.4.h5")
    assert f3.usable_for_final_margins is False


def test_power_mapping_conservation_violation_raises(bwr_run: Path) -> None:
    design = _load("bwr4_mk1_feasibility.json")
    ts = json.loads((bwr_run / "tally_summary.json").read_text(encoding="utf-8"))
    edges = ts["pin_cell_fission_power"]["hot_pin_axial_power"]["z_edges_cm"]
    mesh = build_th_mesh(design, axial_zone_edges_cm=edges)
    bad = copy.deepcopy(ts)
    bad["normalization"]["thermal_power_W"] = ts["normalization"]["thermal_power_W"] * 1.01
    with pytest.raises(PowerConservationError):
        map_power(mesh, bad, statepoint_path=bwr_run / "openmc_xml" / "statepoint.4.h5")


def test_power_mapping_requires_statepoint_or_pin_axial_field(bwr_run: Path) -> None:
    design = _load("bwr4_mk1_feasibility.json")
    ts = json.loads((bwr_run / "tally_summary.json").read_text(encoding="utf-8"))
    edges = ts["pin_cell_fission_power"]["hot_pin_axial_power"]["z_edges_cm"]
    mesh = build_th_mesh(design, axial_zone_edges_cm=edges)
    with pytest.raises(PowerMappingError, match="statepoint"):
        map_power(mesh, ts)


def test_power_mapping_rejects_mismatched_axial_edges(bwr_run: Path) -> None:
    design = _load("bwr4_mk1_feasibility.json")
    ts = json.loads((bwr_run / "tally_summary.json").read_text(encoding="utf-8"))
    mesh = build_th_mesh(design, axial_zones=12)
    with pytest.raises(PowerMappingError, match="axial zone edges"):
        map_power(mesh, ts, statepoint_path=bwr_run / "openmc_xml" / "statepoint.4.h5")


def _mesh_summary(power_w: float, radius: float, nz: int, half_height: float, usable: bool) -> dict[str, Any]:
    n = 30
    edges = np.linspace(-radius, radius, n + 1)
    p = np.zeros((nz, n, n))
    c = 0.5 * (edges[:-1] + edges[1:])
    xx, yy = np.meshgrid(c, c)
    inside = np.hypot(xx, yy) <= radius
    per_zone = power_w / nz
    p[:] = np.where(inside, per_zone / inside.sum(), 0.0)
    z = np.linspace(-half_height, half_height, nz + 1)
    return {
        "verified": usable,
        "accuracy_tier": "verification" if usable else "screening",
        "normalization": {"basis": "thermal_power_W", "thermal_power_W": power_w},
        "peaking_and_hot_pin": {
            "usable_for_final_margins": usable,
            "margin_usability_reason": "test status",
        },
        "mesh_3d_flux_heating": {
            "mesh": {
                "dimension_xyz": [n, n, nz],
                "x_edges_cm": edges.tolist(),
                "y_edges_cm": edges.tolist(),
                "z_edges_cm": z.tolist(),
            },
            "fission_power": {"unit": "W", "mean": p.ravel().tolist(), "std_dev": (p * 0).ravel().tolist()},
        },
    }


def test_power_mapping_pebble_bed_from_mesh_tally() -> None:
    d = _pebble_design()
    ts = _mesh_summary(2.0e8, 15.0, 10, 15.0, usable=False)
    mesh = build_th_mesh(
        d, axial_zone_edges_cm=ts["mesh_3d_flux_heating"]["mesh"]["z_edges_cm"], radial_zone_edges_cm=[0.0, 7.5, 15.0]
    )
    field = map_power(mesh, ts)
    assert field.mapped_power_sum_W == pytest.approx(2.0e8, rel=1e-12)
    assert field.conservation_relative_residual <= 1e-12
    assert field.usable_for_final_margins is False
    inner = sum(c.Q_W for c in field.cells if c.channel_id == "bed_radial_0")
    outer = sum(c.Q_W for c in field.cells if c.channel_id == "bed_radial_1")
    assert inner + outer == pytest.approx(2.0e8, rel=1e-12)
    assert inner < outer


def test_power_mapping_molten_salt_rings_from_mesh_tally() -> None:
    d = _rings_design()
    ts = _mesh_summary(1.0e7, 15.0, 10, 40.0, usable=False)
    mesh = build_th_mesh(d, axial_zone_edges_cm=ts["mesh_3d_flux_heating"]["mesh"]["z_edges_cm"])
    # The blank ring r1 (5-10 cm) carries mesh power that belongs to no declared channel.
    with pytest.raises(PowerMappingError, match="outside the TH channels"):
        map_power(mesh, ts)
    d2 = copy.deepcopy(d)
    d2["sub_parts"].append(
        {
            "component_id": "salt_mid",
            "name": "middle salt channel",
            "kind": "channel",
            "shape": "annular",
            "geometry": {"inner_radius_cm": 5.0, "outer_radius_cm": 10.0},
            "material_id": "fuel.flibe_uf4",
        }
    )
    d2["archetype_config"]["rings"][1]["component_id"] = "salt_mid"
    mesh2 = build_th_mesh(d2, axial_zone_edges_cm=ts["mesh_3d_flux_heating"]["mesh"]["z_edges_cm"])
    f2 = map_power(mesh2, ts)
    assert len(mesh2.columns) == 3
    assert f2.mapped_power_sum_W == pytest.approx(1.0e7, rel=1e-12)
    assert f2.usable_for_final_margins is False


# --------------------------------------------------------------------------------------
# Schema and explicit TH inputs
# --------------------------------------------------------------------------------------


def _design_doc(th: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "design_id": "m4-t03-schema-test",
        "name": "M4-T03 schema test design",
        "units": "nuclear-si",
        "archetype": "square_pin_lattice",
        "hierarchy": {"sub_parts": []},
        "materials": {"references": []},
        "thermal_hydraulics": th,
        "power_conversion": {},
        "content_hash": "0" * 64,
    }


def _validator() -> jsonschema.Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


# Structural schema-test values only; they make no plant or physics claim.
_EXPLICIT_TH = {
    "natural_circulation_loop": {
        "delta_z_m": 3.0,
        "segments": [
            {
                "segment_id": "seg_core",
                "role": "core",
                "length_m": 4.0,
                "hydraulic_diameter_m": 0.01,
                "flow_area_m2": 2.0,
                "elevation_change_m": 4.0,
            }
        ],
    },
    "form_loss_coefficients": [
        {"location": "inlet", "K": 0.5, "citation": "schema-test structural fixture (no physics claim)"},
        {"loss_id": "grid_1", "location": "spacer_grid", "K": 1.0, "label": "schema-test label"},
    ],
    "gap_fill_gas": {
        "gas_species": "helium",
        "cold_fill_pressure_MPa": 2.0,
        "fill_temperature_K": 293.15,
        "fuel_surface_roughness_m": 1e-6,
        "clad_surface_roughness_m": 5e-7,
        "fuel_emissivity": 0.8,
        "clad_emissivity": 0.7,
        "contact_pressure_MPa": 0.0,
    },
    "surface_roughness_m": 1e-6,
    "emissivity": 0.7,
}


def test_th_inputs_schema_with_and_without_optional_fields() -> None:
    v = _validator()
    assert list(v.iter_errors(_design_doc({}))) == []
    assert list(v.iter_errors(_design_doc({"coolant_material_id": "coolant.h2o"}))) == []
    assert list(v.iter_errors(_design_doc(copy.deepcopy(_EXPLICIT_TH)))) == []
    for fx in ("ap1000_feasibility.json", "bwr4_mk1_feasibility.json", "rbmk1000_feasibility.json"):
        assert (FIXTURES_DIR / fx).exists()

    bad_cases = [
        {"surface_roughness_m": -1e-6},
        {"emissivity": 1.5},
        {"gap_fill_gas": {"cold_fill_pressure_MPa": 0.0}},
        {"form_loss_coefficients": [{"location": "inlet", "K": 0.5}]},
        {"form_loss_coefficients": [{"location": "inlet", "K": -0.1, "label": "x"}]},
        {"natural_circulation_loop": {"delta_z_m": None}},
        {"unknown_th_field": 1.0},
    ]
    for th in bad_cases:
        assert list(v.iter_errors(_design_doc(th))), th

    schema_text = SCHEMA_PATH.read_text(encoding="utf-8")
    schema = json.loads(schema_text)
    th_props = schema["properties"]["thermal_hydraulics"]["properties"]
    for key in ("natural_circulation_loop", "form_loss_coefficients", "gap_fill_gas", "surface_roughness_m", "emissivity"):
        assert key in th_props
    assert '"default"' not in schema_text


def test_th_inputs_missing_required_raise_missing_th_input_error() -> None:
    empty = {"thermal_hydraulics": {}}
    for fn in (
        require_natural_circulation_loop,
        require_form_loss_coefficients,
        require_gap_fill_gas,
        require_surface_roughness_m,
        require_emissivity,
    ):
        with pytest.raises(MissingTHInputError) as exc:
            fn(empty)
        assert "MissingTHInputError" in str(exc.value)
        assert exc.value.missing_fields

    partial_loop = {"thermal_hydraulics": {"natural_circulation_loop": {"segments": []}}}
    with pytest.raises(MissingTHInputError) as exc:
        require_natural_circulation_loop(partial_loop)
    assert any("delta_z_m" in f for f in exc.value.missing_fields)

    partial_gap = {"thermal_hydraulics": {"gap_fill_gas": {"gas_species": "helium"}}}
    with pytest.raises(MissingTHInputError) as exc:
        require_gap_fill_gas(partial_gap)
    assert "thermal_hydraulics.gap_fill_gas.cold_fill_pressure_MPa" in exc.value.missing_fields
    assert "thermal_hydraulics.gap_fill_gas.clad_emissivity" in exc.value.missing_fields

    full = {"thermal_hydraulics": copy.deepcopy(_EXPLICIT_TH)}
    assert require_natural_circulation_loop(full)["delta_z_m"] == 3.0
    assert len(require_form_loss_coefficients(full, locations=["inlet", "spacer_grid"])) == 2
    with pytest.raises(MissingTHInputError):
        require_form_loss_coefficients(full, locations=["outlet"])
    assert require_gap_fill_gas(full)["gas_species"] == "helium"
    assert require_surface_roughness_m(full) == 1e-6
    assert require_emissivity(full) == 0.7
    assert require_th_inputs(full, "thermal_radiation")["emissivity"] == 0.7
    legs = {"thermal_hydraulics": {"natural_circulation_loop": {"hot_leg_height_m": 5.0, "cold_leg_height_m": 1.0, "segments": _EXPLICIT_TH["natural_circulation_loop"]["segments"]}}}
    assert require_natural_circulation_loop(legs)["hot_leg_height_m"] == 5.0
