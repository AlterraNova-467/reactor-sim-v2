"""Build a self-describing publish bundle from a completed job folder."""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

from physics.export.errors import PublishExportError
from physics.export.paths import (
    safe_plot_dest_name,
    validate_destination,
    validate_plot_source,
    validate_run_id,
)
from physics.export.report import build_report_json, build_report_markdown

PUBLISH_SCHEMA_VERSION = "1.0.0"
REQUIRED_COMPLETED_STATUS = "completed"
REFUSED_STATUSES = frozenset(
    {"cancelled", "failed", "running", "paused", "queued", "interrupted"}
)

# Job-folder names mapped onto the publish-bundle names required by M5-T03.
DESIGN_SOURCE_NAMES = ("input_design.json", "design.json")
SUMMARY_SOURCE_NAMES = ("result_summary.json", "summary.json")

OPTIONAL_COPY_MAP = (
    ("tally_summary.json", "tally_summary.json"),
    ("provenance.json", "provenance.json"),
    ("th_summary.json", "th_summary.json"),
    ("th_plot_data.json", "th_plot_data.json"),
    ("decay_heat_result.json", "decay_heat_result.json"),
    ("decay_heat_summary.json", "decay_heat_summary.json"),
    ("decay_heat_plot_data.json", "decay_heat_plot_data.json"),
    ("mwt_bounds_result.json", "mwt_bounds_result.json"),
    ("mwt_bounds.json", "mwt_bounds.json"),
    ("power_conversion_result.json", "power_conversion_result.json"),
    ("power_conversion_plot_data.json", "power_conversion_plot_data.json"),
    ("coupling_iteration_history.json", "coupling_iteration_history.json"),
    ("entropy_plot_data.json", "entropy_plot_data.json"),
    ("control_sweep_result.json", "control_sweep_result.json"),
    ("coefficients_result.json", "coefficients_result.json"),
    ("two_library_sensitivity_result.json", "two_library_sensitivity_result.json"),
    ("shielding_dose_result.json", "shielding_dose_result.json"),
    ("criticality_search_result.json", "criticality_search_result.json"),
    ("moderation_optimizer_result.json", "moderation_optimizer_result.json"),
    ("reflector_optimizer_result.json", "reflector_optimizer_result.json"),
    ("sensitivity_sweep_result.json", "sensitivity_sweep_result.json"),
)

OPTIONAL_EXPECTED = (
    "tally_summary.json",
    "provenance.json",
    "th_summary.json",
    "decay_heat_result.json",
    "mwt_bounds_result.json",
    "power_conversion_result.json",
)

ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PublishExportError(
            "read_failure",
            f"failed to read JSON {path}: {exc}",
            http_status=500,
        ) from exc


def _first_existing(job_dir: Path, names: tuple[str, ...]) -> Path | None:
    for name in names:
        candidate = job_dir / name
        if candidate.is_file():
            return candidate
    return None


def _status_from_artifacts(
    job_dir: Path,
    host_status: str | None,
    summary: dict[str, Any] | None,
) -> str | None:
    if host_status:
        return host_status
    if summary and isinstance(summary.get("status"), str):
        return summary["status"]
    provenance_path = job_dir / "provenance.json"
    if provenance_path.is_file():
        provenance = _read_json(provenance_path)
        if isinstance(provenance, dict):
            state = provenance.get("execution_state")
            if isinstance(state, str):
                return state
    return None


