"""Structured JSON-lines event writer and reader for events.jsonl."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

VALID_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "stage_start",
        "batch_update",
        "entropy_update",
        "heartbeat",
        "warning",
        "checkpoint",
        "complete",
        "error",
    }
)


def utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


def build_event(
    *,
    run_id: str,
    event_type: str,
    stage: str,
    progress_pct: float,
    payload: dict[str, Any] | None = None,
    ts_utc: str | None = None,
) -> dict[str, Any]:
    if event_type not in VALID_EVENT_TYPES:
        raise ValueError(f"Unsupported event_type: {event_type!r}")
    pct = float(progress_pct)
    if pct < 0.0 or pct > 100.0:
        raise ValueError(f"progress_pct out of range [0, 100]: {pct}")
    return {
        "ts_utc": ts_utc or utc_now_iso(),
        "run_id": run_id,
        "event_type": event_type,
        "stage": stage,
        "progress_pct": round(pct, 2),
        "payload": payload if payload is not None else {},
    }


class EventWriter:
    """Appends validated JSON-lines records to events.jsonl."""

    def __init__(self, events_path: Path, run_id: str, echo_stdout: bool = False) -> None:
        self.events_path = events_path
        self.run_id = run_id
        self.echo_stdout = echo_stdout

    def emit(
        self,
        event_type: str,
        stage: str,
        progress_pct: float,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        event = build_event(
            run_id=self.run_id,
            event_type=event_type,
            stage=stage,
            progress_pct=progress_pct,
            payload=payload,
        )
        line = json.dumps(event, separators=(",", ":"))
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        with self.events_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
        if self.echo_stdout:
            print(line, flush=True)
        return event


def read_events_jsonl(events_path: Path) -> list[dict[str, Any]]:
    if not events_path.exists():
        return []
    events: list[dict[str, Any]] = []
    for line_no, raw in enumerate(
        events_path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        trimmed = raw.strip()
        if not trimmed:
            continue
        record = json.loads(trimmed)
        if not isinstance(record, dict):
            raise TypeError(f"events.jsonl line {line_no} is not a JSON object")
        for req_key in ("ts_utc", "run_id", "event_type", "stage", "progress_pct", "payload"):
            if req_key not in record:
                raise ValueError(f"events.jsonl line {line_no} missing field {req_key!r}")
        if record["event_type"] not in VALID_EVENT_TYPES:
            raise ValueError(
                f"events.jsonl line {line_no} invalid event_type {record['event_type']!r}"
            )
        events.append(record)
    return events
