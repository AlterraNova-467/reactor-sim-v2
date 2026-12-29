"""Iterative OpenMC <-> 3D TH Picard coupling (M4-T14).

Each iteration runs OpenMC through SerialJobQueue, maps power with M4-T03,
runs the M4-T13 3D TH solver, and updates material temperatures and densities.
Live OpenMC only: no precomputed physics tables.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from physics.coupling.criteria import (
    epsilon_P_from_power,
    evaluate_picard_convergence,
    load_picard_criteria,
    max_abs_temperature_change,
    max_relative_pin_zone_power_change,
)
from physics.coupling.distributed import (
    apply_under_relaxation_to_payload,
    build_distributed_feedback_payload,
)
from physics.coupling.feedback import (
    apply_under_relaxation,
    detect_sign_flip_oscillation,
    map_th_temperatures_to_materials,
    select_under_relaxation_omega,
)
from physics.coupling.temperature import resolve_temperature_treatment
from physics.neutronics.library import DEFAULT_MANIFEST_PATH, select_nuclear_data_library
from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.neutronics.tallies import TallyConfig
from physics.thermal_hydraulics.mesh import build_th_mesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField, map_power
from physics.thermal_hydraulics.solver import THSolveInputs, solve_full_core_th
from physics.worker.queue import QueuedRunSpec, SerialJobQueue

PA_PER_MPA = 1.0e6


class PicardError(ValueError):
    """Raised when a coupled run cannot start without inventing inputs."""


class PicardCancelled(Exception):
    """Raised when a coupled run is cancelled."""


class PicardPaused(Exception):
    """Raised when a coupled run pauses at an iteration checkpoint."""

    def __init__(self, completed_iterations: int, total_iterations: int, state: dict[str, Any]):
        super().__init__(
            f"Picard coupling paused after {completed_iterations}/{total_iterations} iterations"
        )
        self.completed_iterations = completed_iterations
        self.total_iterations = total_iterations
        self.state = dict(state)


@dataclass
class PicardConfig:
    design_snapshot: dict[str, Any]
    jobs_root: Path
    run_id: str
    eigenvalue: EigenvalueRunConfig
    th_inputs: THSolveInputs
    thermal_power_W: float
    axial_zones: int | None = None
    library_name: str | None = None
    skip_prerun_gate: bool = False
    mesh_builder: Callable[..., Any] = field(default=build_th_mesh)
    openmc_runner: Callable[..., Any] = field(default=run_openmc_eigenvalue)
    power_mapper: Callable[..., MappedPowerField] = field(default=map_power)
    th_solver: Callable[..., Any] = field(default=solve_full_core_th)
    library_selector: Callable[..., Any] = field(default=select_nuclear_data_library)
    manifest_path: Path = DEFAULT_MANIFEST_PATH


@dataclass
class PicardResult:
    run_id: str
    status: str
    converged: bool
    verified: bool
    verified_reason: str
    iterations: int
    history: list[dict[str, Any]]
    coupling_summary: dict[str, Any]
    th_summary: dict[str, Any] | None
    keff: dict[str, float] | None
    usable_for_final_margins: bool
    gravity_direction: tuple[float, float, float]


def _require_thermal_power(config: PicardConfig) -> float:
    power = config.thermal_power_W
    if power is None or float(power) <= 0.0:
        raise PicardError("thermal_power_W must be declared and positive")
    if config.eigenvalue.thermal_power_W is None:
        raise PicardError("EigenvalueRunConfig.thermal_power_W must be declared")
    if float(config.eigenvalue.thermal_power_W) != float(power):
        raise PicardError("thermal_power_W must match EigenvalueRunConfig.thermal_power_W")
    return float(power)


def _history_row(
    *,
    iteration: int,
    keff: float,
    keff_std: float,
    max_fuel_T: float | None,
    max_power_change: float | None,
    extras: Mapping[str, Any],
) -> dict[str, Any]:
    row = {
        "iteration": iteration,
        "keff": keff,
        "keff_std_dev": keff_std,
        "max_fuel_temperature_K": max_fuel_T,
        "max_relative_pin_zone_power_change": max_power_change,
    }
    row.update(dict(extras))
    return row


def run_picard_coupling(
    config: PicardConfig,
    *,
    resume_state: Mapping[str, Any] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    pause_check: Callable[[], bool] | None = None,
    progress: Callable[[int, int, Mapping[str, Any]], None] | None = None,
) -> PicardResult:
    criteria = load_picard_criteria()
    thermal_power_W = _require_thermal_power(config)
    gravity = tuple(float(v) for v in config.th_inputs.gravity_direction)
    if len(gravity) != 3:
        raise PicardError("gravity_direction must be the M4-T13 3-component vector")

    library = config.library_selector(
        library_name=config.library_name or config.eigenvalue.library_name,
        manifest_path=config.manifest_path,
    )
    treatment = resolve_temperature_treatment(
        library_name=library.name,
        cross_sections_xml=library.cross_sections_xml,
    )

    mesh_kwargs: dict[str, Any] = {}
    if config.axial_zones is not None:
        mesh_kwargs["axial_zones"] = int(config.axial_zones)
    mesh = config.mesh_builder(config.design_snapshot, **mesh_kwargs)

    tally_config = config.eigenvalue.tally_config or TallyConfig(
        enable_tallies=True,
        thermal_power_W=thermal_power_W,
        axial_zones=mesh.axial_zone_count,
    )

    queue = SerialJobQueue(Path(config.jobs_root), max_restarts=0)
    history: list[dict[str, Any]] = []
    temperature_overrides: dict[str, float] | None = None
    distributed_feedback: dict[str, Any] | None = None
    previous_power: MappedPowerField | None = None
    previous_th_fields: dict[str, Any] | None = None
    start_iteration = 1
    last_th_summary: dict[str, Any] | None = None
    last_keff: dict[str, float] | None = None
    last_map: dict[str, Any] | None = None
    last_distributed_report: dict[str, Any] | None = None
    usable = True
    reasons: list[str] = []
    omega_log: list[dict[str, Any]] = []

    if resume_state:
        history = list(resume_state.get("history") or [])
        temperature_overrides = resume_state.get("temperature_overrides_K")
        distributed_feedback = resume_state.get("distributed_cell_feedback")
        start_iteration = int(resume_state.get("next_iteration") or (len(history) + 1))
        last_th_summary = resume_state.get("th_summary")
        last_keff = resume_state.get("keff")
        last_distributed_report = resume_state.get("distributed_cell_feedback_report")
        usable = bool(resume_state.get("usable_for_final_margins", True))
        reasons = list(resume_state.get("reasons") or [])
        omega_log = list(resume_state.get("omega_log") or [])

    parent_dir = Path(config.jobs_root) / config.run_id
    parent_dir.mkdir(parents=True, exist_ok=True)

    for iteration in range(start_iteration, criteria.iteration_cap + 1):
        if cancel_check is not None and cancel_check():
            raise PicardCancelled()
        if pause_check is not None and pause_check():
            raise PicardPaused(
                iteration - 1,
                criteria.iteration_cap,
                {
                    "history": history,
                    "temperature_overrides_K": temperature_overrides,
                    "distributed_cell_feedback": distributed_feedback,
                    "distributed_cell_feedback_report": last_distributed_report,
                    "next_iteration": iteration,
                    "th_summary": last_th_summary,
                    "keff": last_keff,
                    "usable_for_final_margins": usable,
                    "reasons": reasons,
                    "omega_log": omega_log,
                    "gravity_direction": list(gravity),
                },
            )

        child_id = f"{config.run_id}_picard_{iteration:02d}"
        child_settings = {
            "temperature_overrides_K": temperature_overrides,
            "distributed_cell_feedback": distributed_feedback,
            "iteration": iteration,
        }
        queue.enqueue(
            QueuedRunSpec(
                run_id=child_id,
                design_snapshot=config.design_snapshot,
                settings=child_settings,
                parent_job_id=None,
                label=f"picard-{iteration}",
                library_name=library.name,
            ),
            skip_prerun_gate=config.skip_prerun_gate,
        )

        captured: dict[str, Any] = {}
        pressure_overrides = None if last_map is None else last_map.get("pressure_overrides_MPa")
        current_iteration = iteration

        def _executor(
            folder: Any,
            spec: QueuedRunSpec,
            attempt: int,
            *,
            _captured: dict[str, Any] = captured,
            _pressure: dict[str, float] | None = pressure_overrides,
            _iteration: int = current_iteration,
        ) -> dict[str, Any]:
            del attempt
            run_cfg = EigenvalueRunConfig(
                batches=config.eigenvalue.batches,
                inactive=config.eigenvalue.inactive,
                particles=config.eigenvalue.particles,
                seed=config.eigenvalue.seed,
                library_name=library.name,
                accuracy_tier=config.eigenvalue.accuracy_tier,
                preset=config.eigenvalue.preset,
                threads=config.eigenvalue.threads,
                entropy_mesh_dimension=config.eigenvalue.entropy_mesh_dimension,
                keff_trigger_std_dev=config.eigenvalue.keff_trigger_std_dev,
                trigger_max_batches=config.eigenvalue.trigger_max_batches,
                trigger_batch_interval=config.eigenvalue.trigger_batch_interval,
                timeout_s=config.eigenvalue.timeout_s,
                openmc_exec=config.eigenvalue.openmc_exec,
                tally_config=tally_config,
                thermal_power_W=thermal_power_W,
                temperature_overrides_K=spec.settings.get("temperature_overrides_K"),
                distributed_cell_feedback=spec.settings.get("distributed_cell_feedback"),
                pressure_overrides_MPa=_pressure,
            )
            result = config.openmc_runner(
                spec.design_snapshot,
                Path(config.jobs_root),
                spec.run_id,
                run_cfg,
                existing_job_folder=folder,
            )
            _captured["eigenvalue"] = result
            if result.status != "completed":
                raise PicardError(
                    f"OpenMC Picard iteration {_iteration} ended with status {result.status}: "
                    f"{result.verified_reason}"
                )
            return {
                "keff_mean": result.keff_mean,
                "keff_std_dev": result.keff_std_dev,
                "statepoint_path": None
                if result.statepoint_path is None
                else str(result.statepoint_path),
            }

        record = queue.run_next(_executor)
        if record is None or record.state != "completed":
            raise PicardError(f"SerialJobQueue did not complete Picard child {child_id}")
        eigenvalue = captured["eigenvalue"]
        child_dir = Path(record.job_dir) if record.job_dir is not None else Path(config.jobs_root) / child_id
        tally_summary = json.loads((child_dir / "tally_summary.json").read_text(encoding="utf-8"))
        result_summary = json.loads((child_dir / "result_summary.json").read_text(encoding="utf-8"))
        child_prov_path = child_dir / "provenance.json"
        if child_prov_path.is_file():
            child_prov = json.loads(child_prov_path.read_text(encoding="utf-8"))
            if child_prov.get("distributed_cell_feedback") is not None:
                last_distributed_report = {
                    "feedback_spatial_resolution": child_prov.get("feedback_spatial_resolution"),
                    **dict(child_prov["distributed_cell_feedback"]),
                }
        power = config.power_mapper(
            mesh,
            tally_summary,
            statepoint_path=eigenvalue.statepoint_path,
            result_summary=result_summary,
        )
        # Gravity is passed through unchanged on the caller-supplied THSolveInputs.
        th_result = config.th_solver(mesh, power, config.th_inputs)
        last_th_summary = th_result.th_summary
        last_keff = {
            "mean": float(eigenvalue.keff_mean),
            "std_dev": float(eigenvalue.keff_std_dev),
            "six_sigma": float(eigenvalue.keff_six_sigma),
        }

        if th_result.th_summary.get("unvalidated_loop_solver"):
            usable = False
            reasons.append("unvalidated loop solver")
        if not th_result.usable_for_final_margins:
            usable = False
            reasons.extend(list(th_result.th_summary.get("margin_usability_reasons") or []))
        if not power.usable_for_final_margins:
            usable = False
            reasons.append(power.margin_usability_reason)

        pressure_MPa = float(config.th_inputs.inlet_pressure_Pa) / PA_PER_MPA
        mapped = map_th_temperatures_to_materials(
            design=config.design_snapshot,
            mesh=mesh,
            th_result=th_result,
            treatment=treatment,
            pressure_MPa=pressure_MPa,
        )
        last_map = mapped
        if not mapped["usable_for_final_margins"]:
            usable = False
            reasons.extend(mapped["reasons"])

        fuel_series = [
            float(row["max_fuel_temperature_K"])
            for row in history
            if row.get("max_fuel_temperature_K") is not None
        ]
        if mapped["max_fuel_temperature_K"] is not None:
            fuel_series.append(float(mapped["max_fuel_temperature_K"]))
        oscillating = detect_sign_flip_oscillation(fuel_series)
        omega_info = select_under_relaxation_omega(
            criteria=criteria,
            reactor_type=config.th_inputs.reactor_type,
            regimes_present=list(th_result.th_summary.get("regimes_present") or []),
            oscillating=oscillating,
        )
        omega_log.append({"iteration": iteration, **omega_info})
        relaxed_T = apply_under_relaxation(
            temperature_overrides,
            mapped["temperature_overrides_K"],
            float(omega_info["omega"]),
        )
        temperature_overrides = relaxed_T
        proposed_distributed = build_distributed_feedback_payload(
            design=config.design_snapshot,
            mesh=mesh,
            th_result=th_result,
            pressure_MPa=pressure_MPa,
            material_fallback=mapped,
            structure_temperature_K=config.th_inputs.structure_temperature_K,
        )
        distributed_feedback = apply_under_relaxation_to_payload(
            distributed_feedback,
            proposed_distributed,
            float(omega_info["omega"]),
        )

        power_change = None
        fuel_dT = None
        coolant_dT = None
        clad_dT = None
        fields = th_result.th_summary["temperature_fields"]
        if previous_power is not None:
            power_change = max_relative_pin_zone_power_change(power, previous_power)
        if previous_th_fields is not None:
            fuel_dT = max_abs_temperature_change(fields["fuel"], previous_th_fields["fuel"])
            coolant_dT = max_abs_temperature_change(
                fields["coolant"], previous_th_fields["coolant"]
            )
            clad_dT = max_abs_temperature_change(fields["clad"], previous_th_fields["clad"])

        eps = epsilon_P_from_power(power, criteria)
        if eps["insufficient_tally_precision"]:
            usable = False
            reasons.append("insufficient tally precision for Picard epsilon_P")

        row = _history_row(
            iteration=iteration,
            keff=float(eigenvalue.keff_mean),
            keff_std=float(eigenvalue.keff_std_dev),
            max_fuel_T=mapped["max_fuel_temperature_K"],
            max_power_change=power_change,
            extras={
                "max_abs_fuel_temperature_change_K": fuel_dT,
                "max_abs_coolant_temperature_change_K": coolant_dT,
                "max_abs_clad_temperature_change_K": clad_dT,
                "epsilon_P": eps["epsilon_P"],
                "median_sigma_P_rel": eps["median_sigma_P_rel"],
                "insufficient_tally_precision": eps["insufficient_tally_precision"],
                "omega": omega_info["omega"],
                "child_run_id": child_id,
                "queue_execution_order": queue.execution_order,
            },
        )
        history.append(row)
        previous_power = power
        previous_th_fields = fields

        if progress is not None:
            progress(iteration, criteria.iteration_cap, row)

        convergence = evaluate_picard_convergence(history, criteria, float(eps["epsilon_P"]))
        if convergence["converged"] and not eps["insufficient_tally_precision"]:
            reasons = list(dict.fromkeys(reasons))
            summary = _coupling_summary(
                config=config,
                criteria=criteria,
                treatment=treatment,
                history=history,
                converged=True,
                verified_reason="Picard coupling converged under the approved criteria",
                usable=usable,
                reasons=reasons,
                gravity=gravity,
                omega_log=omega_log,
                last_map=mapped,
                last_distributed_report=last_distributed_report,
                th_summary=last_th_summary,
                keff=last_keff,
            )
            return PicardResult(
                run_id=config.run_id,
                status="completed",
                converged=True,
                verified=bool(usable and eigenvalue.verified),
                verified_reason=summary["verified_reason"],
                iterations=iteration,
                history=history,
                coupling_summary=summary,
                th_summary=last_th_summary,
                keff=last_keff,
                usable_for_final_margins=usable,
                gravity_direction=(gravity[0], gravity[1], gravity[2]),
            )

    cap_reason = (
        f"Picard iteration cap {criteria.iteration_cap} reached without convergence; "
        "result is Unverified"
    )
    reasons = list(dict.fromkeys([*reasons, cap_reason]))
    summary = _coupling_summary(
        config=config,
        criteria=criteria,
        treatment=treatment,
        history=history,
        converged=False,
        verified_reason=cap_reason,
        usable=False,
        reasons=reasons,
        gravity=gravity,
        omega_log=omega_log,
        last_map=last_map,
        last_distributed_report=last_distributed_report,
        th_summary=last_th_summary,
        keff=last_keff,
    )
    return PicardResult(
        run_id=config.run_id,
        status="completed",
        converged=False,
        verified=False,
        verified_reason=cap_reason,
        iterations=criteria.iteration_cap,
        history=history,
        coupling_summary=summary,
        th_summary=last_th_summary,
        keff=last_keff,
        usable_for_final_margins=False,
        gravity_direction=(gravity[0], gravity[1], gravity[2]),
    )


def _coupling_summary(
    *,
    config: PicardConfig,
    criteria: Any,
    treatment: Mapping[str, Any],
    history: list[dict[str, Any]],
    converged: bool,
    verified_reason: str,
    usable: bool,
    reasons: list[str],
    gravity: tuple[float, ...],
    omega_log: list[dict[str, Any]],
    last_map: Mapping[str, Any] | None,
    last_distributed_report: Mapping[str, Any] | None,
    th_summary: Mapping[str, Any] | None,
    keff: Mapping[str, float] | None,
) -> dict[str, Any]:
    th_flags = {}
    if th_summary is not None:
        th_flags = {
            "usable_for_final_margins": th_summary.get("usable_for_final_margins"),
            "unvalidated_loop_solver": bool(th_summary.get("unvalidated_loop_solver")),
            "margin_usability_reasons": list(th_summary.get("margin_usability_reasons") or []),
        }
    payload = {
        "ticket": "M4-T14",
        "converged": converged,
        "verified_reason": verified_reason,
        "iteration_cap": criteria.iteration_cap,
        "iterations": len(history),
        "history": history,
        "usable_for_final_margins": usable,
        "margin_usability_reasons": reasons,
        "th_flags": th_flags,
        "gravity_direction": list(gravity),
        "criteria": {
            "epsilon_P_floor": criteria.epsilon_P_floor,
            "epsilon_P_sigma_multiplier": criteria.epsilon_P_sigma_multiplier,
            "epsilon_P_hard_ceiling": criteria.epsilon_P_hard_ceiling,
            "epsilon_T_fuel_K": criteria.epsilon_T_fuel_K,
            "epsilon_T_coolant_clad_K": criteria.epsilon_T_coolant_clad_K,
            "k_eff_sigma_multiplier": criteria.k_eff_sigma_multiplier,
            "k_eff_floor": criteria.k_eff_floor,
            "consecutive_iterations": criteria.consecutive_iterations,
            "iteration_cap": criteria.iteration_cap,
            "source": criteria.approval_record_path,
            "citation": criteria.source_citation,
        },
        "temperature_treatment": {
            "settings_temperature": {
                "method": treatment["settings_temperature"]["method"],
                "multipole": treatment["settings_temperature"]["multipole"],
                "range": list(treatment["settings_temperature"]["range"]),
            },
            "temperature_method": treatment["temperature_method"],
            "wmp_active": treatment["wmp_active"],
            "wmp_data_available": treatment["wmp_data_available"],
            "nuclear_data_library": treatment["nuclear_data_library"],
            "source": treatment["approval_record_path"],
        },
        "under_relaxation": omega_log,
        "material_update": None if last_map is None else {
            "temperature_overrides_K": last_map["temperature_overrides_K"],
            "densities": last_map["densities"],
            "mapping": last_map["mapping"],
            "mapping_note": last_map.get("mapping_note"),
            "role": "per_material_fallback_only",
        },
        "keff": None if keff is None else dict(keff),
        "accuracy_tier": config.eigenvalue.accuracy_tier,
        "live_openmc_only": True,
        "precomputed_tables": False,
    }
    if last_distributed_report is not None:
        payload["distributed_cell_feedback"] = dict(last_distributed_report)
        spatial = last_distributed_report.get("feedback_spatial_resolution")
        if spatial is not None:
            payload["feedback_spatial_resolution"] = spatial
    return payload
