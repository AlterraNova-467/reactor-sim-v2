"""OpenMC 0.16.0 full-core 3D eigenvalue runner (M3-T07).

Executes OpenMC via subprocess in the isolated WSL Python environment, emits
schema-valid live events to events.jsonl, supports Pause/Resume via OpenMC
statepoint checkpoints without losing results, cleanly terminates and discards
partial outputs on Cancel, holds a wake-lock for the duration of the run, and
writes schema-valid result_summary.json, tally_summary.json, and provenance.json.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

import openmc

from physics.geometry.control import ControlSystem
from physics.neutronics.accuracy_tier import (
    assert_result_has_accuracy_tier,
    resolve_accuracy_tier,
)
from physics.neutronics.entropy import (
    PROPOSED_SHANNON_ENTROPY_CRITERION,
    ShannonEntropyCriterion,
    evaluate_shannon_entropy_convergence,
)
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.model_builder import (
    MATERIALS_DIR,
    build_full_core_openmc_model,
)
from physics.neutronics.peaking import compute_peaking_and_hot_pin_profile
from physics.neutronics.tallies import TallyConfig, TallyMetadata, extract_tally_summary
from physics.neutronics.verification import (
    ONE_SIGMA_KEFF_THRESHOLD,
    PresetName,
    evaluate_verification,
)
from physics.worker.checkpoint import (
    discard_partial_outputs,
    read_checkpoint,
    write_checkpoint,
)
from physics.worker.events import EventWriter, utc_now_iso
from physics.worker.job_folder import (
    JOB_LAYOUT_VERSION,
    PROVENANCE_SCHEMA_VERSION,
    JobFolder,
    collect_hardware,
    collect_toolchain_versions,
)
from physics.worker.openmc_batch_line import (
    COMBINED_KEFF_ESTIMATOR,
    parse_openmc_eigenvalue_batch_line,
)

if TYPE_CHECKING:
    from physics.prerun import PreRunGateRegistry

AccuracyTier = Literal["screening", "verification"]
RunStatus = Literal["completed", "paused", "cancelled", "failed"]


class WakeLockGuard:
    """Context manager that holds a run wake-lock and guarantees release on exit."""

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.active: bool = False
        self.acquired_utc: str | None = None
        self.released_utc: str | None = None

    def __enter__(self) -> Self:
        self.active = True
        self.acquired_utc = utc_now_iso()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.active = False
        self.released_utc = utc_now_iso()


@dataclass(frozen=True)
class EigenvalueRunConfig:
    """Configuration for one OpenMC 0.16.0 eigenvalue calculation."""

    batches: int
    inactive: int
    particles: int
    seed: int = 1
    library_name: str | None = None
    accuracy_tier: AccuracyTier = "screening"
    preset: PresetName = "custom"
    threads: int | None = None
    entropy_mesh_dimension: tuple[int, int, int] = (10, 10, 10)
    keff_trigger_std_dev: float | None = None
    trigger_max_batches: int | None = None
    trigger_batch_interval: int = 5
    # Wall-clock limit in seconds for the OpenMC process; None disables the timeout.
    # Calibrated Standard and High verification presets resolve to None (M3-T23).
    timeout_s: float | None = 600.0
    openmc_exec: str | None = None
    tally_config: TallyConfig | None = None
    thermal_power_W: float | None = None
    temperature_overrides_K: dict[str, float] | None = None
    distributed_cell_feedback: dict[str, Any] | None = None
    pressure_overrides_MPa: dict[str, float] | None = None
    density_scale_overrides: dict[str, float] | None = None
    void_material_ids: tuple[str, ...] | None = None
    void_radial_layer_ids: tuple[str, ...] | None = None
    control_systems: tuple[ControlSystem, ...] | None = None
    soluble_boron_ppm: float | None = None
    soluble_boron_material_ids: tuple[str, ...] | None = None
    photon_transport: bool = False


@dataclass(frozen=True)
class EigenvalueRunResult:
    """Structured outcome of an OpenMC eigenvalue run."""

    run_id: str
    status: RunStatus
    job_dir: Path
    accuracy_tier: AccuracyTier
    verified: bool
    verified_reason: str
    wake_lock_released: bool
    completed_batches: int = 0
    total_batches: int = 0
    keff_mean: float | None = None
    keff_std_dev: float | None = None
    keff_six_sigma: float | None = None
    shannon_entropy: tuple[float, ...] = ()
    source_converged: bool | None = None
    unconverged_source: bool = False
    blocked_from_final_margins: bool = False
    max_batch_cap_reached: bool = False
    trigger_satisfied: bool = False
    failure_reason: str | None = None
    statepoint_path: Path | None = None


def resolve_openmc_executable(explicit: str | None = None) -> str:
    """Locate the OpenMC executable inside the active isolated Python environment."""
    if explicit:
        return explicit
    sibling = Path(sys.executable).resolve().parent / "openmc"
    if sibling.exists():
        return str(sibling)
    found = shutil.which("openmc")
    if found:
        return found
    raise FileNotFoundError("Could not locate 'openmc' executable in isolated environment")


def classify_openmc_failure(returncode: int, output_text: str) -> tuple[str, str]:
    """Classify OpenMC subprocess failures into a structured (code, primary_reason)."""
    lower = output_text.lower()
    if "too many particles have been lost" in lower or "maximum number of lost particles" in lower:
        return (
            "lost_particles",
            "OpenMC terminated due to excessive lost particles; inspect geometry overlaps in worker.log",
        )
    if (
        "cross_sections.xml" in lower
        or "could not find nuclide" in lower
        or "no cross_sections" in lower
        or ("hdf5" in lower and "unable to open" in lower)
    ):
        return (
            "nuclear_data_error",
            "OpenMC failed to load nuclear data cross sections; verify nuclear_data_manifest.json and worker.log",
        )
    if "overlapping" in lower or ("overlap" in lower and "cell" in lower):
        return (
            "geometry_overlap",
            "OpenMC detected a geometry cell overlap; inspect worker.log for cell coordinates",
        )
    if "timeout" in lower:
        return (
            "solver_timeout",
            "OpenMC exceeded the configured execution timeout",
        )
    if (
        "too few source sites satisfied the constraints" in lower
        or "minimum source rejection fraction" in lower
        or "exceeded maximum number of source rejections" in lower
    ):
        return (
            "source_rejection",
            ("OpenMC source initialization failed: the fraction of source samples landing in "
            "fissionable material inside the source box fell below settings "
            "source_rejection_fraction = 0.001 (production default set by the model builder). "
            "The core has an extremely low fissionable volume fraction in its source box, or the "
            "source box does not cover the fuel; inspect the source definition and worker.log"),
        )
    return (
        "openmc_nonzero_exit",
        f"OpenMC exited with non-zero status code {returncode}; inspect worker.log for details",
    )


def _find_latest_statepoint(xml_dir: Path) -> Path | None:
    candidates = sorted(
        xml_dir.glob("statepoint.*.h5"),
        key=lambda p: int(p.stem.split(".")[-1]) if p.stem.split(".")[-1].isdigit() else -1,
    )
    return candidates[-1] if candidates else None


def _discard_openmc_partial_files(job_dir: Path) -> None:
    discard_partial_outputs(job_dir)
    xml_dir = job_dir / "openmc_xml"
    if xml_dir.exists():
        for pattern in ("statepoint.*.h5", "summary.h5", "tallies.out"):
            for path in xml_dir.glob(pattern):
                path.unlink(missing_ok=True)


def _write_executed_provenance(
    job_folder: JobFolder,
    *,
    library_name: str,
    seed: int,
    batches: int,
    inactive_batches: int,
    particles: int,
) -> dict[str, Any]:
    """Write schema-compliant provenance.json (docs/schemas/provenance.schema.json)."""
    existing = json.loads(job_folder.provenance_path.read_text(encoding="utf-8"))
    prov: dict[str, Any] = {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "run_id": job_folder.run_id,
        "execution_state": "executed",
        "solver": "openmc",
        "version": str(openmc.__version__),
        "module_or_script": "physics.neutronics.runner",
        "library": library_name,
        "seed": int(seed),
        "batches": int(batches),
        "inactive_batches": int(inactive_batches),
        "particles": int(particles),
        "hardware": existing.get("hardware") or collect_hardware(),
        "input_design_sha256": str(existing["input_design_sha256"]),
        "created_utc": str(existing.get("created_utc") or utc_now_iso()),
        "toolchain_versions": existing.get("toolchain_versions") or collect_toolchain_versions(),
        "layout_version": JOB_LAYOUT_VERSION,
    }
    # Keep the source_rejection_fraction recorded by the model builder at XML export (M3-T23).
    if "source_rejection_fraction" in existing:
        prov["source_rejection_fraction"] = existing["source_rejection_fraction"]
    for key in (
        "temperature_method",
        "wmp_active",
        "wmp_data_available",
        "temperature_range_K",
        "feedback_spatial_resolution",
        "distributed_cell_feedback",
        "wmp_disabled_reason",
    ):
        if key in existing:
            prov[key] = existing[key]
    job_folder.provenance_path.write_text(json.dumps(prov, indent=2) + "\n", encoding="utf-8")
    return prov


def _build_embedded_provenance(prov: dict[str, Any]) -> dict[str, Any]:
    """Subset of provenance matching result_summary.schema.json#/properties/provenance."""
    return {
        "solver": prov["solver"],
        "version": prov["version"],
        "module_or_script": prov["module_or_script"],
        "library": prov["library"],
        "seed": prov["seed"],
        "batches": prov["batches"],
        "inactive_batches": prov["inactive_batches"],
        "particles": prov["particles"],
        "hardware": prov["hardware"],
    }


