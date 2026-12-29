# Reactor Sim v2 Backend IPC and Localhost API

The Rust backend in `src-tauri/` exposes both Tauri IPC commands for the desktop frontend and a mirror localhost-only HTTP/WebSocket API bound strictly to `127.0.0.1:18420` (zero external message-queue daemons).

## Tauri IPC Commands

- `health_check`: Returns `{ status, service, version, api_bind }`.
- `backend_info`: Returns `{ service, version, api_bind, jobs_root, repo_root, worker_mode, platform }`.
- `start_worker_probe(run_id?)`: Creates a per-run job folder under `jobs/<run_id>/` and launches the Python physics worker in `probe` mode.
- `get_run_status(run_id)`: Returns the current `RunRecord` for `run_id`.
- `pause_run(run_id)`: Requests cooperative pause, writes `checkpoints/checkpoint.json`, frees CPU/RAM, and transitions the run to `paused`.
- `resume_run(run_id)`: Resumes a `paused` run from `checkpoints/checkpoint.json` on explicit user action.
- `cancel_run(run_id)`: Terminates the worker process tree, discards partial outputs, and transitions the run to `cancelled`.

## Localhost REST and WebSocket API (`127.0.0.1:18420`)

- `GET /api/v1/health`: Health readiness check.
- `GET /api/v1/info`: Backend runtime metadata.
- `POST /api/v1/runs`: Body `{ "mode": "probe", "run_id"?: "..." }`. Creates the job folder and starts the Python physics worker; returns `201 Created` with `RunRecord`.
- `GET /api/v1/runs/:run_id`: Returns `200 OK` with `RunRecord` or `404 Not Found`.
- `POST /api/v1/runs/:run_id/pause`: Pauses a running job, writes `checkpoints/checkpoint.json`, and returns `200 OK` with updated `RunRecord`.
- `POST /api/v1/runs/:run_id/resume`: Explicitly resumes a paused job from its checkpoint and returns `200 OK` with updated `RunRecord`.
- `POST /api/v1/runs/:run_id/cancel`: Terminates the worker process tree, discards partial outputs, and returns `200 OK` with updated `RunRecord`.
- `WS /api/v1/runs/:run_id/events`: Streams structured JSON-lines events from `events.jsonl` as WebSocket text frames until `complete` or `error`.
## M3-T23 Live Run Feedback (progress, results and plot data)

All progress fields are derived strictly from the structured records in jobs/<run_id>/events.jsonl. worker.log and raw solver stdout are never read for telemetry. Runs are located by run_id in the backend run table, or as an on-disk job folder under jobs/ (for example a parent multi-run folder written by the serial job queue).

### Localhost API

- GET /api/v1/runs/:run_id/progress: progress snapshot with status, current_stage, progress_pct, elapsed_s (worker heartbeat elapsed_s, otherwise the span between the first and last event timestamps), eta_s (worker eta_s when emitted, otherwise elapsed * (100 - progress_pct) / progress_pct while running, 0 for terminal runs), current_batch, total_batches, current_k_eff { value, std_dev?, kind, batch? }, hardware_usage (only fields emitted in events, such as threads, CPU, RAM or GPU), queue_position (0 while running; 1-based position among queued runs; events queue_position when emitted), warnings, errors, cancelled and results_discarded.
- GET /api/v1/runs/:run_id/events/snapshot?after=N: structured events.jsonl records as JSON.
- GET /api/v1/runs/:run_id/result: result payload with k_eff_display { k_eff, sigma_k, six_sigma_k, display }, accuracy_tier, verified, verified_reason, the full result_summary, provenance, embedded provenance, advisory tally uncertainty thresholds, peaking margin usability, warning events, and multi_run_results (control sweep, coefficients, two-library sensitivity, shielding, criticality search and optimizer result files when present). Returns 409 result_not_ready before a result exists.
- GET /api/v1/runs/:run_id/plots: plot data for all five series, each marked available or unavailable with a reason, with export_formats ["svg", "png"]: keff_by_batch (batch_update records), shannon_entropy_by_batch (entropy_plot_data.json, otherwise result_summary.json, otherwise live entropy_update records), power_profiles (radial rings and axial profile from tally_summary.json, plus hot-pin axial LHGR when present), flux_spectrum (energy edges, lethargy flux E*phi(E) and 1-sigma uncertainties), and control_worth_curves (position vs dk/k with uncertainties, k_range_bar and N-1 shutdown margin).
- GET /api/v1/runs/:run_id/plots/:plot_id: one series by plot_id (keff_by_batch, shannon_entropy_by_batch, power_profiles, flux_spectrum, control_worth_curves). Unknown plot ids return 400 invalid_request.

### Tauri IPC commands

- get_run_progress(runId): same payload as GET /progress.
- get_run_events(runId, after?): same payload as GET /events/snapshot.
- get_run_result(runId): same payload as GET /result.
- get_run_plot_data(runId, plotId?): same payload as GET /plots or GET /plots/:plot_id.

### Cancellation

POST /api/v1/runs/:run_id/cancel (and IPC cancel_run) marks the run cancelled and discards partial outputs: checkpoints/, result_summary.json, tally_summary.json, entropy_plot_data.json, control sweep and other multi-run result and plot files, and OpenMC statepoint, summary.h5 and tallies.out files. input_design.json, provenance.json and events.jsonl are kept. After cancellation, the result and plot endpoints return 410 Gone with { error, error_code: "run_cancelled", status: "cancelled", results_discarded: true } even if stale files reappear; IPC commands return the same JSON as the error string. Error responses use 404 run_not_found, 410 run_cancelled, 409 result_not_ready, 400 invalid_request and 500 read_failure.

### Frontend clients

frontend/src/api/runFeedbackClient.ts provides typed clients (fetchRunProgress, fetchRunEvents, fetchRunResult, fetchRunPlotData, runEventsStreamUrl) over the localhost API or Tauri IPC. frontend/src/utils/plotDataFormat.ts provides pure formatters for the five plot types and chartModelToSvg for SVG export (the SVG is also the source for PNG export). The M5 run control page and viewer layout are not built in M3.

## M4-T19 M4 result and plot payloads

GET /api/v1/runs/:run_id/result and IPC get_run_result keep the M3-T23 fields and add M4 job-folder data when present: th_summary, temperature_fields, usable_for_final_margins, margin_usability_reasons, unvalidated_loop_solver, validity_flags, decay_heat, cooling_time_s, mwt_bounds (max_operating_mwt, max_safe_mwt) and power_conversion (net_MWe, gross_MWe). accuracy_tier, verified and verified_reason remain on the payload. Missing M4 artifacts set the matching `*_available` flag to false and omit the physics fields.

GET /api/v1/runs/:run_id/plots and IPC get_run_plot_data add temperature_profiles (th_plot_data.json), safety_margins, decay_heat_curves and coupling_iteration_history. Cancelled runs still return 410 run_cancelled and no result or plot payload.

frontend/src/api/m4ResultsClient.ts and frontend/src/utils/m4ResultFormat.ts provide typed M4 helpers and mappers. The M5 pages and viewer layout are not built in M4-T19. See docs/M4_T19_Localhost_API_and_Tauri_IPC.md.
