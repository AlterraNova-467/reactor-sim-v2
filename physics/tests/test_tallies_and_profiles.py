"""Tests for M3-T11 neutronics tallies, 3D mesh, radial/axial profiles, and power normalization."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.neutronics.tallies import (
    AXIAL_ZONES_MAX,
    AXIAL_ZONES_MIN,
    EV_TO_JOULES,
    PROPOSED_TALLY_UNCERTAINTY_THRESHOLDS,
    TallyConfig,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
SCHEMAS_DIR = REPO_ROOT / "docs" / "schemas"


def _load_ap1000() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))


def _validate_tally_schema(instance: dict[str, Any]) -> None:
    schema = json.loads((SCHEMAS_DIR / "tally_summary.schema.json").read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = list(validator.iter_errors(instance))
    assert not errors, f"tally_summary.schema.json errors: {[e.message for e in errors]}"


def test_tally_config_axial_zone_bounds() -> None:
    TallyConfig(axial_zones=AXIAL_ZONES_MIN).validate()
    TallyConfig(axial_zones=AXIAL_ZONES_MAX).validate()
    with pytest.raises(ValueError, match="axial_zones"):
        TallyConfig(axial_zones=AXIAL_ZONES_MIN - 1).validate()
    with pytest.raises(ValueError, match="axial_zones"):
        TallyConfig(axial_zones=AXIAL_ZONES_MAX + 1).validate()
    with pytest.raises(ValueError, match="thermal_power_W"):
        TallyConfig(thermal_power_W=0.0).validate()
    with pytest.raises(ValueError, match="thermal_power_W"):
        TallyConfig(thermal_power_W=-100.0).validate()


def test_proposed_tally_uncertainty_thresholds_present() -> None:
    assert PROPOSED_TALLY_UNCERTAINTY_THRESHOLDS["proposal_id"] == "tally_uncertainty_thresholds_v1"
    assert PROPOSED_TALLY_UNCERTAINTY_THRESHOLDS["review_ticket"] == "M3-T22"
    assert EV_TO_JOULES == pytest.approx(1.602176634e-19, rel=0.0, abs=0.0)


def test_live_openmc_tallies_mesh_profiles_and_power_normalization(tmp_path: Path) -> None:
    design = _load_ap1000()
    thermal_power_w = 3.4e9  # 3400 MWth AP1000 thermal power
    tcfg = TallyConfig(
        enable_tallies=True,
        axial_zones=12,
        mesh_xy_dimension=(5, 5),
        radial_rings=5,
        thermal_power_W=thermal_power_w,
    )
    cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=60,
        seed=11,
        accuracy_tier="screening",
        threads=2,
        tally_config=tcfg,
        thermal_power_W=thermal_power_w,
    )
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", "omc_t11_01", cfg)
    assert res.status == "completed"

    ts_path = res.job_dir / "tally_summary.json"
    assert ts_path.exists()
    ts = json.loads(ts_path.read_text(encoding="utf-8"))
    _validate_tally_schema(ts)

    # Normalization basis and exact thermal power conservation
    norm = ts["normalization"]
    assert norm["basis"] == "thermal_power_W"
    assert norm["thermal_power_W"] == pytest.approx(thermal_power_w, rel=1e-12)
    assert norm["thermal_power_MWth"] == pytest.approx(3400.0, rel=1e-12)
    assert norm["source_rate_n_per_s"] > 0.0
    assert norm["power_unit"] == "W"
    assert norm["flux_unit"] == "n/(cm^2*s)"

    # True per-physical-pin-instance fission power (264 fuel rods x 157 assemblies = 41,448)
    cell_p = ts["pin_cell_fission_power"]
    assert cell_p["filter_type"] == "cell_instance"
    assert cell_p["unique_cell_count"] == 264
    assert cell_p["instance_count"] == 41448
    assert cell_p["cell_count"] == 41448
    assert len(cell_p["power"]) == 41448
    assert len(cell_p["std_dev"]) == 41448
    assert cell_p["total_power"] == pytest.approx(thermal_power_w, rel=1e-6)
    assert sum(cell_p["power"]) == pytest.approx(thermal_power_w, rel=1e-6)
    assert cell_p["hot_pin_instance"]["power"] == pytest.approx(max(cell_p["power"]), rel=1e-12)
    assert len(cell_p["top_pins"]) == 20
    assert cell_p["hot_pin_axial_power"]["axial_zones"] == 12
    assert cell_p["hot_pin_axial_power"]["total_power"] == pytest.approx(
        cell_p["hot_pin_instance"]["power"], rel=1e-6
    )
    assert cell_p["pin_3d_peak"]["active_bin_count"] == 41448 * 12

    # Assembly 2D fission power
    asm_p = ts["assembly_fission_power"]
    assert asm_p["dimension_xy"] == [15, 15]
    assert asm_p["index_order"] == "y_x"
    asm_sum = sum(sum(row) for row in asm_p["power"])
    assert asm_sum == pytest.approx(thermal_power_w, rel=1e-4)

    # 3D mesh flux and heating (viewer-ready)
    m3 = ts["mesh_3d_flux_heating"]
    assert m3["mesh"]["dimension_xyz"] == [5, 5, 12]
    assert m3["mesh"]["shape_zyx"] == [12, 5, 5]
    assert m3["mesh"]["index_order"] == "z_y_x"
    assert len(m3["flux"]["mean"]) == 5 * 5 * 12
    assert len(m3["fission_power"]["mean"]) == 5 * 5 * 12
    assert len(m3["heating_local"]["mean"]) == 5 * 5 * 12
    assert max(m3["flux"]["mean"]) > 0.0
    assert sum(m3["fission_power"]["mean"]) == pytest.approx(thermal_power_w, rel=1e-4)
    assert sum(m3["heating_local"]["mean"]) > 0.0

    # Axial power profile (12 zones within 10-20)
    ax = ts["axial_power_profile"]
    assert ax["axial_zones"] == 12
    assert len(ax["power"]) == 12
    assert len(ax["std_dev"]) == 12
    assert len(ax["z_edges_cm"]) == 13
    assert len(ax["z_centers_cm"]) == 12
    assert sum(ax["power"]) == pytest.approx(thermal_power_w, rel=1e-4)
    assert all(math.isfinite(v) for v in ax["linear_power"])

    # Radial power profile
    rad = ts["radial_power_profile"]
    assert rad["ring_count"] == 5
    assert len(rad["rings"]) == 5
    assert any(r["mean_bin_power"] > 0.0 for r in rad["rings"])
