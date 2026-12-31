"""Worker entry for a full-core OpenMC eigenvalue run (M5-T44).

Reads the immutable input_design.json snapshot already written into the job
folder, maps Run Quality onto the calibrated preset registry, and calls
run_openmc_eigenvalue. Pre-run blocks become a failed run with findings.
Paused runs stay paused.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from physics.worker.checkpoint import read_checkpoint
from physics.worker.events import EventWriter, utc_now_iso
from physics.worker.job_folder import JobFolder

QUALITY_NAMES: frozenset[str] = frozenset({"quick", "standard", "high", "custom"})
RUN_CONFIG_FILENAME = "run_config.json"

EigenvalueRunner = Callable[..., Any]


class EigenvalueWorkerError(ValueError):
    """Raised when the worker cannot start an eigenvalue run from the job folder."""


@dataclass
class ResolvedRunConfig:
    """Worker-side run budget after quality mapping. Converted to EigenvalueRunConfig for OpenMC."""

    batches: int
    inactive: int
    particles: int
    seed: int = 1
    library_name: str | None = None
    accuracy_tier: str = "screening"
    preset: str = "custom"
    threads: int | None = None
    keff_trigger_std_dev: float | None = None
    trigger_max_batches: int | None = None
    timeout_s: float | None = 600.0


def _require_int(name: str, value: Any, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise EigenvalueWorkerError(f"{name} must be an integer, got {value!r}")
    if value < minimum:
        raise EigenvalueWorkerError(f"{name} must be >= {minimum}, got {value}")
    return value


def load_design_snapshot(job_dir: Path) -> dict[str, Any]:
    path = job_dir / "input_design.json"
    if not path.is_file():
        raise EigenvalueWorkerError(f"input_design.json is missing from job folder {job_dir}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise EigenvalueWorkerError("input_design.json must contain a JSON object")
    nested = payload.get("design")
    if isinstance(nested, dict) and "archetype" not in payload and "hierarchy" not in payload:
        return nested
    return payload


def write_run_config_record(job_dir: Path, record: dict[str, Any]) -> Path:
    path = job_dir / RUN_CONFIG_FILENAME
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return path


def load_run_config_record(job_dir: Path) -> dict[str, Any] | None:
    path = job_dir / RUN_CONFIG_FILENAME
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise EigenvalueWorkerError(f"{RUN_CONFIG_FILENAME} must contain a JSON object")
    return payload


def resolve_quality_config(
    quality: str,
    *,
    particles: int | None = None,
    inactive: int | None = None,
    batches: int | None = None,
    seed: int | None = None,
    threads: int | None = None,
) -> tuple[str, Any]:
    """Map Run Quality to the existing calibrated preset registry. Never invents budgets."""
    if quality not in QUALITY_NAMES:
        raise EigenvalueWorkerError(
            f"quality must be one of {sorted(QUALITY_NAMES)}, got {quality!r}"
        )
    preset = quality
    if preset == "custom":
        if particles is None or inactive is None or batches is None:
            raise EigenvalueWorkerError(
                "custom quality requires user-entered particles, inactive, and batches"
            )
        particles_i = _require_int("particles", particles, minimum=1)
        inactive_i = _require_int("inactive", inactive, minimum=0)
        batches_i = _require_int("batches", batches, minimum=1)
        if batches_i <= inactive_i:
            raise EigenvalueWorkerError(
                f"batches ({batches_i}) must be greater than inactive ({inactive_i})"
            )
        seed_i = 1 if seed is None else _require_int("seed", seed, minimum=0)
        try:
            from physics.neutronics.presets import CustomRunInput, resolve_run_config
        except ImportError:
            return preset, ResolvedRunConfig(
                batches=batches_i,
                inactive=inactive_i,
                particles=particles_i,
                seed=seed_i,
                preset="custom",
                threads=threads,
            )
        custom = CustomRunInput(
            particles=particles_i,
            inactive_batches=inactive_i,
            active_batches=batches_i - inactive_i,
            seed=seed_i,
            threads=threads,
        )
        return preset, resolve_run_config("custom", custom_input=custom, threads=threads)

    if any(v is not None for v in (particles, inactive, batches)):
        raise EigenvalueWorkerError(
            "particles, inactive, and batches are accepted only when quality is custom"
        )
    seed_i = 1 if seed is None else _require_int("seed", seed, minimum=0)
    from physics.neutronics.presets import resolve_run_config

    return preset, resolve_run_config(preset, seed=seed_i, threads=threads)


def _finding_payload(finding: Any) -> dict[str, Any]:
    payload = {
        "rule_id": finding.rule_id,
        "code": finding.code,
        "severity": finding.severity,
        "message": finding.message,
        "location": finding.location,
    }
    if finding.suggested_fix:
        payload["suggested_fix"] = finding.suggested_fix
    if finding.source_basis:
        payload["source_basis"] = finding.source_basis
    return payload


def _write_failed_summary(
    folder: JobFolder,
    *,
    reason: str,
    accuracy_tier: str,
    findings: list[dict[str, Any]] | None = None,
) -> None:
    summary: dict[str, Any] = {
        "schema_version": "1.0.0",
        "run_id": folder.run_id,
        "status": "failed",
        "failure_reason": reason,
        "verified": {"value": False, "reason": reason},
        "accuracy_tier": accuracy_tier,
    }
    folder.result_summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if findings:
        findings_path = folder.root / "prerun_findings.json"
        findings_path.write_text(json.dumps(findings, indent=2) + "\n", encoding="utf-8")


def _config_from_checkpoint(job_dir: Path, threads: int | None) -> Any:
    from physics.neutronics.runner import EigenvalueRunConfig

    ckpt = read_checkpoint(job_dir)
    state = ckpt.state
    particles = state.get("particles")
    inactive = state.get("inactive_batches")
    batches = state.get("target_batches")
    seed = state.get("seed")
    if particles is None or inactive is None or batches is None or seed is None:
        stored = load_run_config_record(job_dir)
        if stored is None:
            raise EigenvalueWorkerError(
                "resume checkpoint is missing particles/inactive/batches/seed and run_config.json is absent"
            )
        quality = str(stored.get("quality") or "")
        _, cfg = resolve_quality_config(
            quality,
            particles=stored.get("particles"),
            inactive=stored.get("inactive"),
            batches=stored.get("batches"),
            seed=stored.get("seed"),
            threads=threads,
        )
        return cfg
    return EigenvalueRunConfig(
        batches=int(batches),
        inactive=int(inactive),
        particles=int(particles),
        seed=int(seed),
        preset="custom",
        threads=threads,
        library_name=str(state["library_name"]) if state.get("library_name") else None,
    )


def run_eigenvalue_mode(
    run_id: str,
    job_dir: Path,
    *,
    quality: str | None,
    particles: int | None = None,
    inactive: int | None = None,
    batches: int | None = None,
    seed: int | None = None,
    resume_checkpoint: Path | None = None,
    threads: int | None = None,
    low_priority: bool = False,
    runner: EigenvalueRunner | None = None,
) -> int:
    from physics.worker.main import apply_runtime_policy

    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    folder = JobFolder(run_id=run_id, root=job_dir)
    folder.openmc_xml_dir.mkdir(parents=True, exist_ok=True)
    apply_runtime_policy(threads=threads, low_priority=low_priority)
    writer = EventWriter(folder.events_path, run_id=run_id, echo_stdout=True)
    execute: EigenvalueRunner | None = runner
    resume = resume_checkpoint is not None and Path(resume_checkpoint).exists()

    try:
        design = load_design_snapshot(job_dir)
        if resume:
            stored = load_run_config_record(job_dir)
            if stored is not None:
                quality_used, config = resolve_quality_config(
                    str(stored.get("quality") or quality or ""),
                    particles=stored.get("particles") if stored.get("quality") == "custom" else None,
                    inactive=stored.get("inactive") if stored.get("quality") == "custom" else None,
                    batches=stored.get("batches") if stored.get("quality") == "custom" else None,
                    seed=stored.get("seed"),
                    threads=threads,
                )
            else:
                quality_used = str(quality or "custom")
                config = _config_from_checkpoint(job_dir, threads)
        else:
            if not quality:
                raise EigenvalueWorkerError("eigenvalue mode requires --quality")
            quality_used, config = resolve_quality_config(
                quality,
                particles=particles,
                inactive=inactive,
                batches=batches,
                seed=seed,
                threads=threads,
            )
            write_run_config_record(
                job_dir,
                {
                    "quality": quality_used,
                    "particles": config.particles,
                    "inactive": config.inactive,
                    "batches": config.batches,
                    "seed": config.seed,
                    "preset": config.preset,
                    "accuracy_tier": config.accuracy_tier,
                },
            )
    except (EigenvalueWorkerError, ValueError, OSError) as exc:
        reason = str(exc)
        writer.emit(
            event_type="error",
            stage="eigenvalue_failed",
            progress_pct=100.0,
            payload={"error_code": "invalid_run_config", "primary_failure_reason": reason},
        )
        _write_failed_summary(folder, reason=reason, accuracy_tier="screening")
        return 1

    jobs_root = job_dir.parent
    with folder.worker_log_path.open("a", encoding="utf-8") as log_fh:
        log_fh.write(
            f"[{utc_now_iso()}] Starting eigenvalue run_id={run_id} quality={quality_used} "
            f"particles={config.particles} inactive={config.inactive} batches={config.batches} "
            f"seed={config.seed} resume={resume}\n"
        )

    if execute is None:
        from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue

        if not isinstance(config, EigenvalueRunConfig):
            config = EigenvalueRunConfig(
                batches=int(config.batches),
                inactive=int(config.inactive),
                particles=int(config.particles),
                seed=int(config.seed),
                library_name=config.library_name,
                accuracy_tier=config.accuracy_tier,  # type: ignore[arg-type]
                preset=config.preset,  # type: ignore[arg-type]
                threads=config.threads,
                keff_trigger_std_dev=config.keff_trigger_std_dev,
                trigger_max_batches=config.trigger_max_batches,
                timeout_s=config.timeout_s,
            )
        execute = run_openmc_eigenvalue

    try:
        result = execute(
            design,
            jobs_root,
            run_id,
            config,
            resume_from_checkpoint=resume,
            existing_job_folder=folder,
        )
    except Exception as exc:  # noqa: BLE001
        report = getattr(exc, "report", None)
        if type(exc).__name__ == "PreRunBlockedError" and report is not None:
            findings = [_finding_payload(item) for item in report.findings]
            reason = str(exc)
            writer.emit(
                event_type="error",
                stage="prerun_gate",
                progress_pct=100.0,
                payload={
                    "error_code": "prerun_blocked",
                    "primary_failure_reason": reason,
                    "run_blocked": True,
                    "error_count": report.error_count,
                    "warning_count": report.warning_count,
                    "findings": findings,
                },
            )
            finding_codes = ", ".join(
                str(item.get("code")) for item in findings if item.get("code")
            )
            summary_reason = reason if not finding_codes else f"{reason}; findings: {finding_codes}"
            _write_failed_summary(
                folder,
                reason=summary_reason,
                accuracy_tier=config.accuracy_tier,
                findings=findings,
            )
            return 1
        reason = str(exc)
        writer.emit(
            event_type="error",
            stage="eigenvalue_failed",
            progress_pct=100.0,
            payload={"error_code": "eigenvalue_worker_error", "primary_failure_reason": reason},
        )
        if not folder.result_summary_path.exists():
            _write_failed_summary(folder, reason=reason, accuracy_tier=config.accuracy_tier)
        return 1

    if result.status == "paused":
        return 0
    if result.status == "cancelled":
        return 0
    if result.status == "failed":
        return 1
    return 0
