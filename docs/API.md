# Reactor Sim v2 Backend IPC and Localhost API

The Rust backend in `src-tauri/` exposes both Tauri IPC commands for the desktop frontend and a mirror localhost-only HTTP/WebSocket API bound strictly to `127.0.0.1:18420` (zero external message-queue daemons).

## Tauri IPC Commands

- `health_check`: Returns `{ status, service, version, api_bind }`.
- `backend_info`: Returns `{ service, version, api_bind, jobs_root, repo_root, worker_mode, platform }`.
- `start_worker_probe(run_id?)`: Creates a per-run job folder under `jobs/<run_id>/` and launches the Python physics worker in `probe` mode.
- `start_run(mode?, run_id?, input_design?, quality?, run_config?)`: Creates a job folder and launches the Python worker. `mode` defaults to `probe`. `mode: "eigenvalue"` requires `input_design` and `quality` (`quick`, `standard`, `high`, or `custom`). Custom quality also requires `run_config` `{ particles, inactive, batches, seed? }`, where `batches` is the total batch count.
- `get_run_status(run_id)`: Returns the current `RunRecord` for `run_id`.
- `pause_run(run_id)`: Requests cooperative pause, writes `checkpoints/checkpoint.json`, frees CPU/RAM, and transitions the run to `paused`.
- `resume_run(run_id)`: Resumes a `paused` run from `checkpoints/checkpoint.json` on explicit user action.
- `cancel_run(run_id)`: Terminates the worker process tree, discards partial outputs, and transitions the run to `cancelled`.
- `get_run_fields(runId)`: Lists available 3D result fields and metadata for a run (M5-T41).
- `get_run_field(runId, fieldId)`: Returns one field payload (`mesh_3d_flux_heating` or `temperature_fields`).

## Localhost REST and WebSocket API (`127.0.0.1:18420`)

- `GET /api/v1/health`: Health readiness check.
- `GET /api/v1/info`: Backend runtime metadata.
- `POST /api/v1/runs`: Body `{ "mode"?: "probe" | "checkpoint_loop" | "eigenvalue", "run_id"?: "...", "input_design"?: {}, "quality"?: "quick" | "standard" | "high" | "custom", "run_config"?: { "particles"?: n, "inactive"?: n, "batches"?: n, "seed"?: n } }`. `mode` defaults to `probe` for backward compatibility. Eigenvalue mode writes `input_design` to `jobs/<run_id>/input_design.json` and launches `physics/worker/main.py --mode eigenvalue` with the selected Run Quality. Quick, Standard, and High map to the calibrated preset registry; they do not take invented particle counts. Custom quality requires user-entered `particles`, `inactive`, and total `batches`. Creates the job folder and starts the Python physics worker; returns `201 Created` with `RunRecord`. Invalid mode, missing eigenvalue design/quality, or invalid custom counts return `400`.
- `GET /api/v1/runs/:run_id`: Returns `200 OK` with `RunRecord` or `404 Not Found`.
- `POST /api/v1/runs/:run_id/pause`: Pauses a running job, writes `checkpoints/checkpoint.json`, and returns `200 OK` with updated `RunRecord`.
- `POST /api/v1/runs/:run_id/resume`: Explicitly resumes a paused job from its checkpoint and returns `200 OK` with updated `RunRecord`.
- `POST /api/v1/runs/:run_id/cancel`: Terminates the worker process tree, discards partial outputs, and returns `200 OK` with updated `RunRecord`.
- `GET /api/v1/runs/:run_id/fields`: Lists available 3D result fields and metadata (M5-T41).
- `GET /api/v1/runs/:run_id/fields/:field_id`: Returns one field payload.
- `WS /api/v1/runs/:run_id/events`: Streams structured JSON-lines events from `events.jsonl` as WebSocket text frames until `complete` or `error`.
## M3-T23 Live Run Feedback (progress, results and plot data)

All progress fields are derived strictly from the structured records in jobs/<run_id>/events.jsonl. worker.log and raw solver stdout are never read for telemetry. Runs are located by run_id in the backend run table, or as an on-disk job folder under jobs/ (for example a parent multi-run folder written by the serial job queue).

### Localhost API

