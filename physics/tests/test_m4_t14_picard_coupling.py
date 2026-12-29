"""M4-T14 tests: OpenMC <-> 3D TH Picard coupling, WMP treatment, and lifecycle."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import openmc
import pytest

from physics.coupling.criteria import load_picard_criteria
from physics.coupling.distributed import (
    apply_distributed_cell_feedback,
    build_distributed_feedback_payload,
)
from physics.coupling.feedback import (
    apply_under_relaxation,
    detect_sign_flip_oscillation,
    map_th_temperatures_to_materials,
    select_under_relaxation_omega,
)
from physics.coupling.picard import PicardConfig, run_picard_coupling
from physics.coupling.temperature import (
    APPROVED_OPENMC_TEMPERATURE,
    WMP_DISABLED_REASON_PHOTON_TRANSPORT,
    TemperatureTreatmentError,
    inspect_wmp_availability,
    resolve_temperature_treatment,
)
from physics.geometry.archetypes import register_builtin_archetypes
from physics.geometry.registry import DEFAULT_REGISTRY
from physics.geometry.subparts import SubPartLibrary
from physics.neutronics.library import DEFAULT_MANIFEST_PATH, NuclearDataSelection
from physics.neutronics.model_builder import build_full_core_openmc_model
from physics.neutronics.runner import EigenvalueRunConfig, EigenvalueRunResult
from physics.neutronics.tallies import _resolve_instance_xy_cm
from physics.tests.test_m4_t05_forced_convection import _power_field
from physics.tests.test_m4_t13_th_solver import (
    _two_pin_square_design,
    _water_inputs,
)
from physics.thermal_hydraulics.mesh import build_th_mesh
from physics.thermal_hydraulics.solver import (
    ChannelSolveRecord,
    FullCoreTHResult,
    solve_full_core_th,
)
from physics.worker.coupling_runner import run_coupled_picard

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "docs" / "schemas" / "result_summary.schema.json"


def _write_cross_sections(path: Path, *, wmp: bool) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ['<?xml version="1.0"?>', "<cross_sections>"]
    if wmp:
        wmp_dir = path.parent / "wmp"
        wmp_dir.mkdir(exist_ok=True)
        (wmp_dir / "U235.h5").write_bytes(b"wmp")
        lines.append('  <library materials="U235" path="wmp/U235.h5" type="wmp" />')
    lines.append('  <library materials="U235" path="neutron/U235.h5" type="neutron" />')
    lines.append("</cross_sections>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _fake_library(xml_path: Path, name: str = "ENDF/B-VIII.0") -> Any:
    return SimpleNamespace(name=name, cross_sections_xml=xml_path)


def _eigenvalue_config() -> EigenvalueRunConfig:
    return EigenvalueRunConfig(
        batches=6,
        inactive=2,
        particles=40,
        seed=1,
        accuracy_tier="screening",
        thermal_power_W=40.0e3,
        tally_config=None,
    )


def _make_openmc_stub(
    *,
    keff: float = 1.01,
    keff_std: float = 5.0e-5,
    verified: bool = True,
):
    def _run(design_snapshot, jobs_root, run_id, config, **kwargs):
        del design_snapshot, config
        folder = kwargs.get("existing_job_folder")
        job_dir = Path(folder.root) if folder is not None else Path(jobs_root) / run_id
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / "tally_summary.json").write_text(
            json.dumps({"schema_version": "1.0.0", "run_id": run_id, "stub": True}) + "\n",
            encoding="utf-8",
        )
        (job_dir / "result_summary.json").write_text(
            json.dumps(
                {
                    "schema_version": "1.0.0",
                    "run_id": run_id,
                    "status": "completed",
                    "verified": {"value": verified, "reason": "stub OpenMC"},
                    "accuracy_tier": "screening",
                    "keff": {
                        "mean": keff,
                        "std_dev": keff_std,
                        "six_sigma": 6.0 * keff_std,
                    },
                    "shannon_entropy": {
                        "per_batch": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
                        "source_converged": True,
                    },
                    "provenance": {
                        "solver": "openmc",
                        "version": "0.16.0",
                        "library": "ENDF/B-VIII.0",
                        "seed": 1,
                        "batches": 6,
                        "particles": 40,
                        "hardware": {"stub": True},
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        statepoint = job_dir / "openmc_xml"
        statepoint.mkdir(exist_ok=True)
        sp = statepoint / "statepoint.6.h5"
        sp.write_bytes(b"stub")
        return EigenvalueRunResult(
            run_id=run_id,
            status="completed",
            job_dir=job_dir,
            accuracy_tier="screening",
            verified=verified,
            verified_reason="stub OpenMC",
            wake_lock_released=True,
            completed_batches=6,
            total_batches=6,
            keff_mean=keff,
            keff_std_dev=keff_std,
            keff_six_sigma=6.0 * keff_std,
            shannon_entropy=(1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
            source_converged=True,
            statepoint_path=sp,
        )

    return _run


def _stub_th_solver(mesh, power, inputs, **kwargs):
    del kwargs
    scale = 1.0 + 0.01 * float(sum(cell.Q_W for cell in power.cells) / 1.0e4)
    records = []
    fuel_rows = []
    clad_rows = []
    coolant_rows = []
    for column in mesh.columns:
        cells = []
        for cell in mesh.cells:
            if cell.channel_id != column.channel_id:
                continue
            t_fuel = 900.0 * scale
            t_clad = 600.0 * scale
            t_cool = 560.0 * scale
            cells.append(
                {
                    "axial_zone": cell.axial_zone,
                    "T_fuel_K": t_fuel,
                    "T_clad_outer_K": t_clad,
                    "T_coolant_K": t_cool,
                }
            )
            fuel_rows.append(
                {"channel_id": column.channel_id, "axial_zone": cell.axial_zone, "T_K": t_fuel}
            )
            clad_rows.append(
                {"channel_id": column.channel_id, "axial_zone": cell.axial_zone, "T_K": t_clad}
            )
            coolant_rows.append(
                {"channel_id": column.channel_id, "axial_zone": cell.axial_zone, "T_K": t_cool}
            )
        records.append(
            ChannelSolveRecord(
                channel_id=column.channel_id,
                coolant_id="H2O",
                regimes=("forced_convection",),
                mass_flow_kg_s=0.32,
                cells=cells,
                pressure_drop=None,
                usable_for_final_margins=True,
                reasons=[],
                flags=[],
                notes=[],
                raw={},
            )
        )
    gravity = [float(v) for v in inputs.gravity_direction]
    summary = {
        "accuracy_tier": inputs.accuracy_tier,
        "temperature_fields": {
            "fuel": fuel_rows,
            "clad": clad_rows,
            "coolant": coolant_rows,
            "structure": [],
        },
        "usable_for_final_margins": True,
        "margin_usability_reasons": [],
        "regimes_present": ["forced_convection"],
        "provenance": {"gravity_direction": gravity},
    }
    if inputs.flow_mode == "natural":
        summary["unvalidated_loop_solver"] = True
        summary["usable_for_final_margins"] = False
        summary["margin_usability_reasons"] = ["unvalidated loop solver"]
    return FullCoreTHResult(
        th_summary=summary,
        plot_data={},
        channels=tuple(records),
        usable_for_final_margins=bool(summary["usable_for_final_margins"]),
        accuracy_tier=inputs.accuracy_tier,
        provenance=summary["provenance"],
    )


def _picard_config(
    tmp_path: Path,
    xml_path: Path,
    *,
    power_scale_by_iteration: bool = False,
    gravity=(0.0, 0.0, -1.0),
    th_inputs=None,
    library_name: str = "ENDF/B-VIII.0",
    th_solver=solve_full_core_th,
) -> PicardConfig:
    design = _two_pin_square_design()
    inputs = th_inputs or _water_inputs(gravity_direction=gravity)
    iteration = {"n": 0}

    def mapper(mesh, tally_summary, **kwargs):
        del tally_summary, kwargs
        iteration["n"] += 1
        scale = 1.0 + (0.2 * iteration["n"] if power_scale_by_iteration else 0.0)
        return _power_field(mesh, {c.channel_id: 20.0e3 * scale for c in mesh.columns})

    return PicardConfig(
        design_snapshot=design,
        jobs_root=tmp_path / "jobs",
        run_id="picard_case",
        eigenvalue=_eigenvalue_config(),
        th_inputs=inputs,
        thermal_power_W=40.0e3,
        axial_zones=2,
        library_name=library_name,
        skip_prerun_gate=True,
        openmc_runner=_make_openmc_stub(),
        power_mapper=mapper,
        th_solver=th_solver,
        library_selector=lambda **kwargs: _fake_library(xml_path, library_name),
    )


def test_approved_picard_criteria_match_approval_record() -> None:
    criteria = load_picard_criteria()
    assert criteria.epsilon_P_floor == 0.01
    assert criteria.epsilon_P_sigma_multiplier == 2.0
    assert criteria.epsilon_P_hard_ceiling == 0.05
    assert criteria.epsilon_T_fuel_K == 5.0
    assert criteria.epsilon_T_coolant_clad_K == 1.0
    assert criteria.k_eff_sigma_multiplier == 2.0
    assert criteria.k_eff_floor == 2.0e-4
    assert criteria.consecutive_iterations == 2
    assert criteria.iteration_cap == 15
    assert criteria.under_relaxation_omega_boiling_or_oscillation == 0.5
    assert criteria.under_relaxation_omega_single_phase == 1.0
    assert APPROVED_OPENMC_TEMPERATURE == {
        "method": "interpolation",
        "multipole": True,
        "range": (250.0, 2500.0),
    }


def test_wmp_inspection_records_library_and_availability(tmp_path: Path) -> None:
    viii = _write_cross_sections(tmp_path / "viii" / "cross_sections.xml", wmp=False)
    treatment = resolve_temperature_treatment(
        library_name="ENDF/B-VIII.0",
        cross_sections_xml=viii,
    )
    assert treatment["temperature_method"] == "interpolation"
    assert treatment["wmp_active"] is False
    assert treatment["wmp_data_available"] is False
    assert treatment["settings_temperature"]["multipole"] is True

    vii = _write_cross_sections(tmp_path / "vii" / "cross_sections.xml", wmp=True)
    vii_treatment = resolve_temperature_treatment(
        library_name="ENDF/B-VII.1",
        cross_sections_xml=vii,
    )
    assert vii_treatment["wmp_data_available"] is True
    assert vii_treatment["wmp_active"] is True

    missing = _write_cross_sections(tmp_path / "vii_missing" / "cross_sections.xml", wmp=False)
    with pytest.raises(TemperatureTreatmentError, match="silent fallback"):
        resolve_temperature_treatment(
            library_name="ENDF/B-VII.1",
            cross_sections_xml=missing,
        )
    inspection = inspect_wmp_availability(viii)
    assert inspection["wmp_libraries_listed"] == 0


def test_photon_transport_disables_multipole_and_records_provenance_reason(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    viii = _write_cross_sections(tmp_path / "viii" / "cross_sections.xml", wmp=False)
    treatment = resolve_temperature_treatment(
        library_name="ENDF/B-VIII.0",
        cross_sections_xml=viii,
        photon_transport=True,
    )
    assert treatment["settings_temperature"]["method"] == "interpolation"
    assert treatment["settings_temperature"]["multipole"] is False
    assert treatment["settings_temperature"]["range"] == (250.0, 2500.0)
    assert treatment["wmp_active"] is False
    assert treatment["wmp_disabled_reason"] == WMP_DISABLED_REASON_PHOTON_TRANSPORT

    neutron_only = resolve_temperature_treatment(
        library_name="ENDF/B-VIII.0",
        cross_sections_xml=viii,
        photon_transport=False,
    )
    assert neutron_only["settings_temperature"]["multipole"] is True
    assert "wmp_disabled_reason" not in neutron_only

    fake_library = NuclearDataSelection(
        name="ENDF/B-VIII.0",
        role="primary",
        cross_sections_xml=viii,
        sha256="ab" * 32,
        available_sab_tables=frozenset({"c_H_in_H2O", "c_Zr_in_Zirconium_H"}),
        manifest_path=DEFAULT_MANIFEST_PATH,
    )
    monkeypatch.setattr(
        "physics.neutronics.model_builder.select_nuclear_data_library",
        lambda **kwargs: fake_library,
    )
    design = _two_pin_square_design()
    build_res = build_full_core_openmc_model(
        design,
        jobs_root=tmp_path / "jobs",
        run_id="photon_treatment_prov",
        batches=4,
        inactive=1,
        particles=10,
        photon_transport=True,
    )
    prov = json.loads(build_res.job_folder.provenance_path.read_text(encoding="utf-8"))
    assert prov["wmp_disabled_reason"] == WMP_DISABLED_REASON_PHOTON_TRANSPORT
    assert prov["wmp_active"] is False
    settings = openmc.Settings.from_xml(str(build_res.settings_xml))
    assert settings.temperature["multipole"] is False


def test_under_relaxation_only_changes_factor_when_required() -> None:
    criteria = load_picard_criteria()
    single = select_under_relaxation_omega(
        criteria=criteria,
        reactor_type="PWR",
        regimes_present=["forced_convection"],
        oscillating=False,
    )
    assert single["omega"] == 1.0
    osc = select_under_relaxation_omega(
        criteria=criteria,
        reactor_type="PWR",
        regimes_present=["forced_convection"],
        oscillating=True,
    )
    assert osc["omega"] == 0.5
    boiling = select_under_relaxation_omega(
        criteria=criteria,
        reactor_type="BWR",
        regimes_present=["two_phase_boiling"],
        oscillating=False,
    )
    assert boiling["omega"] == 0.5
    assert detect_sign_flip_oscillation([900.0, 910.0, 905.0]) is True
    relaxed = apply_under_relaxation({"fuel.uo2": 800.0}, {"fuel.uo2": 900.0}, 0.5)
    assert relaxed["fuel.uo2"] == 850.0


def test_picard_coupling_converges_with_mocked_openmc(tmp_path: Path) -> None:
    xml_path = _write_cross_sections(tmp_path / "xs" / "cross_sections.xml", wmp=False)
    config = _picard_config(tmp_path, xml_path, gravity=(1.0, 0.0, 0.0))
    result = run_picard_coupling(config)
    assert result.converged is True
    assert result.iterations >= 3
    assert result.gravity_direction == (1.0, 0.0, 0.0)
    assert result.th_summary is not None
    assert result.th_summary["provenance"]["gravity_direction"] == [1.0, 0.0, 0.0]
    history = result.history
    assert history[0]["keff"] == pytest.approx(1.01)
    assert history[-1]["max_fuel_temperature_K"] is not None
    assert result.coupling_summary["temperature_treatment"]["wmp_active"] is False
    assert result.coupling_summary["live_openmc_only"] is True
    child_ids = [row["child_run_id"] for row in history]
    assert child_ids[0].startswith("picard_case_picard_")
    assert (tmp_path / "jobs" / child_ids[0]).is_dir()


def test_picard_iteration_cap_marks_unverified(tmp_path: Path) -> None:
    xml_path = _write_cross_sections(tmp_path / "xs" / "cross_sections.xml", wmp=False)
    config = _picard_config(
        tmp_path,
        xml_path,
        power_scale_by_iteration=True,
        th_solver=_stub_th_solver,
    )
    config.run_id = "picard_cap"
    result = run_picard_coupling(config)
    criteria = load_picard_criteria()
    assert result.converged is False
    assert result.iterations == criteria.iteration_cap
    assert result.verified is False
    assert "iteration cap" in result.verified_reason
    assert "Unverified" in result.verified_reason


def test_coupled_runner_writes_history_and_schema(tmp_path: Path) -> None:
    xml_path = _write_cross_sections(tmp_path / "xs" / "cross_sections.xml", wmp=False)
    config = _picard_config(tmp_path, xml_path, th_solver=_stub_th_solver)
    config.run_id = "picard_run"
    run = run_coupled_picard(config)
    assert run.status == "completed"
    summary = json.loads((run.job_dir / "result_summary.json").read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(summary)
    plot = json.loads((run.job_dir / "coupling_iteration_history.json").read_text(encoding="utf-8"))
    assert plot["series"]["keff"]
    assert plot["series"]["max_fuel_temperature_K"]
    assert "max_relative_pin_zone_power_change" in plot["series"]
    events = [
        json.loads(line)
        for line in (run.job_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    types = [ev["event_type"] for ev in events]
    assert types[0] == "stage_start"
    assert types[-1] == "complete"


def test_coupled_runner_pause_cancel_and_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xml_path = _write_cross_sections(tmp_path / "xs" / "cross_sections.xml", wmp=False)
    config = _picard_config(tmp_path, xml_path, th_solver=_stub_th_solver)
    config.run_id = "picard_pause"
    job_dir = tmp_path / "jobs" / "picard_pause"
    job_dir.mkdir(parents=True)
    (job_dir / ".pause_request").write_text("pause\n", encoding="utf-8")
    paused = run_coupled_picard(config)
    assert paused.status == "paused"
    summary = json.loads((job_dir / "result_summary.json").read_text(encoding="utf-8"))
    assert summary["status"] == "paused"
    assert summary["verified"]["value"] is False

    config_cancel = _picard_config(tmp_path, xml_path, th_solver=_stub_th_solver)
    config_cancel.run_id = "picard_cancel"
    cancel_dir = tmp_path / "jobs" / "picard_cancel"
    cancel_dir.mkdir(parents=True)
    (cancel_dir / ".cancel_request").write_text("cancel\n", encoding="utf-8")
    cancelled = run_coupled_picard(config_cancel)
    assert cancelled.status == "cancelled"

    def _boom(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("solver crash")

    monkeypatch.setattr("physics.worker.coupling_runner.run_picard_coupling", _boom)
    config_fail = _picard_config(tmp_path, xml_path, th_solver=_stub_th_solver)
    config_fail.run_id = "picard_fail"
    failed = run_coupled_picard(config_fail)
    assert failed.status == "failed"
    assert failed.failure_reason is not None
    assert "interrupted" in failed.failure_reason


def test_t09_unvalidated_flag_propagates_to_coupled_result(tmp_path: Path) -> None:
    xml_path = _write_cross_sections(tmp_path / "xs" / "cross_sections.xml", wmp=False)
    inputs = _water_inputs(flow_mode="natural", total_mass_flow_kg_s=None)
    config = _picard_config(
        tmp_path, xml_path, th_inputs=inputs, th_solver=_stub_th_solver
    )
    config.run_id = "picard_t09"
    result = run_picard_coupling(config)
    assert result.th_summary is not None
    assert result.th_summary["unvalidated_loop_solver"] is True
    assert result.usable_for_final_margins is False
    assert result.coupling_summary["th_flags"]["unvalidated_loop_solver"] is True
    assert "unvalidated loop solver" in result.coupling_summary["margin_usability_reasons"]


@pytest.mark.skipif(
    not os.environ.get("OPENMC_CROSS_SECTIONS"),
    reason="live OpenMC verification requires OPENMC_CROSS_SECTIONS",
)
def _two_pin_geometry() -> openmc.Geometry:
    register_builtin_archetypes()
    design = _two_pin_square_design()
    materials = {
        "fuel.uo2": openmc.Material(name="fuel.uo2"),
        "clad.zircaloy_4": openmc.Material(name="clad.zircaloy_4"),
        "coolant.h2o": openmc.Material(name="coolant.h2o"),
        "coolant.helium": openmc.Material(name="coolant.helium"),
    }
    subparts = SubPartLibrary.from_design_dict(
        {"hierarchy": {"sub_parts": design["sub_parts"]}}
    )
    arch = DEFAULT_REGISTRY.get(design["archetype"])
    config = dict(design["archetype_config"])
    config["boundary_type"] = "vacuum"
    return arch.build_openmc_geometry(config, subparts, materials)


def _channel_temperatures_from_stub(mesh, th_result) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for rec in th_result.channels:
        fuel = [float(c["T_fuel_K"]) for c in rec.cells]
        clad = [float(c["T_clad_outer_K"]) for c in rec.cells]
        cool = [float(c["T_coolant_K"]) for c in rec.cells]
        out[rec.channel_id] = {
            "fuel": sum(fuel) / len(fuel),
            "clad": sum(clad) / len(clad),
            "coolant": sum(cool) / len(cool),
        }
    del mesh
    return out


def test_distributed_cell_temperatures_follow_instance_path_order() -> None:
    design = _two_pin_square_design()
    mesh = build_th_mesh(design, axial_zones=2)
    power = _power_field(mesh, {c.channel_id: 20.0e3 for c in mesh.columns})
    th_result = _stub_th_solver(mesh, power, _water_inputs())
    # Distinct pin temperatures so instance order is observable.
    columns = list(mesh.columns)
    assert len(columns) == 2
    for rec in th_result.channels:
        scale = 1.0 if rec.channel_id == columns[0].channel_id else 1.2
        for cell in rec.cells:
            cell["T_fuel_K"] = 800.0 * scale
            cell["T_clad_outer_K"] = 600.0 * scale
            cell["T_coolant_K"] = 560.0 * scale
    treatment = {
        "settings_temperature": {"range": (250.0, 2500.0)},
        "temperature_range_K": (250.0, 2500.0),
    }
    mapped = map_th_temperatures_to_materials(
        design=design,
        mesh=mesh,
        th_result=th_result,
        treatment=treatment,
        pressure_MPa=15.5,
    )
    payload = build_distributed_feedback_payload(
        design=design,
        mesh=mesh,
        th_result=th_result,
        pressure_MPa=15.5,
        material_fallback=mapped,
    )
    geometry = _two_pin_geometry()
    report = apply_distributed_cell_feedback(geometry, payload)
    assert report["per_instance_temperature"] is True
    assert report["per_instance_density"] is True
    assert report["feedback_spatial_resolution"] == (
        "per_instance_radial; axial_limited_to_existing_cell_discretization"
    )

    geometry.determine_paths()
    cells = geometry.get_all_cells()
    lattices = geometry.get_all_lattices()
    expected = _channel_temperatures_from_stub(mesh, th_result)
    fuel_cells = [
        cell
        for cell in cells.values()
        if isinstance(cell.fill, openmc.Material) and cell.fill.name == "fuel.uo2"
    ]
    assert fuel_cells
    fuel = fuel_cells[0]
    assert fuel.num_instances == 2
    assert isinstance(fuel.temperature, list)
    assert len(fuel.temperature) == fuel.num_instances
    assert isinstance(fuel.density, list)
    assert len(fuel.density) == fuel.num_instances

    columns_by_xy = {(round(c.x_cm, 4), round(c.y_cm, 4)): c.channel_id for c in mesh.columns}
    observed_order: list[str] = []
    for inst in range(fuel.num_instances):
        x_cm, y_cm = _resolve_instance_xy_cm(fuel.paths[inst], cells, lattices)
        channel_id = None
        for (cx, cy), cid in columns_by_xy.items():
            if abs(cx - x_cm) <= 1.0e-4 and abs(cy - y_cm) <= 1.0e-4:
                channel_id = cid
                break
        assert channel_id is not None
        observed_order.append(channel_id)
        assert fuel.temperature[inst] == pytest.approx(expected[channel_id]["fuel"])
    assert observed_order[0] != observed_order[1]
    assert fuel.temperature[0] != pytest.approx(fuel.temperature[1])

    # The assigned list must follow cell.paths order, not a sorted channel order.
    path_channel_ids = []
    for inst in range(fuel.num_instances):
        x_cm, y_cm = _resolve_instance_xy_cm(fuel.paths[inst], cells, lattices)
        match = min(
            mesh.columns,
            key=lambda col: (col.x_cm - x_cm) ** 2 + (col.y_cm - y_cm) ** 2,
        )
        path_channel_ids.append(match.channel_id)
    assert path_channel_ids == observed_order


@pytest.mark.skipif(
    not os.environ.get("OPENMC_CROSS_SECTIONS"),
    reason="live OpenMC verification requires OPENMC_CROSS_SECTIONS",
)
def test_live_openmc_picard_coupling_small(tmp_path: Path) -> None:
    xs = Path(os.environ["OPENMC_CROSS_SECTIONS"])
    if not xs.is_file():
        pytest.skip("OPENMC_CROSS_SECTIONS is set but the file is missing")
    # Two-pin vacuum cores leak with 40 particles (no fission sites); M3-T07 live runs use
    # AP1000-scale lattices with 50+ particles — here 300 particles banks sites reliably.
    design = _two_pin_square_design()
    config = PicardConfig(
        design_snapshot=design,
        jobs_root=tmp_path / "jobs",
        run_id="picard_live",
        eigenvalue=EigenvalueRunConfig(
            batches=6,
            inactive=2,
            particles=300,
            seed=7,
            accuracy_tier="screening",
            threads=2,
            thermal_power_W=40.0e3,
            timeout_s=180.0,
        ),
        th_inputs=_water_inputs(),
        thermal_power_W=40.0e3,
        axial_zones=2,
        skip_prerun_gate=True,
    )
    result = run_picard_coupling(config)
    assert result.history
    assert result.coupling_summary["temperature_treatment"]["temperature_method"] == "interpolation"
    assert result.coupling_summary["live_openmc_only"] is True
    if not result.converged:
        assert result.verified is False
        assert "iteration cap" in result.verified_reason
    last_child = result.history[-1]["child_run_id"]
    xml_dir = tmp_path / "jobs" / last_child / "openmc_xml"
    materials = openmc.Materials.from_xml(str(xml_dir / "materials.xml"))
    geometry = openmc.Geometry.from_xml(path=str(xml_dir / "geometry.xml"), materials=materials)
    geometry.determine_paths()
    distributed = [
        cell
        for cell in geometry.get_all_cells().values()
        if cell.fill_type in ("material", "distribmat") and int(cell.num_instances) > 1
    ]
    assert distributed
    checked = False
    for cell in distributed:
        if cell.temperature is None:
            continue
        assert isinstance(cell.temperature, list)
        assert len(cell.temperature) == int(cell.num_instances)
        checked = True
        break
    assert checked
    assert result.coupling_summary.get("feedback_spatial_resolution")
