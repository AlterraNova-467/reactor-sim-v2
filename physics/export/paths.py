"""Path-traversal and plot-extension checks for publish export."""

from __future__ import annotations

import re
from pathlib import Path

from physics.export.errors import PublishExportError

RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
ALLOWED_PLOT_SUFFIXES = frozenset({".png", ".svg"})


def reject_traversal(raw: str, *, field: str, run_id: str | None = None) -> None:
    if "\x00" in raw:
        raise PublishExportError(
            "path_traversal",
            f"{field} contains a NUL byte.",
            http_status=400,
            run_id=run_id,
        )
    parts = Path(raw).parts
    if ".." in parts or raw.startswith("..") or "/../" in raw.replace("\\", "/"):
        raise PublishExportError(
            "path_traversal",
            f"{field} rejects path traversal: {raw}",
            http_status=400,
            run_id=run_id,
        )
    normalized = raw.replace("\\", "/")
    if "/../" in f"/{normalized}/" or normalized.endswith("/..") or normalized == "..":
        raise PublishExportError(
            "path_traversal",
            f"{field} rejects path traversal: {raw}",
            http_status=400,
            run_id=run_id,
        )


def validate_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not run_id.strip():
        raise PublishExportError(
            "invalid_run_id",
            "run_id must be a non-empty string.",
            http_status=400,
            run_id=run_id if isinstance(run_id, str) else None,
        )
    reject_traversal(run_id, field="run_id", run_id=run_id)
    if "/" in run_id or "\\" in run_id or not RUN_ID_RE.match(run_id):
        raise PublishExportError(
            "invalid_run_id",
            f"invalid run_id: {run_id}",
            http_status=400,
            run_id=run_id,
        )
    return run_id


def validate_destination(path: Path, *, run_id: str | None = None) -> Path:
    raw = str(path)
    if not raw.strip():
        raise PublishExportError(
            "invalid_request",
            "output_path must be a non-empty path.",
            http_status=400,
            run_id=run_id,
        )
    reject_traversal(raw, field="output_path", run_id=run_id)
    return path


def validate_plot_source(path: Path, *, run_id: str | None = None) -> Path:
    raw = str(path)
    reject_traversal(raw, field="plot_path", run_id=run_id)
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_PLOT_SUFFIXES:
        raise PublishExportError(
            "invalid_plot_extension",
            f"plot files must use .png or .svg extensions: {path.name}",
            http_status=400,
            run_id=run_id,
            details={"plot_path": raw, "allowed_extensions": [".png", ".svg"]},
        )
    return path


def safe_plot_dest_name(path: Path, *, run_id: str | None = None) -> str:
    name = path.name
    reject_traversal(name, field="plot_path", run_id=run_id)
    if name in {".", ".."} or "/" in name or "\\" in name:
        raise PublishExportError(
            "path_traversal",
            f"plot file name rejects path traversal: {name}",
            http_status=400,
            run_id=run_id,
        )
    return name