- GET /api/v1/runs/:run_id/progress: progress snapshot with status, current_stage, progress_pct, elapsed_s (worker heartbeat elapsed_s, otherwise the span between the first and last event timestamps), eta_s (worker eta_s when emitted, otherwise elapsed * (100 - progress_pct) / progress_pct while running, 0 for terminal runs), current_batch, total_batches, current_k_eff { value, std_dev?, kind, estimator?, batch? }. Live `estimator` names the OpenMC quantity in the latest batch event: `running mean of generation k` when Average k is printed, otherwise `generation k-effective`. After completion, `k_eff_display` comes from `result_summary.json` `keff`, which is the statepoint combined estimator (`sp.keff`)., hardware_usage (only fields emitted in events, such as threads, CPU, RAM or GPU), queue_position (0 while running; 1-based position among queued runs; events queue_position when emitted), warnings, errors, cancelled and results_discarded.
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

## M5-T41 3D result field data

Read-only field payloads for a completed run. Values, units, mesh definition, uncertainties, normalization basis and validity flags are copied from the job folder. Nothing is resampled, interpolated, zero-filled, or mapped onto 3D positions (OQ-7 remains open). Coupled temperature fields are produced by M5-T45; they are not created here.

### Localhost API

- `GET /api/v1/runs/:run_id/fields`: list available fields and metadata. Does not include the flattened mesh arrays.
- `GET /api/v1/runs/:run_id/fields/:field_id`: full data for one field. Known ids: `mesh_3d_flux_heating`, `temperature_fields`. Unknown ids return 400 `invalid_request`.

List payload:

```json
{
  "run_id": "<run_id>",
  "status": "completed",
  "fields": {
    "mesh_3d_flux_heating": {
      "available": true,
      "source": "tally_summary.json",
      "field_id": "mesh_3d_flux_heating",
      "mesh": {
        "dimension_xyz": ["<copied>"],
        "shape_zyx": ["<copied>"],
        "index_order": "z_y_x",
        "lower_left_cm": ["<copied>"],
        "upper_right_cm": ["<copied>"],
        "voxel_volume_cm3": "<copied>",
        "x_edges_cm": ["<copied>"],
        "y_edges_cm": ["<copied>"],
        "z_edges_cm": ["<copied>"],
        "coordinate_frame_written": false,
        "coordinate_frame_reason": "tallies.py does not write a coordinate_frame field; mesh coordinates are the centimetre Cartesian values in lower_left_cm, upper_right_cm and the edge arrays",
        "voxel_size_written": false,
        "voxel_size_reason": "tallies.py writes voxel_volume_cm3 and x/y/z_edges_cm; a separate voxel_size_cm is not written and is not computed here"
      },
      "units": {
        "flux": "<flux.unit from tally_summary.json>",
        "fission_power": "<fission_power.unit from tally_summary.json>",
        "heating_local": "<heating_local.unit from tally_summary.json>"
      },
      "normalization": { "basis": "<copied from tally_summary.json normalization>" },
      "validity": { "accuracy_tier": "<copied>", "verified": "<copied>", "usable_for_final_margins": "<copied when peaking_and_hot_pin is present>" },
      "uncertainty_std_dev_present": { "flux": true, "fission_power": true, "heating_local": true }
    },
    "temperature_fields": {
      "available": false,
      "reason": "requires coupled run (M5-T45)"
    }
  }
}
```

`mesh_3d_flux_heating` data payload copies the object written by `physics/neutronics/tallies.py` under the same key:

- `mesh`: `lower_left_cm`, `upper_right_cm`, `dimension_xyz`, `shape_zyx`, `index_order` (`z_y_x`), `voxel_volume_cm3`, `x_edges_cm`, `y_edges_cm`, `z_edges_cm`
- `flux`, `fission_power`, `heating_local`: each `{ unit, mean, std_dev }`
- `normalization`: copied from `tally_summary.json` when present (`basis` is `thermal_power_W` or `per_source_particle`; flux units written by tallies.py are `n/(cm^2*s)` or `n*cm/source/cm^3`; power units are `W` or `eV/source`)
- `validity`: flags copied from `tally_summary.json` and `result_summary.json` when those keys exist (`accuracy_tier`, `verified`, `proposed_uncertainty_thresholds`, `peaking_and_hot_pin.usable_for_final_margins`, `shannon_entropy.source_converged`)

`temperature_fields` data payload, when a temperature object exists in `th_summary.json` or nested `result_summary.json` `th_summary.temperature_fields`, copies `fuel`, `clad`, `coolant` and `structure` as written (`channel_id`, `axial_zone`, `T_K`). Records are not given mesh voxel coordinates.

### Unavailable cases

