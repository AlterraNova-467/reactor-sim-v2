"""Tests for M3-T13 peaking factors (F_xy, F_dH, F_z, 3D F_Q) and hot-pin q'(z) handoff."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest

from physics.neutronics.peaking import (
    compute_peaking_and_hot_pin_profile,
    compute_peaking_factor,
)
from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.neutronics.tallies import TallyConfig

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"
SCHEMAS_DIR = REPO_ROOT / "docs" / "schemas"


def _load_ap1000() -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / "ap1000_feasibility.json").read_text(encoding="utf-8"))


def _validate(instance: dict[str, Any], schema_name: str) -> None:
    schema = json.loads((SCHEMAS_DIR / schema_name).read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = list(validator.iter_errors(instance))
    assert not errors, f"{schema_name} errors: {[e.message for e in errors]}"


def test_peaking_factor_exact_value_and_correlated_uncertainty() -> None:
    # 4 active bins (plus 1 zero void bin that must be excluded from active mean)
    vals = np.array([0.0, 10.0, 20.0, 30.0, 40.0], dtype=np.float64)
    stds = np.array([0.0, 0.5, 1.0, 1.5, 2.0], dtype=np.float64)
    est = compute_peaking_factor(vals, stds, exclude_zeros=True)

    # Mean of active bins = 25.0, peak = 40.0 -> F = 1.6
    assert est.active_bin_count == 4
    assert est.peak_flat_index == 4
    assert est.value == pytest.approx(1.6, rel=1e-12)

    # Analytical first-order variance: S=100, x_m=40, N=4
    # dF/dx_m = 4 * 60 / 10000 = 0.024; dF/dx_j = -4 * 40 / 10000 = -0.016
    expected_var = (0.024 * 2.0) ** 2 + ((-0.016) ** 2) * (0.5**2 + 1.0**2 + 1.5**2)
    assert est.std_dev == pytest.approx(math.sqrt(expected_var), rel=1e-12)

    # With exclude_zeros=False (all N=5 bins are physical fuel pins): mean = 20.0 -> F = 2.0
    est_all = compute_peaking_factor(vals, stds, exclude_zeros=False)
    assert est_all.active_bin_count == 5
    assert est_all.value == pytest.approx(2.0, rel=1e-12)
    df_dxm_all = 5 * 60.0 / 10000.0
    df_dxj_all = -5 * 40.0 / 10000.0
    expected_var_all = (df_dxm_all * 2.0) ** 2 + (df_dxj_all**2) * (0.5**2 + 1.0**2 + 1.5**2)
    assert est_all.std_dev == pytest.approx(math.sqrt(expected_var_all), rel=1e-12)


def test_peaking_unconverged_and_unverified_margin_usability_flags() -> None:
    # Minimal synthetic mesh-only tally_summary for fallback and flag verification
    n_z = 10
    p3d = np.ones((n_z, 2, 2), dtype=np.float64) * 1.0e6
    p3d[4, 1, 0] = 2.0e6
    s3d = p3d * 0.02
    ts = {
        "normalization": {"basis": "thermal_power_W"},
        "assembly_fission_power": {
            "x_centers_cm": [-10.0, 10.0],
            "y_centers_cm": [-10.0, 10.0],
            "power": [[1e7, 1e7], [1.1e7, 1e7]],
            "std_dev": [[1e5, 1e5], [1e5, 1e5]],
        },
        "axial_power_profile": {
            "z_centers_cm": [float(-180 + 40 * i) for i in range(n_z)],
            "power": [4e6] * n_z,
            "std_dev": [1e5] * n_z,
        },
        "mesh_3d_flux_heating": {
            "mesh": {
                "dimension_xyz": [2, 2, n_z],
                "x_edges_cm": [-20.0, 0.0, 20.0],
                "y_edges_cm": [-20.0, 0.0, 20.0],
                "z_edges_cm": [float(-200 + 40 * i) for i in range(n_z + 1)],
            },
            "fission_power": {
                "unit": "W",
                "mean": p3d.ravel().tolist(),
                "std_dev": s3d.ravel().tolist(),
            },
        },
    }

    r_unconv = compute_peaking_and_hot_pin_profile(ts, verified=False, source_converged=False)
    assert r_unconv["usable_for_final_margins"] is False
    assert "unconverged" in r_unconv["margin_usability_reason"].lower()

    r_unver = compute_peaking_and_hot_pin_profile(ts, verified=False, source_converged=True)
    assert r_unver["usable_for_final_margins"] is False
    assert "unverified" in r_unver["margin_usability_reason"].lower()

    r_ver = compute_peaking_and_hot_pin_profile(ts, verified=True, source_converged=True)
    assert r_ver["usable_for_final_margins"] is True
    assert r_ver["hot_pin_axial_lhgr"]["hot_pin_id"] == "col_x0_y1"
    assert r_ver["hot_pin_axial_lhgr"]["source"] == "mesh_3d_column_fallback"
    assert r_ver["hot_pin_axial_lhgr"]["unit"] == "kW/m"
    # Peak zone power = 2e6 W over dz = 0.4 m -> 5000 kW/m
    assert r_ver["hot_pin_axial_lhgr"]["peak_lhgr"] == pytest.approx(5000.0, rel=1e-12)


def test_live_openmc_peaking_factors_and_hot_pin_lhgr(tmp_path: Path) -> None:
    design = _load_ap1000()
    thermal_power_w = 3.4e9
    tcfg = TallyConfig(
        enable_tallies=True,
        axial_zones=12,
        mesh_xy_dimension=(5, 5),
        radial_rings=5,
        thermal_power_W=thermal_power_w,
        enable_spectrum=True,
        preset="quick",
    )
    cfg = EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=60,
        seed=13,
        accuracy_tier="screening",
        threads=2,
        tally_config=tcfg,
        thermal_power_W=thermal_power_w,
    )
    res = run_openmc_eigenvalue(design, tmp_path / "jobs", "omc_t13_01", cfg)
    assert res.status == "completed"

    rs = json.loads((res.job_dir / "result_summary.json").read_text(encoding="utf-8"))
    ts = json.loads((res.job_dir / "tally_summary.json").read_text(encoding="utf-8"))
    _validate(rs, "result_summary.schema.json")
    _validate(ts, "tally_summary.schema.json")

    # result_summary.json carries F_xy, F_dH, F_z, F_Q with 1-sigma uncertainties
    pf = rs["peaking_factors"]
    for key in ("F_xy", "F_dH", "F_z", "F_Q"):
        assert pf[key]["value"] >= 1.0
        assert pf[key]["std_dev"] >= 0.0
        assert pf[key]["unit"] == "dimensionless"

    # True per-physical-pin-instance F_dH (41,448 pins) and 3D F_Q (41,448 x 12 segments)
    pin_p = ts["pin_cell_fission_power"]
    assert pin_p["instance_count"] == 41448
    assert sum(pin_p["power"]) == pytest.approx(thermal_power_w, rel=1e-6)

    pk = ts["peaking_and_hot_pin"]
    assert pk["usable_for_final_margins"] is False  # screening/unverified run cannot be used for final margins
    assert pk["factors"]["F_dH"]["active_bin_count"] == 41448
    assert pk["factors"]["F_Q"]["active_bin_count"] == 41448 * 12

    hot_pin_power = float(pin_p["hot_pin_instance"]["power"])
    expected_f_dh = 41448.0 * hot_pin_power / sum(pin_p["power"])
    assert pf["F_dH"]["value"] == pytest.approx(expected_f_dh, rel=1e-9)

    lhgr = pk["hot_pin_axial_lhgr"]
    assert lhgr["source"] == "pin_instance_axial_tally"
    assert lhgr["unit"] == "kW/m"
    assert lhgr["axial_zones"] == 12
    assert len(lhgr["q_prime"]) == 12
    assert len(lhgr["q_prime_std_dev"]) == 12
    assert lhgr["peak_lhgr"] > 0.0
    assert lhgr["hot_pin_id"].startswith("cell_") and "_inst_" in lhgr["hot_pin_id"]
    assert lhgr["total_hot_pin_power"] == pytest.approx(hot_pin_power, rel=1e-6)

    # Integral q'(z) dz == P_hot_pin
    dz_m = float(lhgr["dz_cm"]) / 100.0
    integral_w = sum(float(q) * 1000.0 * dz_m for q in lhgr["q_prime"])
    assert integral_w == pytest.approx(hot_pin_power, rel=1e-6)
