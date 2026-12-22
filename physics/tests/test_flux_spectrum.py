"""Tests for M3-T12 core flux energy spectrum group structures and lethargy flux."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.neutronics.spectrum import (
    SUPPORTED_GROUP_STRUCTURES,
    default_group_structure_for_preset,
    resolve_group_structure,
    validate_custom_energy_edges,
)
from physics.neutronics.tallies import TallyConfig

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


def test_preset_default_group_structures() -> None:
    assert default_group_structure_for_preset("quick") == "CASMO-70"
    assert default_group_structure_for_preset("standard") == "SHEM-361"
    assert default_group_structure_for_preset("high") == "SHEM-361"


@pytest.mark.parametrize(
    ("name", "expected_groups"),
    [
        ("SHEM-361", 361),
        ("CASMO-70", 70),
        ("CASMO-2", 2),
        ("ECCO-33", 33),
        ("VITAMIN-J-175", 175),
        ("CCFE-709", 709),
    ],
)
def test_all_builtin_group_structures_resolve_from_openmc(name: str, expected_groups: int) -> None:
    assert name in SUPPORTED_GROUP_STRUCTURES
    resolved = resolve_group_structure(name)
    assert resolved.name == name
    assert resolved.group_count == expected_groups
    assert resolved.source == "openmc.mgxs.GROUP_STRUCTURES"
    assert resolved.openmc_version == "0.16.0"
    assert len(resolved.edges_eV) == expected_groups + 1


def test_custom_energy_edges_validation() -> None:
    edges = validate_custom_energy_edges([1.0e-5, 0.625, 1.0e5, 2.0e7])
    assert edges == (1.0e-5, 0.625, 1.0e5, 2.0e7)
    resolved = resolve_group_structure(custom_edges_eV=edges)
    assert resolved.name == "user_defined"
    assert resolved.group_count == 3
    assert resolved.source == "user_defined"

    with pytest.raises(ValueError, match="at least 2"):
        validate_custom_energy_edges([1.0])
    with pytest.raises(ValueError, match="strictly positive"):
        validate_custom_energy_edges([0.0, 1.0, 10.0])
    with pytest.raises(ValueError, match="strictly positive"):
        validate_custom_energy_edges([-1.0, 1.0])
    with pytest.raises(ValueError, match="strictly increasing"):
        validate_custom_energy_edges([1.0, 1.0, 10.0])
    with pytest.raises(ValueError, match="strictly increasing"):
        validate_custom_energy_edges([1.0, 10.0, 5.0])
    with pytest.raises(ValueError, match="finite"):
        validate_custom_energy_edges([1.0, math.inf])


def test_live_openmc_flux_spectrum_shem361_and_custom_groups(tmp_path: Path) -> None:
    design = _load_ap1000()
    thermal_power_w = 3.4e9

    # 1. Default Standard/High SHEM-361 live run
    tcfg_shem = TallyConfig(
        enable_tallies=True,
        axial_zones=10,
        mesh_xy_dimension=(4, 4),
        thermal_power_W=thermal_power_w,
        enable_spectrum=True,
        preset="standard",
    )
    cfg_shem = EigenvalueRunConfig(
        batches=5,
        inactive=2,
        particles=50,
        seed=12,
        accuracy_tier="screening",
        threads=2,
        tally_config=tcfg_shem,
        thermal_power_W=thermal_power_w,
    )
    res1 = run_openmc_eigenvalue(design, tmp_path / "jobs", "omc_t12_shem", cfg_shem)
    assert res1.status == "completed"
    ts1 = json.loads((res1.job_dir / "tally_summary.json").read_text(encoding="utf-8"))
    _validate_tally_schema(ts1)

    spec1 = ts1["flux_spectrum"]
    assert spec1["group_structure_name"] == "SHEM-361"
    assert spec1["group_count"] == 361
    assert spec1["source"] == "openmc.mgxs.GROUP_STRUCTURES"
    assert spec1["openmc_version"] == "0.16.0"
    assert len(spec1["flux"]) == 361
    assert len(spec1["flux_std_dev"]) == 361
    assert len(spec1["flux_per_unit_lethargy"]) == 361
    assert len(spec1["flux_per_unit_lethargy_std_dev"]) == 361
    assert spec1["total_flux"] > 0.0
    assert max(spec1["flux_per_unit_lethargy"]) > 0.0
    assert all(math.isfinite(v) and v >= 0.0 for v in spec1["flux_per_unit_lethargy"])

    # 2. Custom user-defined 3-group spectrum live run
    custom_edges = (1.0e-5, 0.625, 1.0e5, 2.0e7)
    tcfg_custom = TallyConfig(
        enable_tallies=True,
        axial_zones=10,
        mesh_xy_dimension=(4, 4),
        thermal_power_W=thermal_power_w,
        enable_spectrum=True,
        spectrum_custom_edges_eV=custom_edges,
    )
    cfg_custom = EigenvalueRunConfig(
        batches=5,
        inactive=2,
        particles=50,
        seed=13,
        accuracy_tier="screening",
        threads=2,
        tally_config=tcfg_custom,
        thermal_power_W=thermal_power_w,
    )
    res2 = run_openmc_eigenvalue(design, tmp_path / "jobs", "omc_t12_custom", cfg_custom)
    assert res2.status == "completed"
    ts2 = json.loads((res2.job_dir / "tally_summary.json").read_text(encoding="utf-8"))
    _validate_tally_schema(ts2)

    spec2 = ts2["flux_spectrum"]
    assert spec2["group_structure_name"] == "user_defined"
    assert spec2["group_count"] == 3
    assert spec2["source"] == "user_defined"
    assert spec2["energy_edges_eV"] == list(custom_edges)
    assert spec2["total_flux"] > 0.0
    assert all(v > 0.0 for v in spec2["flux_per_unit_lethargy"])


class _FakeSpectrumTally:
    """Minimal stand-in for an OpenMC flux spectrum tally (mean/std_dev shaped [groups, 1, scores])."""

    def __init__(self, n_groups: int) -> None:
        import numpy as np

        self.name = "core_flux_spectrum"
        self.scores = ["flux"]
        self.mean = np.ones((n_groups, 1, 1), dtype=np.float64)
        self.std_dev = np.full((n_groups, 1, 1), 0.01, dtype=np.float64)


def test_custom_sub_1e5_ev_edges_keep_their_own_lower_edge() -> None:
    import numpy as np

    from physics.neutronics.spectrum import (
        LETHARGY_LOWER_CLAMP_EV,
        ResolvedGroupStructure,
        extract_flux_spectrum,
    )

    edges = (1.0e-7, 1.0e-6, 5.0e-6, 1.0)
    resolved = ResolvedGroupStructure(name="user_defined", edges_eV=edges, source="user_defined")
    out = extract_flux_spectrum(_FakeSpectrumTally(3), resolved)
    widths = out["lethargy_widths"]
    expected = [math.log(edges[i + 1] / edges[i]) for i in range(3)]
    assert widths == pytest.approx(expected, rel=1e-12)
    assert all(w > 0.0 for w in widths)
    # The old np.maximum clamp would have replaced 1e-7 and 1e-6 with 1e-5.
    assert widths[0] != pytest.approx(math.log(edges[1] / LETHARGY_LOWER_CLAMP_EV))
    assert np.all(np.isfinite(out["flux_per_unit_lethargy"]))


def test_zero_lower_edge_is_clamped_to_1e5_ev() -> None:
    from physics.neutronics.spectrum import (
        LETHARGY_LOWER_CLAMP_EV,
        ResolvedGroupStructure,
        extract_flux_spectrum,
    )

    shem = resolve_group_structure("SHEM-361")
    assert shem.edges_eV[0] == 0.0
    out = extract_flux_spectrum(_FakeSpectrumTally(shem.group_count), shem)
    assert out["lethargy_widths"][0] == pytest.approx(
        math.log(shem.edges_eV[1] / LETHARGY_LOWER_CLAMP_EV), rel=1e-12
    )
    assert all(w > 0.0 and math.isfinite(w) for w in out["lethargy_widths"])

    manual = ResolvedGroupStructure(
        name="user_defined", edges_eV=(0.0, 1.0e-6, 1.0), source="user_defined"
    )
    with pytest.raises(ValueError, match="Invalid spectrum bins"):
        # 0.0 is clamped to 1e-5 eV, which is above the 1e-6 eV upper edge: invalid bin.
        extract_flux_spectrum(_FakeSpectrumTally(2), manual)
