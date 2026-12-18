"""Integration test verifying physics worker launch in the isolated reactor_sim_v2 env."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKER_SCRIPT = REPO_ROOT / "physics" / "worker" / "main.py"


def test_worker_launch_probe_mode(tmp_path: Path) -> None:
    run_id = "pytest-worker-launch-01"
    job_dir = tmp_path / run_id

    proc = subprocess.run(
        [
            sys.executable,
            str(WORKER_SCRIPT),
            "--mode",
            "probe",
            "--run-id",
            run_id,
            "--job-dir",
            str(job_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, f"worker stderr: {proc.stderr}"

    events_path = job_dir / "events.jsonl"
    assert events_path.is_file()
    events = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    event_types = [ev["event_type"] for ev in events]
    assert event_types[0] == "stage_start"
    assert event_types[-1] == "complete"
    assert events[-1]["payload"]["openmc_version"]
    assert events[-1]["payload"]["coolprop_version"]

    summary_path = job_dir / "result_summary.json"
    assert summary_path.is_file()
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["run_id"] == run_id
    assert summary["status"] == "ok"
    assert "reactor_sim_v2" in summary["environment"]["python_executable"]
