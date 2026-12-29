"""M4-T18 tests: per-run CFD ignore toggle, provenance, and reserved SolverAdapter slot."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from physics.models.depletion_ready import (
    DEFAULT_CFD_IGNORE_TOGGLE,
    reserved_cfd_solver_registered,
    reserved_slot_contains_placeholder_solver,
    reserved_solver_adapter_ids,
    resolve_cfd_ignore_toggle,
)
from physics.tests.test_m4_t05_forced_convection import _power_field
from physics.tests.test_m4_t13_th_solver import _two_pin_square_design, _water_inputs
from physics.thermal_hydraulics import THSolverError, build_th_mesh, solve_full_core_th
from physics.worker.th_runner import run_th_solve

REPO_ROOT = Path(__file__).resolve().parents[2]
SOLVER_ADAPTER_RS = REPO_ROOT / "src-tauri" / "src" / "solver_adapter" / "mod.rs"
PLACEHOLDER_MARKERS = (
    "class DummyCfd",
    "class PlaceholderCfd",
    "class StubCfd",
    "class FakeCfd",
    "struct DummyCfd",
    "struct PlaceholderCfd",
    "struct StubCfd",
    "struct FakeCfd",
    "impl SolverAdapter for Dummy",
    "impl SolverAdapter for Placeholder",
    "impl SolverAdapter for Stub",
    "impl SolverAdapter for Fake",
)


def _solve(toggle: bool | None = None, **overrides: Any):
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 20.0e3 for c in mesh.columns})
    inputs = _water_inputs(**overrides)
    if toggle is not None:
        inputs.cfd_ignore_toggle = toggle
    return solve_full_core_th(mesh, power, inputs)


def _physics_results(result) -> dict[str, Any]:
    summary = result.th_summary
    pressures = []
    cell_pressures = []
    for rec in result.channels:
        drop = rec.pressure_drop
        pressures.append(
            None
            if drop is None
            else {
                "channel_id": rec.channel_id,
                "dP_fric_Pa": drop.dP_fric_Pa,
                "dP_form_Pa": drop.dP_form_Pa,
                "dP_grav_Pa": drop.dP_grav_Pa,
                "dP_acc_Pa": drop.dP_acc_Pa,
                "dP_total_Pa": drop.dP_total_Pa,
            }
        )
        for cell in rec.cells:
            cell_pressures.append(
                {
                    "channel_id": rec.channel_id,
                    "axial_zone": cell.get("axial_zone"),
                    "pressure_Pa": cell.get("pressure_Pa"),
                }
            )
    return {
        "temperature_fields": summary["temperature_fields"],
        "pressures": pressures,
        "cell_pressures": cell_pressures,
        "margins": summary["margins"],
        "mdnbr": summary["mdnbr"],
        "mcpr": summary.get("mcpr"),
        "channel_cells": [
            {
                "channel_id": channel["channel_id"],
                "mass_flow_kg_s": channel["mass_flow_kg_s"],
                "cells": channel["cells"],
            }
            for channel in summary["channels"]
        ],
    }


def test_cfd_ignore_toggle_true_and_false_are_accepted_and_recorded_in_provenance() -> None:
    ignored = _solve(True)
    active = _solve(False)

    assert ignored.th_summary["cfd_ignore_toggle"] is True
    assert ignored.provenance["cfd_ignore_toggle"] is True
    assert ignored.th_summary["provenance"]["cfd_ignore_toggle"] is True
    assert ignored.provenance["cfd_ignore_toggle_source"] == "th_solve_inputs"

    assert active.th_summary["cfd_ignore_toggle"] is False
    assert active.provenance["cfd_ignore_toggle"] is False
    assert active.th_summary["provenance"]["cfd_ignore_toggle"] is False
    assert active.provenance["cfd_ignore_toggle_source"] == "th_solve_inputs"

    for result in (ignored, active):
        assert result.provenance["cfd_used"] is False
        assert result.provenance["cfd_solver_shipped_in_v2"] is False
        assert result.provenance["th_depends_on_3d_turbulent_cfd"] is False


def test_cfd_ignore_toggle_omitted_defaults_cleanly_and_is_recorded() -> None:
    result = _solve()
    assert DEFAULT_CFD_IGNORE_TOGGLE is True
    assert resolve_cfd_ignore_toggle() == (True, "v2_default_reserved_cfd_slot_ignored")
    assert result.th_summary["cfd_ignore_toggle"] is True
    assert result.provenance["cfd_ignore_toggle"] is True
    assert result.provenance["cfd_ignore_toggle_source"] == "v2_default_reserved_cfd_slot_ignored"


def test_cfd_ignore_toggle_from_design_thermal_hydraulics_is_honored() -> None:
    design = {
        "thermal_hydraulics": {
            "cfd_ignore_toggle": False,
            "gap_fill_gas": _water_inputs().design["thermal_hydraulics"]["gap_fill_gas"],
        }
    }
    result = _solve(design=design)
    assert result.th_summary["cfd_ignore_toggle"] is False
    assert result.provenance["cfd_ignore_toggle"] is False
    assert (
        result.provenance["cfd_ignore_toggle_source"]
        == "design.thermal_hydraulics.cfd_ignore_toggle"
    )


def test_cfd_ignore_toggle_rejects_non_boolean_and_null_placeholder() -> None:
    with pytest.raises(THSolverError, match="boolean"):
        _solve(cfd_ignore_toggle="yes")
    design = {
        "thermal_hydraulics": {
            "cfd_ignore_toggle": None,
            "gap_fill_gas": _water_inputs().design["thermal_hydraulics"]["gap_fill_gas"],
        }
    }
    with pytest.raises(THSolverError, match="null placeholder"):
        _solve(design=design)


def test_cfd_th_results_are_bit_for_bit_identical_whether_slot_is_ignored_or_not() -> None:
    ignored = _solve(True)
    active = _solve(False)
    assert _physics_results(ignored) == _physics_results(active)
    assert ignored.th_summary["temperature_fields"] == active.th_summary["temperature_fields"]
    assert ignored.th_summary["margins"] == active.th_summary["margins"]
    assert ignored.th_summary["mdnbr"] == active.th_summary["mdnbr"]
    assert ignored.th_summary.get("mcpr") == active.th_summary.get("mcpr")
    assert ignored.plot_data == active.plot_data


def test_cfd_worker_inputs_record_toggle_in_th_summary(tmp_path: Path) -> None:
    mesh = build_th_mesh(_two_pin_square_design(), axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 12.0e3 for c in mesh.columns})
    ignored_dir = tmp_path / "cfd_ignored"
    active_dir = tmp_path / "cfd_not_ignored"
    ignored = run_th_solve(
        run_id="cfd_ignored",
        job_dir=ignored_dir,
        mesh=mesh,
        power=power,
        inputs=_water_inputs(cfd_ignore_toggle=True, total_mass_flow_kg_s=0.64),
    )
    active = run_th_solve(
        run_id="cfd_not_ignored",
        job_dir=active_dir,
        mesh=mesh,
        power=power,
        inputs=_water_inputs(cfd_ignore_toggle=False, total_mass_flow_kg_s=0.64),
    )
    assert ignored.status == "completed"
    assert active.status == "completed"
    ignored_summary = json.loads((ignored_dir / "result_summary.json").read_text(encoding="utf-8"))
    active_summary = json.loads((active_dir / "result_summary.json").read_text(encoding="utf-8"))
    assert ignored_summary["th_summary"]["cfd_ignore_toggle"] is True
    assert ignored_summary["th_summary"]["provenance"]["cfd_ignore_toggle"] is True
    assert active_summary["th_summary"]["cfd_ignore_toggle"] is False
    assert active_summary["th_summary"]["provenance"]["cfd_ignore_toggle"] is False
    assert ignored_summary["th_summary"]["temperature_fields"] == active_summary["th_summary"][
        "temperature_fields"
    ]
    assert ignored_summary["th_summary"]["mdnbr"] == active_summary["th_summary"]["mdnbr"]
    assert ignored_summary["th_summary"].get("mcpr") == active_summary["th_summary"].get("mcpr")
    assert ignored_summary["th_summary"]["margins"] == active_summary["th_summary"]["margins"]


def test_solver_adapter_reserved_slot_has_no_placeholder_cfd_solver() -> None:
    assert reserved_solver_adapter_ids() == ()
    assert reserved_cfd_solver_registered() is False
    assert reserved_slot_contains_placeholder_solver() is False

    rust_src = SOLVER_ADAPTER_RS.read_text(encoding="utf-8")
    assert "trait SolverAdapter" in rust_src
    assert "SolverAdapterRegistry" in rust_src
    for marker in PLACEHOLDER_MARKERS:
        assert marker not in rust_src

    production_roots = (
        REPO_ROOT / "physics" / "models",
        REPO_ROOT / "physics" / "thermal_hydraulics",
    )
    for root in production_roots:
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for marker in PLACEHOLDER_MARKERS:
                assert marker not in text, f"{path} contains placeholder CFD marker {marker}"

    result = _solve(True)
    assert result.provenance["reserved_solver_adapter_ids"] == []
    assert result.provenance["reserved_slot_contains_placeholder_solver"] is False
