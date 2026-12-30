"""CLI and JSON stdin/stdout runner for the trade-study backend."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from physics.trade_studies.engine import run_trade_study, validate_trade_study_request
from physics.trade_studies.errors import TradeStudyError
from physics.trade_studies.pareto import compute_pareto_frontier
from physics.trade_studies.presets import list_presets


def _read_json(path: str | None) -> dict[str, Any]:
    if path is None or path == "-":
        raw = sys.stdin.read()
    else:
        raw = Path(path).read_text(encoding="utf-8")
    if not raw.strip():
        raise TradeStudyError("invalid_request", "Request JSON is empty.", {})
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise TradeStudyError("invalid_request", "Request JSON must be an object.", {})
    return payload


def _emit(payload: dict[str, Any], *, ok: bool) -> int:
    sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    return 0 if ok else 2


def dispatch(payload: dict[str, Any]) -> dict[str, Any]:
    command = payload.get("command")
    if command == "presets":
        return list_presets()
    if command == "validate":
        request = payload.get("request", payload)
        if "command" in request:
            request = {k: v for k, v in request.items() if k != "command"}
        return {"ok": True, "validation": validate_trade_study_request(request)}
    if command == "pareto":
        points = payload.get("points")
        objectives = payload.get("objectives")
        if not isinstance(points, list) or not isinstance(objectives, list):
            raise TradeStudyError(
                "invalid_request",
                "Pareto command requires points and objectives lists.",
                {},
            )
        return compute_pareto_frontier(points, objectives)
    if command == "run":
        request = payload.get("request")
        if not isinstance(request, dict):
            raise TradeStudyError("invalid_request", "run command requires a request object.", {})
        jobs_root = payload.get("jobs_root")
        study_id = payload.get("study_id")
        if not isinstance(jobs_root, str) or not jobs_root:
            raise TradeStudyError("invalid_request", "run command requires jobs_root.", {})
        if not isinstance(study_id, str) or not study_id:
            raise TradeStudyError("invalid_request", "run command requires study_id.", {})
        return run_trade_study(request, Path(jobs_root), study_id)
    if command == "cancel":
        jobs_root = payload.get("jobs_root")
        study_id = payload.get("study_id")
        if not isinstance(jobs_root, str) or not isinstance(study_id, str):
            raise TradeStudyError("invalid_request", "cancel command requires jobs_root and study_id.", {})
        study_dir = Path(jobs_root) / "trade_studies" / study_id
        study_dir.mkdir(parents=True, exist_ok=True)
        (study_dir / ".cancel_request").write_text("cancel\n", encoding="utf-8")
        return {"study_id": study_id, "cancel_requested": True}
    raise TradeStudyError(
        "unknown_command",
        "command must be one of presets, validate, pareto, run, cancel.",
        {"command": command},
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m physics.trade_studies")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["presets", "validate", "pareto", "run", "cancel", "rpc"],
        help="Named command. Omit or pass rpc to read a JSON command object from stdin.",
    )
    parser.add_argument("--request", help="Path to request JSON, or - for stdin.")
    parser.add_argument("--jobs-root", dest="jobs_root")
    parser.add_argument("--study-id", dest="study_id")
    args = parser.parse_args(argv)

    try:
        if args.command in (None, "rpc"):
            payload = _read_json(args.request)
            result = dispatch(payload)
            return _emit(result, ok=True)
        if args.command == "presets":
            return _emit(list_presets(), ok=True)
        body = _read_json(args.request)
        if args.command == "validate":
            return _emit({"ok": True, "validation": validate_trade_study_request(body)}, ok=True)
        if args.command == "pareto":
            return _emit(compute_pareto_frontier(body["points"], body["objectives"]), ok=True)
        if args.command == "run":
            if not args.jobs_root or not args.study_id:
                raise TradeStudyError("invalid_request", "run requires --jobs-root and --study-id.", {})
            return _emit(run_trade_study(body, Path(args.jobs_root), args.study_id), ok=True)
        if args.command == "cancel":
            if not args.jobs_root or not args.study_id:
                raise TradeStudyError("invalid_request", "cancel requires --jobs-root and --study-id.", {})
            return _emit(dispatch({"command": "cancel", "jobs_root": args.jobs_root, "study_id": args.study_id}), ok=True)
        raise TradeStudyError("unknown_command", f"Unknown command {args.command!r}.", {})
    except TradeStudyError as exc:
        return _emit(exc.to_dict(), ok=False)
    except Exception as exc:  # noqa: BLE001 - CLI reports structured failure instead of a traceback-only exit
        return _emit({"error": str(exc), "error_code": "trade_study_cli_failure"}, ok=False)


if __name__ == "__main__":
    raise SystemExit(main())