def _pause_requested(job_dir: Path) -> bool:
    return (job_dir / ".pause_request").exists()


def _checkpoint_statepoint_batches(
    *,
    run_batches: int,
    trigger_max_batches: int | None,
    keff_trigger_std_dev: float | None,
    pause_after_batch: int | None,
) -> list[int] | None:
    """Statepoint batches written so a cooperative pause can resume from the last completed batch.

    Trigger runs list every batch through trigger_max_batches so the stop batch is included.
    An explicit list that omitted the trigger stop batch previously suppressed the final
    statepoint (M3-T23).
    """
    if pause_after_batch is not None:
        return [int(pause_after_batch)]
    last = int(run_batches)
    if keff_trigger_std_dev is not None and trigger_max_batches is not None:
        last = max(last, int(trigger_max_batches))
    if last < 1:
        return None
    return list(range(1, last + 1))


def _write_settings_xml_statepoint_batches(settings_xml: Path, batches: list[int]) -> None:
    text = settings_xml.read_text(encoding="utf-8")
    text = re.sub(r"<state_point>.*?</state_point>", "", text, flags=re.DOTALL)
    unique = sorted({int(b) for b in batches if int(b) >= 1})
    if not unique:
        settings_xml.write_text(text, encoding="utf-8")
        return
    # OpenMC 0.16 writes one <batches> element with space-separated batch numbers.
    block = (
        "  <state_point>\n"
        + "    <batches>"
        + " ".join(str(b) for b in unique)
        + "</batches>\n"
        + "  </state_point>\n"
    )
    if "</settings>" not in text:
        raise ValueError(f"Could not find </settings> in {settings_xml}")
    settings_xml.write_text(text.replace("</settings>", block + "</settings>", 1), encoding="utf-8")