- Cancelled run: 410 `run_cancelled` with `results_discarded: true`. No field payload is returned, even if stale files remain.
- No `tally_summary.json`, `result_summary.json` or `th_summary.json` yet: 409 `result_not_ready`.
- `tally_summary.json` missing: `mesh_3d_flux_heating` is `{ "available": false, "reason": "tally_summary.json is not available" }`.
- `tally_summary.json` present without `mesh_3d_flux_heating`: `{ "available": false, "reason": "tally_summary.json has no mesh_3d_flux_heating" }`.
- No temperature field in the job folder (eigenvalue-only runs): `{ "available": false, "reason": "requires coupled run (M5-T45)" }`.
- Missing arrays are omitted. They are never replaced with zeros.

### Tauri IPC commands

- `get_run_fields(runId)`: same payload as `GET /fields`.
- `get_run_field(runId, fieldId)`: same payload as `GET /fields/:field_id`.

### Frontend clients

`frontend/src/api/runFieldsClient.ts` provides `fetchRunFields`, `fetchRunField`, `fetchMesh3dFluxHeating` and `fetchTemperatureFields` over the localhost API or Tauri IPC. The Step 12 3D Results UI is M5-T38 and is not built here.

### Verifier command for a real eigenvalue job folder

On a machine that has already completed an OpenMC eigenvalue run:

```text
REACTOR_SIM_V2_JOB_DIR=/path/to/jobs/<run_id> cargo test --locked --test m5_t41_fields read_fields_from_real_job_folder_when_env_set -- --nocapture
```

The test reads `tally_summary.json` from that folder and asserts `mesh_3d_flux_heating` is copied exactly.

## M5-T43 Cited materials catalog and pre-run validation gate

Read-only catalog and pre-run gate payloads for the Step 8 Sub-parts editor and Step 11 Run Setup. Catalog values and citations are the existing `data/materials/` records loaded by `physics.materials.catalog`. The pre-run endpoint calls `physics.prerun.registry.run_prerun_gate` and does not reimplement geometry or physics checks. Missing catalog fields are JSON `null`. No material values or citations are added or edited.

### Localhost API

- `GET /api/v1/materials`: `{ read_only: true, material_count, materials }`. Each material has `id`, `material_id`, `name`, `category`, `density` (the catalog `nominal_density_g_cm3` provenance object), `composition` (the catalog `isotopics_or_composition` object), `source_citation`, `source_page_or_table`, `date_added`, `verified_by`, the full original `record`, and `read_only: true`.
- `GET /api/v1/materials/:material_id`: one catalog material with the same fields. Unknown ids return 404 `material_not_found`. Invalid ids return 400 `invalid_request`.
- `POST /api/v1/prerun/validate`: body is the design JSON the run path takes, or `{ "input_design": <design> }` / `{ "design": <design> }`. Optional `library_name` selects the nuclear data library already used by the gate. Success returns `{ run_blocked, error_count, warning_count, executed_rule_ids, findings }`. Each finding has `severity` (`hard_block` or `warning`), `gate_severity` (`error` or `warning` from the existing gate), `code`, `message`, `path` (the gate `location`), `location`, `rule_id`, `quick_fix` (`{ suggested_fix, label }` when the gate provides `suggested_fix`, otherwise `null`), `suggested_fix`, and `source_basis`. If the existing gate cannot start (OpenMC import or nuclear data `cross_sections.xml` missing), the endpoint returns 503 `gate_runtime_unavailable`.

### Tauri IPC commands

- `list_materials()`: same payload as `GET /api/v1/materials`.
- `get_material(materialId)`: same payload as `GET /api/v1/materials/:material_id`.
- `validate_prerun_gate(design)`: same payload as `POST /api/v1/prerun/validate`.

These IPC command functions are defined in `src-tauri/src/ipc.rs`. Desktop `invoke` also requires registering them in `src-tauri/src/main.rs` `generate_handler`, which is outside this ticket's allowed files.

### Frontend clients

`frontend/src/api/materialsCatalogClient.ts` (`listMaterials`, `getMaterial`) and `frontend/src/api/prerunGateClient.ts` (`validatePreRunGate`) call the localhost API or Tauri IPC.

`list_materials`, `get_material`, and `validate_prerun_gate` are registered in `src-tauri/src/main.rs` `generate_handler`.

No dish-volume or enrichment optimizer backend exists; T36 Step 8 optimizer buttons have no backend in v2.0.

A fresh interpreter can import `physics.prerun.run_prerun_gate`. The runner defers its `physics.prerun` import so the pre-run gate load does not close a circular import through `physics.neutronics`.
