# Reactor Sim v2 Per-Run Job Folder Layout (Playbook P.7)

Each simulation or probe run owns an immutable directory at `jobs/<run_id>/`:

- `input_design.json`: Written once at job creation, marked read-only at the OS filesystem level, with its SHA-256 hex digest recorded in `provenance.json` and verified prior to execution.
- `openmc_xml/`: Directory for generated OpenMC input decks (`settings.xml`, `materials.xml`, `geometry.xml`, `tallies.xml`).
- `events.jsonl`: Append-only JSON-lines stream of structured worker events (`ts_utc`, `run_id`, `event_type`, `stage`, `progress_pct`, `payload`). Allowed `event_type` values: `stage_start`, `batch_update`, `entropy_update`, `heartbeat`, `warning`, `checkpoint`, `complete`, `error`.
- `result_summary.json`: Structured run result summary.
- `tally_summary.json`: Structured tally summary.
- `provenance.json`: Run metadata, layout version, application version, and `input_design_sha256`.
- `checkpoints/`: Created lazily only when a run is paused or checkpointed.
- `worker.log`: Human-readable diagnostic log (never scraped by the backend for structured state; all UI/API telemetry comes strictly from `events.jsonl`).