def refuse_if_not_publishable(
    *,
    run_id: str,
    job_dir: Path,
    host_status: str | None,
) -> dict[str, Any]:
    summary_path = _first_existing(job_dir, SUMMARY_SOURCE_NAMES)
    summary: dict[str, Any] | None = None
    if summary_path is not None:
        loaded = _read_json(summary_path)
        if not isinstance(loaded, dict):
            raise PublishExportError(
                "run_incomplete",
                f"run {run_id} summary is not a JSON object.",
                http_status=409,
                run_id=run_id,
            )
        summary = loaded
    status = _status_from_artifacts(job_dir, host_status, summary)
    if status in REFUSED_STATUSES:
        code = {
            "cancelled": "run_cancelled",
            "failed": "run_failed",
            "running": "run_running",
            "paused": "run_paused",
            "queued": "run_incomplete",
            "interrupted": "run_failed",
        }[status]
        raise PublishExportError(
            code,
            f"run {run_id} is {status} and cannot be published.",
            http_status=409,
            run_id=run_id,
            details={"status": status},
        )
    if summary is None:
        raise PublishExportError(
            "run_incomplete",
            f"run {run_id} is missing required completed state or summary.json.",
            http_status=409,
            run_id=run_id,
            details={"status": status, "missing": "summary.json"},
        )
    summary_status = summary.get("status")
    if summary_status != REQUIRED_COMPLETED_STATUS:
        raise PublishExportError(
            "run_incomplete",
            f"run {run_id} summary status is {summary_status!r}; publish requires completed.",
            http_status=409,
            run_id=run_id,
            details={"status": summary_status},
        )
    if status not in (None, REQUIRED_COMPLETED_STATUS, "executed"):
        raise PublishExportError(
            "run_incomplete",
            f"run {run_id} is {status} and cannot be published.",
            http_status=409,
            run_id=run_id,
            details={"status": status},
        )
    return summary


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True, sort_keys=True) + "\n", encoding="utf-8")


def _copy_file(source: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)


def _collect_job_plots(job_dir: Path) -> list[Path]:
    found: list[Path] = []
    for suffix in (".png", ".svg"):
        found.extend(sorted(job_dir.glob(f"*{suffix}")))
    plots_dir = job_dir / "plots"
    if plots_dir.is_dir():
        for suffix in (".png", ".svg"):
            found.extend(sorted(plots_dir.glob(f"*{suffix}")))
    return found


