"""Reactor Sim v2 physics worker CLI entrypoint.

Supports verified environment self-check (probe mode) with structured JSON-lines
event emission to events.jsonl and zero placeholder physics values.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import sys
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


def append_event(
    events_path: Path,
    run_id: str,
    event_type: str,
    stage: str,
    progress_pct: float,
    payload: dict[str, Any],
) -> dict[str, Any]:
    event = {
        "ts_utc": utc_now_iso(),
        "run_id": run_id,
        "event_type": event_type,
        "stage": stage,
        "progress_pct": round(float(progress_pct), 2),
        "payload": payload,
    }
    line = json.dumps(event, separators=(",", ":"))
    with events_path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
        fh.flush()
    print(line, flush=True)
    return event


def run_probe(run_id: str, job_dir: Path) -> int:
    job_dir.mkdir(parents=True, exist_ok=True)
    events_path = job_dir / "events.jsonl"
    log_path = job_dir / "worker.log"
    summary_path = job_dir / "result_summary.json"

    with log_path.open("a", encoding="utf-8") as log_fh:
        log_fh.write(f"[{utc_now_iso()}] Starting worker probe for run_id={run_id}\n")

    append_event(
        events_path,
        run_id=run_id,
        event_type="stage_start",
        stage="environment_probe",
        progress_pct=10.0,
        payload={"mode": "probe"},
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
        }

        append_event(
            events_path,
            run_id=run_id,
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
        summary_path.write_text(
            json.dumps(result_summary, indent=2) + "\n",
            encoding="utf-8",
        )

        with log_path.open("a", encoding="utf-8") as log_fh:
            log_fh.write(
                f"[{utc_now_iso()}] Probe complete: openmc={versions['openmc_version']} "
                f"CoolProp={versions['coolprop_version']}\n"
            )

        append_event(
            events_path,
            run_id=run_id,
            event_type="complete",
            stage="environment_probe",
            progress_pct=100.0,
            payload=versions,
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        with log_path.open("a", encoding="utf-8") as log_fh:
            log_fh.write(f"[{utc_now_iso()}] Probe error: {exc}\n")
        append_event(
            events_path,
            run_id=run_id,
            event_type="error",
            stage="environment_probe",
            progress_pct=100.0,
            payload={"error": str(exc)},
        )
        return 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Reactor Sim v2 physics worker")
    parser.add_argument(
        "--mode",
        choices=["probe"],
        default="probe",
        help="Worker execution mode",
    )
    parser.add_argument("--run-id", required=True, help="Unique simulation run identifier")
    parser.add_argument("--job-dir", required=True, help="Path to per-run job folder")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    job_dir = Path(args.job_dir)
    if args.mode == "probe":
        return run_probe(args.run_id, job_dir)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