def _update_settings_xml_batches(settings_xml: Path, new_batches: int) -> None:
    text = settings_xml.read_text(encoding="utf-8")
    # Remove any prior intermediate <statepoint> block so OpenMC writes the final statepoint
    text = re.sub(r"<state_point>.*?</state_point>", "", text, flags=re.DOTALL)
    updated, count = re.subn(
        r"<batches>\s*\d+\s*</batches>",
        f"<batches>{int(new_batches)}</batches>",
        text,
        count=1,
    )
    if count != 1:
        raise ValueError(f"Could not update <batches> element in {settings_xml}")
    settings_xml.write_text(updated, encoding="utf-8")


def _extract_tallies_summary(sp: openmc.StatePoint, run_id: str) -> dict[str, Any]:
    tallies_out: dict[str, Any] = {}
    for tid, tally in sp.tallies.items():
        tallies_out[str(tid)] = {
            "name": str(tally.name or f"tally_{tid}"),
            "scores": [str(s) for s in tally.scores],
            "mean": [float(x) for x in tally.mean.ravel().tolist()],
            "std_dev": [float(x) for x in tally.std_dev.ravel().tolist()],
        }
    return {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "tallies": tallies_out,
    }




def run_openmc_eigenvalue(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    run_id: str,
    config: EigenvalueRunConfig,
    *,
    prerun_registry: PreRunGateRegistry | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    pause_after_batch: int | None = None,
    cancel_event: threading.Event | None = None,
    resume_from_checkpoint: bool = False,
    cross_sections_override: Path | None = None,
    materials_xml_transform: Callable[[Path], Any] | None = None,
    openmc_xml_dir_transform: Callable[[Path], Any] | None = None,
    entropy_criterion: ShannonEntropyCriterion = PROPOSED_SHANNON_ENTROPY_CRITERION,
    existing_job_folder: JobFolder | None = None,
) -> EigenvalueRunResult:
    """Run a full-core 3D OpenMC eigenvalue calculation with events, checkpointing, and cleanup."""
    jobs_root = Path(jobs_root)
    restart_file: Path | None = None
    target_batches = int(config.batches)
    run_batches = target_batches
    library_name_used: str = config.library_name or "ENDF/B-VIII.0"
    tally_metadata: TallyMetadata | None = None

    if resume_from_checkpoint:
        job_dir = jobs_root / run_id
        ckpt = read_checkpoint(job_dir)
        sp_rel = ckpt.state.get("statepoint_file")
        if not sp_rel:
            raise ValueError("Checkpoint is missing 'statepoint_file' for OpenMC resume")
        restart_file = (job_dir / str(sp_rel)).resolve()
        if not restart_file.exists():
            raise FileNotFoundError(f"Checkpoint statepoint not found: {restart_file}")
        job_folder = JobFolder(run_id=run_id, root=job_dir)
        xml_dir = job_folder.openmc_xml_dir
        library_name_used = str(ckpt.state.get("library_name") or library_name_used)
        _update_settings_xml_batches(xml_dir / "settings.xml", target_batches)
        resume_statepoints = _checkpoint_statepoint_batches(
            run_batches=target_batches,
            trigger_max_batches=config.trigger_max_batches,
            keff_trigger_std_dev=config.keff_trigger_std_dev,
            pause_after_batch=None,
        )
        if resume_statepoints:
            _write_settings_xml_statepoint_batches(xml_dir / "settings.xml", resume_statepoints)
        if job_folder.provenance_path.exists():
            _p0 = json.loads(job_folder.provenance_path.read_text(encoding="utf-8"))
            if isinstance(_p0.get("tally_metadata"), dict):
                tally_metadata = TallyMetadata.from_dict(_p0["tally_metadata"])
    else:
        # Deferred import: physics.prerun.registry loads physics.neutronics, and
        # physics.neutronics.__init__ loads this runner. A module-level import of
        # physics.prerun here closes that cycle in a fresh interpreter.
        from physics.prerun import PreRunBlockedError, run_prerun_gate

        report = run_prerun_gate(
            design_snapshot,
            registry=prerun_registry,
            library_name=config.library_name,
            manifest_path=manifest_path,
            materials_dir=materials_dir,
        )
        if report.run_blocked:
            raise PreRunBlockedError(report)

        if pause_after_batch is not None:
            if pause_after_batch < 1 or pause_after_batch >= target_batches:
                raise ValueError(
                    f"pause_after_batch must be in [1, {target_batches - 1}], got {pause_after_batch}"
                )
            run_batches = int(pause_after_batch)

        build_res = build_full_core_openmc_model(
            design_snapshot,
            jobs_root=jobs_root,
            run_id=run_id,
            library_name=config.library_name,
            manifest_path=manifest_path,
            materials_dir=materials_dir,
            batches=run_batches,
            inactive=config.inactive,
            particles=config.particles,
            seed=config.seed,
            entropy_mesh_dimension=config.entropy_mesh_dimension,
            statepoint_batches=_checkpoint_statepoint_batches(
                run_batches=run_batches,
                trigger_max_batches=config.trigger_max_batches,
                keff_trigger_std_dev=config.keff_trigger_std_dev,
                pause_after_batch=pause_after_batch,
            ),
            keff_trigger_std_dev=config.keff_trigger_std_dev,
            trigger_max_batches=config.trigger_max_batches,
            trigger_batch_interval=config.trigger_batch_interval,
            tally_config=config.tally_config,
            temperature_overrides_K=config.temperature_overrides_K,
            distributed_cell_feedback=config.distributed_cell_feedback,
            pressure_overrides_MPa=config.pressure_overrides_MPa,
            density_scale_overrides=config.density_scale_overrides,
            void_material_ids=config.void_material_ids,
            void_radial_layer_ids=config.void_radial_layer_ids,
            control_systems=config.control_systems,
            soluble_boron_ppm=config.soluble_boron_ppm,
            soluble_boron_material_ids=config.soluble_boron_material_ids,
            existing_job_folder=existing_job_folder,
            photon_transport=config.photon_transport,
        )
        job_folder = build_res.job_folder
        tally_metadata = build_res.tally_metadata
        xml_dir = build_res.openmc_xml_dir
        library_name_used = build_res.library.name
        # model_builder drops statepoint batches above settings.batches. Trigger runs
        # can continue to trigger_max_batches, so rewrite the OpenMC 0.16 list here.
        built_statepoints = _checkpoint_statepoint_batches(
            run_batches=run_batches,
            trigger_max_batches=config.trigger_max_batches,
            keff_trigger_std_dev=config.keff_trigger_std_dev,
            pause_after_batch=pause_after_batch,
        )
        if built_statepoints:
            _write_settings_xml_statepoint_batches(xml_dir / "settings.xml", built_statepoints)

        if cross_sections_override is not None:
            mat_xml = xml_dir / "materials.xml"
            mat_text = mat_xml.read_text(encoding="utf-8")
            mat_text = re.sub(
                r"<cross_sections>.*?</cross_sections>",
                f"<cross_sections>{cross_sections_override}</cross_sections>",
                mat_text,
            )
            mat_xml.write_text(mat_text, encoding="utf-8")

        if materials_xml_transform is not None:
            # Optional caller hook applied to the freshly exported materials.xml before OpenMC starts
            # (M3-T19 two-library nuclide availability reconciliation).
            materials_xml_transform(xml_dir / "materials.xml")

        if openmc_xml_dir_transform is not None:
            # Optional caller hook applied to the exported openmc_xml directory before OpenMC starts
            # (M3-T20 coupled neutron-photon shielding: photon transport and shielding dose tallies).
            openmc_xml_dir_transform(xml_dir)

    writer = EventWriter(job_folder.events_path, run_id, echo_stdout=False)
    openmc_exec = resolve_openmc_executable(config.openmc_exec)

    cmd: list[str] = [openmc_exec]
    if config.threads is not None and config.threads > 0:
        cmd.extend(["-s", str(int(config.threads))])
    if restart_file is not None:
        cmd.extend(["-r", str(restart_file)])

    env = dict(os.environ)
    if cross_sections_override is not None:
        env["OPENMC_CROSS_SECTIONS"] = str(cross_sections_override)

    wake_lock = WakeLockGuard(run_id)
    captured_lines: list[str] = []
    last_batch_seen = 0
    cancelled = False
    paused_by_request = False

    with wake_lock:
        writer.emit(
            "stage_start",
            stage="eigenvalue_resume" if resume_from_checkpoint else "eigenvalue",
            progress_pct=0.0,
            payload={
                "target_batches": target_batches,
                "run_batches": run_batches,
                "inactive_batches": int(config.inactive),
                "particles": int(config.particles),
                "seed": int(config.seed),
                "library": library_name_used,
                "resumed": resume_from_checkpoint,
                "wake_lock_active": wake_lock.active,
            },
        )

        if (cancel_event is not None and cancel_event.is_set()) or (job_folder.root / ".cancel_request").exists():
            _discard_openmc_partial_files(job_folder.root)
            writer.emit(
                "warning",
                stage="cancelled",
                progress_pct=0.0,
                payload={"reason": "cancelled_before_launch", "partial_outputs_discarded": True},
            )
            return EigenvalueRunResult(
                run_id=run_id,
                status="cancelled",
                job_dir=job_folder.root,
                accuracy_tier=config.accuracy_tier,
                verified=False,
                verified_reason="Run cancelled by user",
                wake_lock_released=True,
                completed_batches=0,
                total_batches=target_batches,
            )

        start_monotonic = time.monotonic()
        last_heartbeat = start_monotonic
        proc = subprocess.Popen(
            cmd,
            cwd=str(xml_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
        )

        try:
            with job_folder.worker_log_path.open("a", encoding="utf-8") as logf:
                logf.write(f"[{utc_now_iso()}] launching: {' '.join(cmd)}\n")
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    logf.write(raw_line)
                    logf.flush()
                    captured_lines.append(raw_line)

                    if (cancel_event is not None and cancel_event.is_set()) or (
                        job_folder.root / ".cancel_request"
                    ).exists():
                        cancelled = True
                        proc.terminate()
                        try:
                            proc.wait(timeout=5.0)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=5.0)
                        break

                    if _pause_requested(job_folder.root) and last_batch_seen >= 1:
                        paused_by_request = True
                        proc.terminate()
                        try:
                            proc.wait(timeout=5.0)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=5.0)
                        break

                    if config.timeout_s is not None and (time.monotonic() - start_monotonic) > config.timeout_s:
                        proc.terminate()
                        try:
                            proc.wait(timeout=5.0)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=5.0)
                        captured_lines.append("ERROR: solver timeout exceeded\n")
                        break

                    parsed_batch = parse_openmc_eigenvalue_batch_line(raw_line)
                    if parsed_batch is not None:
                        batch_num = int(parsed_batch["batch"])
                        last_batch_seen = batch_num
                        pct = min(100.0, round((batch_num / max(target_batches, 1)) * 100.0, 2))
                        batch_payload: dict[str, Any] = {
                            "batch": batch_num,
                            "total_batches": target_batches,
                            "k_generation": parsed_batch["k_generation"],
                            "k_generation_estimator": parsed_batch["k_generation_estimator"],
                            "keff_estimator": parsed_batch["keff_estimator"],
                        }
                        if "keff_mean" in parsed_batch and "keff_std_dev" in parsed_batch:
                            batch_payload["keff_mean"] = parsed_batch["keff_mean"]
                            batch_payload["keff_std_dev"] = parsed_batch["keff_std_dev"]
                        writer.emit(
                            "batch_update",
                            stage="eigenvalue",
                            progress_pct=pct,
                            payload=batch_payload,
                        )
                        if "shannon_entropy" in parsed_batch:
                            writer.emit(
                                "entropy_update",
                                stage="eigenvalue",
                                progress_pct=pct,
                                payload={
                                    "batch": batch_num,
                                    "shannon_entropy": parsed_batch["shannon_entropy"],
                                },
                            )

                    now_m = time.monotonic()
                    if (now_m - last_heartbeat) >= 2.0:
                        last_heartbeat = now_m
                        writer.emit(
                            "heartbeat",
                            stage="eigenvalue",
                            progress_pct=min(
                                100.0,
                                round((last_batch_seen / max(target_batches, 1)) * 100.0, 2),
                            ),
                            payload={
                                "elapsed_s": round(now_m - start_monotonic, 2),
                                "last_batch": last_batch_seen,
                            },
                        )

            returncode = proc.wait(timeout=15.0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5.0)

        if cancelled:
            _discard_openmc_partial_files(job_folder.root)
            writer.emit(
                "warning",
                stage="cancelled",
                progress_pct=0.0,
                payload={"reason": "cancelled_by_user", "partial_outputs_discarded": True},
            )
            return EigenvalueRunResult(
                run_id=run_id,
                status="cancelled",
                job_dir=job_folder.root,
                accuracy_tier=config.accuracy_tier,
                verified=False,
                verified_reason="Run cancelled by user",
                wake_lock_released=True,
                completed_batches=last_batch_seen,
                total_batches=target_batches,
            )

        if paused_by_request:
            pause_sp = _find_latest_statepoint(xml_dir)
            if pause_sp is None:
                reason = (
                    "Pause requested after batch "
                    f"{last_batch_seen} but no OpenMC statepoint was available to checkpoint"
                )
                writer.emit(
                    "error",
                    stage="eigenvalue_failed",
                    progress_pct=min(
                        100.0, round((last_batch_seen / max(target_batches, 1)) * 100.0, 2)
                    ),
                    payload={"error_code": "pause_missing_statepoint", "primary_failure_reason": reason},
                )
                failed_summary = {
                    "schema_version": "1.0.0",
                    "run_id": run_id,
                    "status": "failed",
                    "failure_reason": reason,
                    "verified": {"value": False, "reason": reason},
                    "accuracy_tier": config.accuracy_tier,
                }
                job_folder.result_summary_path.write_text(
                    json.dumps(failed_summary, indent=2) + "\n",
                    encoding="utf-8",
                )
                return EigenvalueRunResult(
                    run_id=run_id,
                    status="failed",
                    job_dir=job_folder.root,
                    accuracy_tier=config.accuracy_tier,
                    verified=False,
                    verified_reason=reason,
                    wake_lock_released=True,
                    completed_batches=last_batch_seen,
                    total_batches=target_batches,
                    failure_reason=reason,
                )
            completed_at_pause = last_batch_seen
            sp_batch = pause_sp.stem.split(".")[-1]
            if sp_batch.isdigit():
                completed_at_pause = int(sp_batch)
            checkpoint_total = int(target_batches)
            if config.trigger_max_batches is not None:
                checkpoint_total = max(checkpoint_total, int(config.trigger_max_batches))
            checkpoint_total = max(checkpoint_total, completed_at_pause)
            rel_sp = str(pause_sp.relative_to(job_folder.root))
            write_checkpoint(
                job_folder.root,
                run_id=run_id,
                stage="eigenvalue",
                completed_steps=completed_at_pause,
                total_steps=checkpoint_total,
                state={
                    "statepoint_file": rel_sp,
                    "completed_batches": completed_at_pause,
                    "target_batches": target_batches,
                    "inactive_batches": int(config.inactive),
                    "particles": int(config.particles),
                    "seed": int(config.seed),
                    "library_name": library_name_used,
                },
            )
            pct = round((completed_at_pause / max(checkpoint_total, 1)) * 100.0, 2)
            writer.emit(
                "checkpoint",
                stage="eigenvalue",
                progress_pct=pct,
                payload={
                    "completed_batches": completed_at_pause,
                    "target_batches": target_batches,
                    "statepoint_file": rel_sp,
                    "paused": True,
                },
            )
            paused_summary = {
                "schema_version": "1.0.0",
                "run_id": run_id,
                "status": "paused",
                "verified": {
                    "value": False,
                    "reason": (
                        f"Paused at batch {completed_at_pause} of {target_batches}; resume to complete"
                    ),
                },
                "accuracy_tier": config.accuracy_tier,
            }
            job_folder.result_summary_path.write_text(
                json.dumps(paused_summary, indent=2) + "\n",
                encoding="utf-8",
            )
            pause_flag = job_folder.root / ".pause_request"
            if pause_flag.exists():
                pause_flag.unlink()
            return EigenvalueRunResult(
                run_id=run_id,
                status="paused",
                job_dir=job_folder.root,
                accuracy_tier=config.accuracy_tier,
                verified=False,
                verified_reason=paused_summary["verified"]["reason"],
                wake_lock_released=True,
                completed_batches=completed_at_pause,
                total_batches=target_batches,
                statepoint_path=pause_sp,
            )

        output_text = "".join(captured_lines)
        if returncode != 0:
            err_code, primary_reason = classify_openmc_failure(returncode, output_text)
            writer.emit(
                "error",
                stage="eigenvalue_failed",
                progress_pct=min(100.0, round((last_batch_seen / max(target_batches, 1)) * 100.0, 2)),
                payload={
                    "error_code": err_code,
                    "primary_failure_reason": primary_reason,
                    "returncode": int(returncode),
                    "worker_log": str(job_folder.worker_log_path),
                },
            )
            failed_summary = {
                "schema_version": "1.0.0",
                "run_id": run_id,
                "status": "failed",
                "failure_reason": primary_reason,
                "verified": {
                    "value": False,
                    "reason": primary_reason,
                },
                "accuracy_tier": config.accuracy_tier,
            }
            job_folder.result_summary_path.write_text(
                json.dumps(failed_summary, indent=2) + "\n",
                encoding="utf-8",
            )
            return EigenvalueRunResult(
                run_id=run_id,
                status="failed",
                job_dir=job_folder.root,
                accuracy_tier=config.accuracy_tier,
                verified=False,
                verified_reason=primary_reason,
                wake_lock_released=True,
                completed_batches=last_batch_seen,
                total_batches=target_batches,
                failure_reason=primary_reason,
            )

        final_sp = _find_latest_statepoint(xml_dir)
        if final_sp is None:
            reason = "OpenMC exited 0 but produced no statepoint HDF5 file"
            writer.emit(
                "error",
                stage="eigenvalue_failed",
                progress_pct=0.0,
                payload={"error_code": "missing_statepoint", "primary_failure_reason": reason},
            )
            failed_summary = {
                "schema_version": "1.0.0",
                "run_id": run_id,
                "status": "failed",
                "failure_reason": reason,
                "verified": {"value": False, "reason": reason},
                "accuracy_tier": config.accuracy_tier,
            }
            job_folder.result_summary_path.write_text(
                json.dumps(failed_summary, indent=2) + "\n",
                encoding="utf-8",
            )
            return EigenvalueRunResult(
                run_id=run_id,
                status="failed",
                job_dir=job_folder.root,
                accuracy_tier=config.accuracy_tier,
                verified=False,
                verified_reason=reason,
                wake_lock_released=True,
                completed_batches=last_batch_seen,
                total_batches=target_batches,
                failure_reason=reason,
            )

        if pause_after_batch is not None and not resume_from_checkpoint:
            rel_sp = str(final_sp.relative_to(job_folder.root))
            write_checkpoint(
                job_folder.root,
                run_id=run_id,
                stage="eigenvalue",
                completed_steps=run_batches,
                total_steps=target_batches,
                state={
                    "statepoint_file": rel_sp,
                    "completed_batches": run_batches,
                    "target_batches": target_batches,
                    "inactive_batches": int(config.inactive),
                    "particles": int(config.particles),
                    "seed": int(config.seed),
                    "library_name": library_name_used,
                },
            )
            pct = round((run_batches / max(target_batches, 1)) * 100.0, 2)
            writer.emit(
                "checkpoint",
                stage="eigenvalue",
                progress_pct=pct,
                payload={
                    "completed_batches": run_batches,
                    "target_batches": target_batches,
                    "statepoint_file": rel_sp,
                    "paused": True,
                },
            )
            paused_summary = {
                "schema_version": "1.0.0",
                "run_id": run_id,
                "status": "paused",
                "verified": {
                    "value": False,
                    "reason": f"Paused at batch {run_batches} of {target_batches}; resume to complete",
                },
                "accuracy_tier": config.accuracy_tier,
            }
            job_folder.result_summary_path.write_text(
                json.dumps(paused_summary, indent=2) + "\n",
                encoding="utf-8",
            )
            return EigenvalueRunResult(
                run_id=run_id,
                status="paused",
                job_dir=job_folder.root,
                accuracy_tier=config.accuracy_tier,
                verified=False,
                verified_reason=paused_summary["verified"]["reason"],
                wake_lock_released=True,
                completed_batches=run_batches,
                total_batches=target_batches,
                statepoint_path=final_sp,
            )

        with openmc.StatePoint(str(final_sp)) as sp:
            keff_mean = float(sp.keff.nominal_value)
            keff_std = float(sp.keff.std_dev)
            keff_six_sigma = float(6.0 * keff_std)
            entropy_arr = [float(x) for x in sp.entropy.tolist()] if sp.entropy is not None else []
            completed_batches = int(sp.current_batch)
            tally_summary = extract_tally_summary(
                sp,
                run_id,
                tally_metadata,
                thermal_power_W=config.thermal_power_W,
            )

        entropy_assessment = evaluate_shannon_entropy_convergence(
            entropy_arr,
            int(config.inactive),
            criterion=entropy_criterion,
        )
        source_converged = entropy_assessment.source_converged
        (job_folder.root / "entropy_plot_data.json").write_text(
            json.dumps(entropy_assessment.to_plot_data(), indent=2) + "\n",
            encoding="utf-8",
        )
        if entropy_assessment.unconverged_source:
            writer.emit(
                "warning",
                stage="entropy_convergence",
                progress_pct=100.0,
                payload={
                    "warning_code": "unconverged_source",
                    "blocked_from_final_margins": True,
                    "criterion_id": entropy_assessment.criterion_id,
                    "reason": entropy_assessment.reason,
                },
            )

        trigger_active = config.keff_trigger_std_dev is not None
        verification = evaluate_verification(
            keff_mean=keff_mean,
            keff_std_dev=keff_std,
            source_converged=source_converged,
            source_reason=entropy_assessment.reason,
            completed_batches=completed_batches,
            requested_tier=config.accuracy_tier,
            preset=config.preset,
            trigger_active=trigger_active,
            trigger_threshold=(
                float(config.keff_trigger_std_dev)
                if config.keff_trigger_std_dev is not None
                else ONE_SIGMA_KEFF_THRESHOLD
            ),
            trigger_max_batches=config.trigger_max_batches,
        )
        verified_val = verification.verified
        verified_reason = verification.reason
        tier_assessment = resolve_accuracy_tier(
            preset=config.preset,
            verified=verified_val,
            source_converged=source_converged,
            keff_six_sigma=keff_six_sigma,
        )
        effective_tier = tier_assessment.accuracy_tier
        if verification.max_batch_cap_reached:
            writer.emit(
                "warning",
                stage="six_sigma_trigger",
                progress_pct=100.0,
                payload={
                    "warning_code": "max_batch_cap_reached",
                    "completed_batches": completed_batches,
                    "trigger_max_batches": int(config.trigger_max_batches or completed_batches),
                    "keff_six_sigma": keff_six_sigma,
                    "reason": verified_reason,
                },
            )

        prov = _write_executed_provenance(
            job_folder,
            library_name=library_name_used,
            seed=config.seed,
            batches=completed_batches,
            inactive_batches=config.inactive,
            particles=config.particles,
        )

        tally_summary["accuracy_tier"] = effective_tier
        tally_summary["verified"] = verified_val
        peaking_summary_for_result: dict[str, Any] | None = None
        if (
            "assembly_fission_power" in tally_summary
            and "axial_power_profile" in tally_summary
            and "mesh_3d_flux_heating" in tally_summary
        ):
            peaking_payload = compute_peaking_and_hot_pin_profile(
                tally_summary,
                verified=verified_val,
                source_converged=source_converged,
            )
            peaking_summary_for_result = peaking_payload.pop("result_summary_peaking_factors")
            tally_summary["peaking_and_hot_pin"] = peaking_payload

        result_summary: dict[str, Any] = {
            "schema_version": "1.0.0",
            "run_id": run_id,
            "status": "completed",
            "verified": {
                "value": verified_val,
                "reason": verified_reason,
            },
            "accuracy_tier": effective_tier,
            "keff": {
                "mean": keff_mean,
                "std_dev": keff_std,
                "six_sigma": keff_six_sigma,
            },
            "shannon_entropy": {
                "per_batch": entropy_arr,
                "source_converged": source_converged,
            },
            "provenance": _build_embedded_provenance(prov),
        }
        if peaking_summary_for_result is not None:
            result_summary["peaking_factors"] = peaking_summary_for_result
        assert_result_has_accuracy_tier(result_summary)
        assert_result_has_accuracy_tier(tally_summary)
        job_folder.result_summary_path.write_text(
            json.dumps(result_summary, indent=2) + "\n",
            encoding="utf-8",
        )
        job_folder.tally_summary_path.write_text(
            json.dumps(tally_summary, indent=2) + "\n",
            encoding="utf-8",
        )

        writer.emit(
            "complete",
            stage="eigenvalue",
            progress_pct=100.0,
            payload={
                "completed_batches": completed_batches,
                "keff_mean": keff_mean,
                "keff_std_dev": keff_std,
                "keff_six_sigma": keff_six_sigma,
                "keff_estimator": COMBINED_KEFF_ESTIMATOR,
                "verified": verified_val,
                "accuracy_tier": effective_tier,
            },
        )

    return EigenvalueRunResult(
        run_id=run_id,
        status="completed",
        job_dir=job_folder.root,
        accuracy_tier=effective_tier,
        verified=verified_val,
        verified_reason=verified_reason,
        wake_lock_released=not wake_lock.active and wake_lock.released_utc is not None,
        completed_batches=completed_batches,
        total_batches=target_batches,
        keff_mean=keff_mean,
        keff_std_dev=keff_std,
        keff_six_sigma=keff_six_sigma,
        shannon_entropy=tuple(entropy_arr),
        source_converged=source_converged,
        unconverged_source=entropy_assessment.unconverged_source,
        blocked_from_final_margins=entropy_assessment.blocked_from_final_margins,
        max_batch_cap_reached=verification.max_batch_cap_reached,
        trigger_satisfied=verification.trigger_satisfied,
        statepoint_path=final_sp,
    )
