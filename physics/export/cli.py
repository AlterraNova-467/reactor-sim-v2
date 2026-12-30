"""CLI and JSON stdin/stdout runner for publish-bundle export."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from physics.export.bundle import export_publish_bundle
from physics.export.errors import PublishExportError


def _read_json(path: str | None) -> dict[str, Any]:
    if path is None or path == "-":
        raw = sys.stdin.read()
    else:
        raw = Path(path).read_text(encoding="utf-8")
    if not raw.strip():
        raise PublishExportError("invalid_request", "Request JSON is empty.", http_status=400)
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise PublishExportError(
            "invalid_request",
            "Request JSON must be an object.",
            http_status=400,
        )
    return payload


def _emit(payload: dict[str, Any], *, ok: bool) -> int:
    sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    return 0 if ok else 2


def dispatch(payload: dict[str, Any]) -> dict[str, Any]:
    command = payload.get("command", "publish")
    if command != "publish":
        raise PublishExportError(
            "unknown_command",
            "command must be publish.",
            http_status=400,
            details={"command": command},
        )
    job_dir = payload.get("job_dir")
    output_path = payload.get("output_path")
    run_id = payload.get("run_id")
    if not isinstance(job_dir, str) or not job_dir:
        raise PublishExportError("invalid_request", "publish requires job_dir.", http_status=400)
    if not isinstance(output_path, str) or not output_path:
        raise PublishExportError("invalid_request", "publish requires output_path.", http_status=400)
    if not isinstance(run_id, str) or not run_id:
        raise PublishExportError("invalid_request", "publish requires run_id.", http_status=400)
    plots = payload.get("plots") or payload.get("plot_paths") or []
    if plots is None:
        plots = []
    if not isinstance(plots, list) or not all(isinstance(item, str) for item in plots):
        raise PublishExportError(
            "invalid_request",
            "plots must be a list of file paths.",
            http_status=400,
            run_id=run_id,
        )
    archive_format = payload.get("format", "directory")
    if not isinstance(archive_format, str):
        raise PublishExportError(
            "invalid_request",
            "format must be a string.",
            http_status=400,
            run_id=run_id,
        )
    host_status = payload.get("status")
    if host_status is not None and not isinstance(host_status, str):
        raise PublishExportError(
            "invalid_request",
            "status must be a string when present.",
            http_status=400,
            run_id=run_id,
        )
    return export_publish_bundle(
        job_dir=Path(job_dir),
        output_path=Path(output_path),
        run_id=run_id,
        host_status=host_status,
        plot_paths=[Path(item) for item in plots],
        archive_format=archive_format,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m physics.export")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["publish", "rpc"],
        help="Named command. Omit or pass rpc to read a JSON command object from stdin.",
    )
    parser.add_argument("--request", help="Path to request JSON, or - for stdin.")
    parser.add_argument("--job-dir", dest="job_dir")
    parser.add_argument("--output-path", dest="output_path")
    parser.add_argument("--run-id", dest="run_id")
    parser.add_argument("--status", dest="status")
    parser.add_argument("--format", dest="archive_format", default="directory")
    parser.add_argument("--plot", dest="plots", action="append", default=[])
    args = parser.parse_args(argv)

    try:
        if args.command in (None, "rpc"):
            return _emit(dispatch(_read_json(args.request)), ok=True)
        if not args.job_dir or not args.output_path or not args.run_id:
            raise PublishExportError(
                "invalid_request",
                "publish requires --job-dir, --output-path, and --run-id.",
                http_status=400,
            )
        result = export_publish_bundle(
            job_dir=Path(args.job_dir),
            output_path=Path(args.output_path),
            run_id=args.run_id,
            host_status=args.status,
            plot_paths=[Path(item) for item in args.plots],
            archive_format=args.archive_format,
        )
        return _emit(result, ok=True)
    except PublishExportError as exc:
        return _emit(exc.to_dict(), ok=False)
    except Exception as exc:  # noqa: BLE001 - CLI reports structured failure instead of a traceback-only exit
        return _emit({"error": str(exc), "error_code": "publish_cli_failure"}, ok=False)


if __name__ == "__main__":
    raise SystemExit(main())
