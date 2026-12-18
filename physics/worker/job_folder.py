"""Playbook P.7 immutable per-run job folder management for the Python worker."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import stat
import sys
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

from physics.worker.events import utc_now_iso

JOB_LAYOUT_VERSION = "p7.v1"
PROVENANCE_SCHEMA_VERSION = "1.0.0"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def collect_hardware() -> dict[str, Any]:
    """Real hardware information of the machine creating the run archive (Section 2.9)."""
    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "architecture": platform.machine(),
        "logical_cpu_count": os.cpu_count() or 1,
    }


def collect_toolchain_versions() -> dict[str, str]:
    """Installed versions of the Python worker toolchain, read from package metadata."""
    versions = {"python": platform.python_version()}
    for dist in ("openmc", "CoolProp", "jsonschema"):
        try:
            versions[dist.lower()] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            continue
    versions["python_executable"] = sys.executable
    return versions


@dataclass(frozen=True)
class JobFolder:
    run_id: str
    root: Path

    @property
    def input_design_path(self) -> Path:
        return self.root / "input_design.json"

    @property
    def openmc_xml_dir(self) -> Path:
        return self.root / "openmc_xml"

    @property
    def events_path(self) -> Path:
        return self.root / "events.jsonl"

    @property
    def result_summary_path(self) -> Path:
        return self.root / "result_summary.json"

    @property
    def tally_summary_path(self) -> Path:
        return self.root / "tally_summary.json"

    @property
    def provenance_path(self) -> Path:
        return self.root / "provenance.json"

    @property
    def checkpoints_dir(self) -> Path:
        return self.root / "checkpoints"

    @property
    def worker_log_path(self) -> Path:
        return self.root / "worker.log"

    @classmethod
    def initialize(
        cls,
        jobs_root: Path,
        run_id: str,
        input_design: dict[str, Any],
    ) -> JobFolder:
        root = jobs_root / run_id
        folder = cls(run_id=run_id, root=root)
        folder.openmc_xml_dir.mkdir(parents=True, exist_ok=True)

        design_bytes = (json.dumps(input_design, indent=2) + "\n").encode("utf-8")
        digest = sha256_bytes(design_bytes)
        folder.input_design_path.write_bytes(design_bytes)
        os.chmod(folder.input_design_path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)

        folder.events_path.touch(exist_ok=True)
        folder.worker_log_path.touch(exist_ok=True)

        provenance = {
            "schema_version": PROVENANCE_SCHEMA_VERSION,
            "run_id": run_id,
            "execution_state": "initialized",
            "layout_version": JOB_LAYOUT_VERSION,
            "created_utc": utc_now_iso(),
            "input_design_sha256": digest,
            "hardware": collect_hardware(),
            "toolchain_versions": collect_toolchain_versions(),
        }
        folder.provenance_path.write_text(
            json.dumps(provenance, indent=2) + "\n",
            encoding="utf-8",
        )
        return folder

    def ensure_checkpoints_dir(self) -> Path:
        self.checkpoints_dir.mkdir(parents=True, exist_ok=True)
        return self.checkpoints_dir

    def verify_input_design_hash(self) -> tuple[bool, str, str]:
        prov = json.loads(self.provenance_path.read_text(encoding="utf-8"))
        expected = str(prov["input_design_sha256"])
        actual = sha256_file(self.input_design_path)
        return (actual == expected, expected, actual)
