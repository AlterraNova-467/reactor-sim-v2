# M5-T03 v2.0 MVP Publish bundle export backend

Ticket: M5-T03 (Track A, UI-free M5 backend)
Related rules: Rev 5 Sections 0.1, 2.9, 3.6, 4.2 M5

## 1. Scope

This ticket implements the publish-bundle export backend only. It does not add M5 pages, React components, CSS, or layout.

The localhost API remains bound to `127.0.0.1:18420`. Tauri IPC commands return the same payloads.

PDF export is deferred to Later (Rev 5 Sections 0.1 and 3.6). A request with `format: "pdf"` is refused with `pdf_export_deferred`.

## 2. Bundle layout

A completed run is exported to a directory and, when requested, a `.zip` archive.

```text
<output>/
  design.json
  summary.json
  tally_summary.json                 (when present)
  provenance.json                    (when present)
  th_summary.json                    (when present)
  th_plot_data.json                  (when present)
  decay_heat_result.json             (when present; job-folder name from m4_results.rs)
  decay_heat_summary.json            (when present)
  mwt_bounds_result.json             (when present)
  mwt_bounds.json                    (when present)
  power_conversion_result.json       (when present)
  coupling_iteration_history.json    (when present)
  accuracy_provenance_report.json
  accuracy_provenance_report.md
  plots/*.png|*.svg
  manifest.json
```

`design.json` is copied from `input_design.json` (or `design.json` if that is the job-folder name) and must carry `schema_version`. `summary.json` is copied from `result_summary.json` (or `summary.json`). Missing optional artifacts stay absent. The exporter does not invent M4 files.

Plot files may be supplied by the caller. If none are supplied, `.png` and `.svg` files in the job folder and `jobs/<run_id>/plots/` are copied under `plots/`. Plot paths must use `.png` or `.svg`. Path traversal in `run_id`, destination paths, or plot paths is rejected.

## 3. Manifest

`manifest.json` uses `schema_version` `1.0.0` and lists every exported file except the manifest itself:

- `path`: POSIX relative path inside the bundle
- `sha256`: lowercase SHA-256 hex digest of the file bytes
- `bytes`: file size

Entries are sorted by path. The schema is `docs/schemas/publish_bundle_manifest.schema.json`.

Python zip archives use the standard library `zipfile` module with a fixed timestamp. The Rust backend writes a stored zip with the same fixed timestamp and does not add Cargo crates.

## 4. Accuracy and provenance reports

`accuracy_provenance_report.json` and `accuracy_provenance_report.md` copy these fields verbatim when they are present in exported JSON artifacts:

- `accuracy_tier`
- `verified` and `verified_reason`
- `unvalidated_loop_solver`
- `not_usable_for_final_margins`
- `usable_for_final_margins`
- `validity_flags`, `flags`, `warnings`, `fences`

The reports do not rewrite or drop those values.

## 5. Refusal behavior

Publish is refused with HTTP 409 when the run is cancelled, failed, running, paused, queued, or incomplete (missing completed summary). Structured `error_code` values:

| Condition | error_code | HTTP |
| --- | --- | --- |
| cancelled | `run_cancelled` | 409 |
| failed or interrupted | `run_failed` | 409 |
| running | `run_running` | 409 |
| paused | `run_paused` | 409 |
| missing completed state or `summary.json` | `run_incomplete` | 409 |
| unknown run | `run_not_found` | 404 |
| path traversal | `path_traversal` | 400 |
| PDF format | `pdf_export_deferred` | 400 |

## 6. Cross-platform implementation

`physics/export/` is the Python exporter (`python -m physics.export`). `src-tauri/src/export.rs` implements the same bundle layout in pure Rust using crates already in `Cargo.lock` (`sha2`, `serde_json`). The Rust path does not launch Python, so Windows hosts do not need native Windows Python and do not depend on WSL path translation for publish export.

## 7. Localhost API

- `POST /api/v1/runs/{run_id}/publish` — body `{ "output_path", "format"?: "directory"|"zip"|"both", "plots"?: [...] }`
- `POST /api/v1/export/publish` — same body plus required `run_id`

Error body: `{ error, error_code, run_id?, details? }`.

## 8. Tauri IPC commands

- `publish_run(runId, outputPath, format?, plots?)`

## 9. Frontend client

`frontend/src/api/publishExportClient.ts` provides typed helpers over HTTP or Tauri IPC. Unit tests live in `frontend/src/api/publishExportClient.test.ts`. No UI components are included.

## 10. Verification

Commands:

```text
pytest physics/tests/test_m5_t03_*.py
ruff check physics tests data
python data/schema_validator.py
cargo test --manifest-path src-tauri/Cargo.toml --locked
cargo clippy --manifest-path src-tauri/Cargo.toml --locked -- -D warnings
npm --prefix frontend run build
npm --prefix frontend test
```

Results recorded for this ticket:

- `pytest physics/tests/test_m5_t03_*.py`: 9 passed
- `ruff check physics tests data`: all checks passed
- `python data/schema_validator.py`: 79 JSON files scanned; provenance scan passed
- `cargo test --manifest-path src-tauri/Cargo.toml --locked`: passed, including `tests/publish_export.rs` (4 tests) and `export.rs` unit tests (3 tests)
- `cargo clippy --manifest-path src-tauri/Cargo.toml --locked -- -D warnings`: passed
- `npm --prefix frontend run build`: passed
- `npm --prefix frontend test`: 44 passed, including 3 `publishExportClient` tests