def _manifest_entries(bundle_dir: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in sorted(p for p in bundle_dir.rglob("*") if p.is_file()):
        relative = path.relative_to(bundle_dir).as_posix()
        if relative == "manifest.json":
            continue
        entries.append(
            {
                "path": relative,
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
        )
    return entries


def write_deterministic_zip(bundle_dir: Path, zip_path: Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in bundle_dir.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            relative = path.relative_to(bundle_dir).as_posix()
            info = zipfile.ZipInfo(filename=relative, date_time=ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())


def export_publish_bundle(
    *,
    job_dir: Path,
    output_path: Path,
    run_id: str,
    host_status: str | None = None,
    plot_paths: list[Path] | None = None,
    archive_format: str = "directory",
) -> dict[str, Any]:
    run_id = validate_run_id(run_id)
    job_dir = Path(job_dir)
    output_path = validate_destination(Path(output_path), run_id=run_id)
    if archive_format not in {"directory", "zip", "both"}:
        if archive_format == "pdf":
            raise PublishExportError(
                "pdf_export_deferred",
                "PDF export is deferred to Later (Rev 5 Sections 0.1 and 3.6).",
                http_status=400,
                run_id=run_id,
            )
        raise PublishExportError(
            "invalid_request",
            "format must be directory, zip, or both.",
            http_status=400,
            run_id=run_id,
        )
    if not job_dir.is_dir():
        raise PublishExportError(
            "run_not_found",
            f"run not found: {run_id}",
            http_status=404,
            run_id=run_id,
        )

    summary = refuse_if_not_publishable(run_id=run_id, job_dir=job_dir, host_status=host_status)
    design_path = _first_existing(job_dir, DESIGN_SOURCE_NAMES)
    if design_path is None:
        raise PublishExportError(
            "run_incomplete",
            f"run {run_id} is missing required design JSON.",
            http_status=409,
            run_id=run_id,
            details={"missing": "design.json"},
        )
    design = _read_json(design_path)
    if not isinstance(design, dict) or not isinstance(design.get("schema_version"), str):
        raise PublishExportError(
            "run_incomplete",
            f"run {run_id} design JSON is missing schema_version.",
            http_status=409,
            run_id=run_id,
        )

    if archive_format == "zip":
        bundle_dir = output_path.with_suffix("") if output_path.suffix.lower() == ".zip" else output_path
        zip_path = output_path if output_path.suffix.lower() == ".zip" else output_path.with_suffix(".zip")
    else:
        bundle_dir = output_path
        zip_path = (
            output_path.with_suffix(".zip")
            if output_path.suffix.lower() != ".zip"
            else output_path
        )

    if bundle_dir.exists():
        if bundle_dir.is_file():
            raise PublishExportError(
                "invalid_request",
                f"output_path exists as a file: {bundle_dir}",
                http_status=400,
                run_id=run_id,
            )
        shutil.rmtree(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)

    _copy_file(design_path, bundle_dir / "design.json")
    summary_source = _first_existing(job_dir, SUMMARY_SOURCE_NAMES)
    assert summary_source is not None
    _copy_file(summary_source, bundle_dir / "summary.json")

    copied: list[str] = ["design.json", "summary.json"]
    missing_optional: list[str] = []
    artifacts: dict[str, Any] = {
        "design.json": design,
        "summary.json": summary,
    }
    written_optional: set[str] = set()
    for source_name, dest_name in OPTIONAL_COPY_MAP:
        source = job_dir / source_name
        if not source.is_file() or dest_name in written_optional:
            continue
        _copy_file(source, bundle_dir / dest_name)
        copied.append(dest_name)
        written_optional.add(dest_name)
        if dest_name.endswith(".json"):
            artifacts[dest_name] = _read_json(bundle_dir / dest_name)
    for expected in OPTIONAL_EXPECTED:
        if expected not in written_optional and not (
            expected == "decay_heat_result.json" and "decay_heat_summary.json" in written_optional
        ) and not (
            expected == "mwt_bounds_result.json" and "mwt_bounds.json" in written_optional
        ):
            missing_optional.append(expected)

    plot_sources: list[Path] = []
    if plot_paths:
        plot_sources.extend(Path(p) for p in plot_paths)
    else:
        plot_sources.extend(_collect_job_plots(job_dir))
    plots_out = bundle_dir / "plots"
    used_names: set[str] = set()
    for plot in plot_sources:
        validate_plot_source(plot, run_id=run_id)
        resolved = plot if plot.is_absolute() else (job_dir / plot)
        if not resolved.is_file():
            raise PublishExportError(
                "invalid_request",
                f"plot file not found: {plot}",
                http_status=400,
                run_id=run_id,
            )
        dest_name = safe_plot_dest_name(resolved, run_id=run_id)
        if dest_name in used_names:
            dest_name = f"{resolved.stem}_{len(used_names)}{resolved.suffix.lower()}"
        used_names.add(dest_name)
        _copy_file(resolved, plots_out / dest_name)
        copied.append(f"plots/{dest_name}")

    included_for_report = sorted(copied)
    report = build_report_json(
        run_id=run_id,
        artifacts=artifacts,
        included_files=included_for_report,
        missing_optional=missing_optional,
    )
    _write_json(bundle_dir / "accuracy_provenance_report.json", report)
    (bundle_dir / "accuracy_provenance_report.md").write_text(
        build_report_markdown(report), encoding="utf-8"
    )
    copied.extend(["accuracy_provenance_report.json", "accuracy_provenance_report.md"])

    manifest = {
        "schema_version": PUBLISH_SCHEMA_VERSION,
        "bundle_kind": "publish_bundle",
        "run_id": run_id,
        "pdf_export": "deferred_later",
        "files": _manifest_entries(bundle_dir),
    }
    _write_json(bundle_dir / "manifest.json", manifest)

    result: dict[str, Any] = {
        "run_id": run_id,
        "status": "completed",
        "schema_version": PUBLISH_SCHEMA_VERSION,
        "bundle_dir": str(bundle_dir),
        "manifest_path": str(bundle_dir / "manifest.json"),
        "file_count": len(manifest["files"]) + 1,
        "pdf_export": "deferred_later",
        "format": archive_format,
    }
    if archive_format in {"zip", "both"}:
        write_deterministic_zip(bundle_dir, zip_path)
        result["zip_path"] = str(zip_path)
        result["zip_sha256"] = sha256_file(zip_path)
        result["zip_bytes"] = zip_path.stat().st_size
    return result
