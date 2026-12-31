"""Reactor Sim v2 physics worker CLI entrypoint.

Supports verified environment self-check (probe mode), cooperative lifecycle
checkpoint execution (checkpoint_loop mode), and full-core OpenMC eigenvalue
execution (eigenvalue mode) with Playbook P.7 job folder outputs, strict
JSON-lines events.jsonl emission, CPU thread/priority configuration, and
zero placeholder physics values.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path

# Allow running both as direct script and as -m physics.worker.main
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from physics.worker.checkpoint import read_checkpoint, write_checkpoint
from physics.worker.events import EventWriter, utc_now_iso
from physics.worker.job_folder import JobFolder


def apply_runtime_policy(threads: int | None, low_priority: bool) -> dict[str, object]:
    """Apply thread environment variables and low-priority OS nice level when requested."""
    effective_threads = threads
    if effective_threads is not None and effective_threads > 0:
        os.environ["OMP_NUM_THREADS"] = str(effective_threads)
        os.environ["OPENMC_THREADS"] = str(effective_threads)
    else:
        env_threads = os.environ.get("OPENMC_THREADS") or os.environ.get("OMP_NUM_THREADS")
        if env_threads and env_threads.isdigit():
            effective_threads = int(env_threads)

    nice_applied = False
    if low_priority and hasattr(os, "nice"):
        try:
            os.nice(10)
            nice_applied = True
        except OSError:
            nice_applied = False

    return {
        "threads": effective_threads,
        "low_priority": low_priority,
        "nice_applied": nice_applied,
        "omp_num_threads": os.environ.get("OMP_NUM_THREADS"),
        "openmc_threads": os.environ.get("OPENMC_THREADS"),
    }


def run_probe(
    run_id: str,
    job_dir: Path,
    threads: int | None = None,
    low_priority: bool = False,
) -> int:
    job_dir.mkdir(parents=True, exist_ok=True)
    folder = JobFolder(run_id=run_id, root=job_dir)
    folder.openmc_xml_dir.mkdir(parents=True, exist_ok=True)

    runtime_policy = apply_runtime_policy(threads=threads, low_priority=low_priority)
    writer = EventWriter(folder.events_path, run_id=run_id, echo_stdout=True)

    with folder.worker_log_path.open("a", encoding="utf-8") as log_fh:
        log_fh.write(
            f"[{utc_now_iso()}] Starting worker probe for run_id={run_id} "
            f"threads={runtime_policy['threads']} low_priority={low_priority}\n"
        )

    writer.emit(
        event_type="stage_start",
        stage="environment_probe",
        progress_pct=10.0,
        payload={"mode": "probe", "runtime_policy": runtime_policy},
    )

    try:
        import CoolProp  # type: ignore[import-untyped]
        import openmc  # type: ignore[import-untyped]

        versions = {
            "python_version": platform.python_version(),
            "python_executable": sys.executable,
            "platform": platform.platform(),
            "openmc_version": str(getattr(openmc, "__version__", "unknown")),
            "coolprop_version": str(getattr(CoolProp, "__version__", "unknown")),
            "runtime_policy": runtime_policy,
        }

        writer.emit(
            event_type="heartbeat",
            stage="environment_probe",
            progress_pct=60.0,
            payload={"verified_packages": ["openmc", "CoolProp"]},
        )

        result_summary = {
            "run_id": run_id,
            "mode": "probe",
            "status": "ok",
            "completed_at_utc": utc_now_iso(),
            "environment": versions,
        }
        folder.result_summary_path.write_text(
            json.dumps(result_summary, indent=2) + "\n",
            encoding="utf-8",
        )

        tally_summary = {
            "run_id": run_id,
            "mode": "probe",
            "status": "not_applicable",
            "tallies": [],
        }
        folder.tally_summary_path.write_text(
            json.dumps(tally_summary, indent=2) + "\n",
            encoding="utf-8",
        )

        with folder.worker_log_path.open("a", encoding="utf-8") as log_fh:
            log_fh.write(
                f"[{utc_now_iso()}] Probe complete: openmc={versions['openmc_version']} "
                f"CoolProp={versions['coolprop_version']}\n"
            )

        writer.emit(
            event_type="complete",
            stage="environment_probe",
            progress_pct=100.0,
            payload=versions,
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        with folder.worker_log_path.open("a", encoding="utf-8") as log_fh:
            log_fh.write(f"[{utc_now_iso()}] Probe error: {exc}\n")
        writer.emit(
            event_type="error",
            stage="environment_probe",
            progress_pct=100.0,
            payload={"error": str(exc)},
        )
        return 1


def run_checkpoint_loop(
    run_id: str,
    job_dir: Path,
    resume_checkpoint: Path | None = None,
    threads: int | None = None,
    low_priority: bool = False,
) -> int:
    """Cooperative step loop for lifecycle Pause/Resume/Cancel verification."""
    job_dir.mkdir(parents=True, exist_ok=True)
    folder = JobFolder(run_id=run_id, root=job_dir)
    apply_runtime_policy(threads=threads, low_priority=low_priority)
    writer = EventWriter(folder.events_path, run_id=run_id, echo_stdout=True)

    total_steps = 10
    start_step = 0
    resumed = False
    if resume_checkpoint is not None and resume_checkpoint.exists():
        ckpt = read_checkpoint(job_dir)
        start_step = ckpt.completed_steps
        total_steps = ckpt.total_steps
        resumed = True

    writer.emit(
        event_type="stage_start",
        stage="lifecycle_loop",
        progress_pct=round((start_step / total_steps) * 100.0, 2),
        payload={"resumed": resumed, "start_step": start_step, "total_steps": total_steps},
    )

    pause_signal = job_dir / ".pause_request"
    for step in range(start_step + 1, total_steps + 1):
        time.sleep(0.15)
        pct = round((step / total_steps) * 100.0, 2)
        writer.emit(
            event_type="heartbeat",
            stage="lifecycle_loop",
            progress_pct=pct,
            payload={"completed_steps": step, "total_steps": total_steps},
        )
        if pause_signal.exists():
            write_checkpoint(
                job_dir=job_dir,
                run_id=run_id,
                stage="lifecycle_loop",
                completed_steps=step,
                total_steps=total_steps,
                state={"resumed_before": resumed},
            )
            writer.emit(
                event_type="checkpoint",
                stage="lifecycle_loop",
                progress_pct=pct,
                payload={
                    "checkpoint_file": "checkpoints/checkpoint.json",
                    "completed_steps": step,
                    "total_steps": total_steps,
                },
            )
            return 0

    result_summary = {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "status": "completed",
        "verified": False,
        "accuracy_tier": "screening",
        "completed_utc": utc_now_iso(),
        "resumed": resumed,
        "completed_steps": total_steps,
    }
    folder.result_summary_path.write_text(
        json.dumps(result_summary, indent=2) + "\n",
        encoding="utf-8",
    )
    writer.emit(
        event_type="complete",
        stage="lifecycle_loop",
        progress_pct=100.0,
        payload={"completed_steps": total_steps, "resumed": resumed},
    )
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Reactor Sim v2 physics worker")
    parser.add_argument(
        "--mode",
        choices=["probe", "checkpoint_loop", "eigenvalue"],
        default="probe",
        help="Worker execution mode",
    )
    parser.add_argument("--run-id", required=True, help="Unique simulation run identifier")
    parser.add_argument("--job-dir", required=True, help="Path to per-run job folder")
    parser.add_argument(
        "--resume-checkpoint",
        default=None,
        help="Optional path to checkpoints/checkpoint.json for resuming a paused run",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=None,
        help="Maximum CPU threads for OMP_NUM_THREADS and OPENMC_THREADS",
    )
    parser.add_argument(
        "--low-priority",
        action="store_true",
        help="Run worker at low OS scheduling priority",
    )
    parser.add_argument(
        "--quality",
        choices=["quick", "standard", "high", "custom"],
        default=None,
        help="Run Quality for eigenvalue mode; maps to calibrated preset names",
    )
    parser.add_argument("--particles", type=int, default=None, help="Custom particles per batch")
    parser.add_argument("--inactive", type=int, default=None, help="Custom inactive batches")
    parser.add_argument(
        "--batches",
        type=int,
        default=None,
        help="Custom total batches (inactive + active)",
    )
    parser.add_argument("--seed", type=int, default=None, help="Custom OpenMC seed")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    job_dir = Path(args.job_dir)
    if args.mode == "probe":
        return run_probe(
            args.run_id,
            job_dir,
            threads=args.threads,
            low_priority=args.low_priority,
        )
    if args.mode == "checkpoint_loop":
        ckpt = Path(args.resume_checkpoint) if args.resume_checkpoint else None
        return run_checkpoint_loop(
            args.run_id,
            job_dir,
            resume_checkpoint=ckpt,
            threads=args.threads,
            low_priority=args.low_priority,
        )
    if args.mode == "eigenvalue":
        from physics.worker.eigenvalue import run_eigenvalue_mode

        ckpt = Path(args.resume_checkpoint) if args.resume_checkpoint else None
        return run_eigenvalue_mode(
            args.run_id,
            job_dir,
            quality=args.quality,
            particles=args.particles,
            inactive=args.inactive,
            batches=args.batches,
            seed=args.seed,
            resume_checkpoint=ckpt,
            threads=args.threads,
            low_priority=args.low_priority,
        )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
