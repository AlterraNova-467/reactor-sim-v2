"""M5-T03 publish-bundle export: layout, manifest, refusal, and path checks."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from physics.export.bundle import export_publish_bundle
from physics.export.errors import PublishExportError


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _completed_job(job_dir: Path, run_id: str = "runok") -> None:
    job_dir.mkdir(parents=True, exist_ok=True)
    _write_json(
        job_dir / "input_design.json",
        {
            "schema_version": "1.0.0",
            "design_id": "core-a",
            "name": "core-a",
            "units": "nuclear-si",
        },
    )
    _write_json(
        job_dir / "result_summary.json",
        {
            "schema_version": "1.0.0",
            "run_id": run_id,
            "status": "completed",
            "accuracy_tier": "screening",
            "verified": {"value": False, "reason": "screening tier"},
            "unvalidated_loop_solver": True,
            "not_usable_for_final_margins": True,
            "validity_flags": [{"flag": "out_of_validity_range", "variable": "Re"}],
            "warnings": ["unconverged tally"],
            "fences": ["do_not_use_for_final_margins"],
        },
    )
    _write_json(
        job_dir / "tally_summary.json",
        {"schema_version": "1.0.0", "run_id": run_id, "accuracy_tier": "screening"},
    )
    _write_json(
        job_dir / "provenance.json",
        {
            "schema_version": "1.0.0",
            "run_id": run_id,
            "execution_state": "executed",
        },
    )
    _write_json(
        job_dir / "th_summary.json",
        {
            "accuracy_tier": "screening",
            "unvalidated_loop_solver": True,
            "usable_for_final_margins": False,
            "validity_flags": [{"flag": "out_of_validity_range", "variable": "Re"}],
        },
    )
    (job_dir / "flux.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>\n", encoding="utf-8")


def test_completed_run_writes_self_describing_bundle(tmp_path: Path) -> None:
    job = tmp_path / "job"
    _completed_job(job)
    out = tmp_path / "bundle"
    result = export_publish_bundle(
        job_dir=job,
        output_path=out,
        run_id="runok",
        host_status="completed",
        archive_format="both",
    )
    assert (out / "design.json").is_file()
    assert (out / "summary.json").is_file()
    assert (out / "tally_summary.json").is_file()
    assert (out / "provenance.json").is_file()
    assert (out / "th_summary.json").is_file()
    assert (out / "accuracy_provenance_report.json").is_file()
    assert (out / "accuracy_provenance_report.md").is_file()
    assert (out / "plots" / "flux.svg").is_file()
    assert not (out / "decay_heat_result.json").exists()
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "1.0.0"
    paths = [entry["path"] for entry in manifest["files"]]
    assert paths == sorted(paths)
    for entry in manifest["files"]:
        file_path = out / entry["path"]
        digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
        assert entry["sha256"] == digest
        assert entry["bytes"] == file_path.stat().st_size
    report = json.loads((out / "accuracy_provenance_report.json").read_text(encoding="utf-8"))
    encoded = json.dumps(report)
    assert "unvalidated_loop_solver" in encoded
    assert "not_usable_for_final_margins" in encoded
    assert "out_of_validity_range" in encoded
    markdown = (out / "accuracy_provenance_report.md").read_text(encoding="utf-8")
    assert "unvalidated_loop_solver" in markdown
    assert "not_usable_for_final_margins" in markdown
    assert "do_not_use_for_final_margins" in markdown
    zip_path = Path(result["zip_path"])
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        assert "manifest.json" in names
        assert "design.json" in names


def test_missing_optional_m4_artifacts_are_not_invented(tmp_path: Path) -> None:
    job = tmp_path / "job"
    _completed_job(job)
    out = tmp_path / "bundle"
    export_publish_bundle(
        job_dir=job,
        output_path=out,
        run_id="runok",
        host_status="completed",
    )
    report = json.loads((out / "accuracy_provenance_report.json").read_text(encoding="utf-8"))
    assert "decay_heat_result.json" in report["missing_optional_artifacts"]
    assert "power_conversion_result.json" in report["missing_optional_artifacts"]
    assert not (out / "power_conversion_result.json").exists()


@pytest.mark.parametrize(
    ("status", "code"),
    [
        ("cancelled", "run_cancelled"),
        ("failed", "run_failed"),
        ("running", "run_running"),
        ("paused", "run_paused"),
    ],
)
def test_non_completed_runs_are_refused(tmp_path: Path, status: str, code: str) -> None:
    job = tmp_path / "job"
    _completed_job(job)
    with pytest.raises(PublishExportError) as caught:
        export_publish_bundle(
            job_dir=job,
            output_path=tmp_path / "bundle",
            run_id="runok",
            host_status=status,
        )
    assert caught.value.error_code == code
    assert caught.value.http_status == 409


def test_missing_summary_is_incomplete(tmp_path: Path) -> None:
    job = tmp_path / "job"
    job.mkdir()
    _write_json(job / "input_design.json", {"schema_version": "1.0.0", "design_id": "core-a"})
    with pytest.raises(PublishExportError) as caught:
        export_publish_bundle(
            job_dir=job,
            output_path=tmp_path / "bundle",
            run_id="runok",
            host_status="completed",
        )
    assert caught.value.error_code == "run_incomplete"
    assert caught.value.http_status == 409


def test_path_traversal_and_plot_extension_are_rejected(tmp_path: Path) -> None:
    job = tmp_path / "job"
    _completed_job(job)
    with pytest.raises(PublishExportError) as traversal:
        export_publish_bundle(
            job_dir=job,
            output_path=tmp_path / "bundle",
            run_id="../escape",
            host_status="completed",
        )
    assert traversal.value.error_code in {"path_traversal", "invalid_run_id"}
    with pytest.raises(PublishExportError) as dest:
        export_publish_bundle(
            job_dir=job,
            output_path=tmp_path / ".." / "bundle",
            run_id="runok",
            host_status="completed",
        )
    assert dest.value.error_code == "path_traversal"
    bad_plot = tmp_path / "plot.txt"
    bad_plot.write_text("nope\n", encoding="utf-8")
    with pytest.raises(PublishExportError) as plot:
        export_publish_bundle(
            job_dir=job,
            output_path=tmp_path / "bundle2",
            run_id="runok",
            host_status="completed",
            plot_paths=[bad_plot],
        )
    assert plot.value.error_code == "invalid_plot_extension"


def test_pdf_export_is_deferred(tmp_path: Path) -> None:
    job = tmp_path / "job"
    _completed_job(job)
    with pytest.raises(PublishExportError) as caught:
        export_publish_bundle(
            job_dir=job,
            output_path=tmp_path / "bundle",
            run_id="runok",
            host_status="completed",
            archive_format="pdf",
        )
    assert caught.value.error_code == "pdf_export_deferred"
