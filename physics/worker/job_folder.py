"""Playbook P.7 immutable per-run job folder management for the Python worker."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from physics.worker.events import utc_now_iso

JOB_LAYOUT_VERSION = "p7.v1"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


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
            "run_id": run_id,
            "layout_version": JOB_LAYOUT_VERSION,
            "created_at_utc": utc_now_iso(),
            "input_design_sha256": digest,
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
