# M1-M3 Engineering Audit Report

Fresh-context engineering and code audit of Milestones M1-M3 on `main`.
Date: December 29, 2026.
Scope: Rust backend (`src-tauri/src/**`, `src-tauri/tests/**`), JSON schemas (`docs/schemas/**`), and `data/schema_validator.py`.
Out of scope by instruction: `frontend/**`, M5 UI, `src-tauri/tauri.conf.json`, `installer/**`, `CHANGELOG.md`, `physics/thermal_hydraulics/**`, `physics/power_conversion/**`.

## (a) Subsystems audited

1. Tauri IPC handlers in `src-tauri/src/ipc.rs` and `src-tauri/src/main.rs`.
2. Localhost HTTP and WebSocket API in `src-tauri/src/api.rs` (bind `127.0.0.1`, run create/get/pause/resume/cancel, events stream, progress/result/plot routes).
3. Job lifecycle and run table in `src-tauri/src/state.rs` and `src-tauri/src/lifecycle/state_machine.rs`.
4. Job folder, events, checkpoints, cancel-discard, and provenance writes in `src-tauri/src/jobs/**`.
5. Native and WSL2 solver runners, process-tree termination, and native Python resolution in `src-tauri/src/solver_runner/**`.
6. Shutdown coordinator and close-request handling in `src-tauri/src/shutdown.rs`.
7. Memory watchdog policy and live AppState wiring in `src-tauri/src/watchdog/mod.rs` and `src-tauri/src/resources/memory.rs`.
8. Worker restart supervisor (`MAX_WORKER_RESTARTS = 2`) in `src-tauri/src/worker_supervisor/mod.rs`.
9. Wake-lock RAII manager in `src-tauri/src/resources/wakelock.rs`.
10. CPU and resource policy in `src-tauri/src/resources/**`.
11. JSON Schema Draft 2020-12 files under `docs/schemas/**`, including `$ref` resolution and payload consistency with Rust and Python writers.
12. `data/schema_validator.py` job-folder listing, provenance scan, and OpenMC output recognition.

## (b) Bugs found and fixed

### B1. Native runner always launched a missing locked Python path

- File: `src-tauri/src/solver_runner/mod.rs`
- Root cause: `default_runner()` on non-Windows always used `DEFAULT_WSL_PYTHON` (`/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python`). On this audit host that file does not exist, so probe and lifecycle launches failed with spawn `ENOENT`.
- Fix: `resolve_native_python()` uses `REACTOR_SIM_V2_PYTHON` when set, otherwise the locked path when that file exists and `--version` succeeds, otherwise a platform PATH candidate that executes `--version` cleanly. Windows probes `python` / `python.exe` before `python3` and rejects Microsoft Store stub failures.
- Regression test: `src-tauri/tests/solver_runner.rs` `native_python_resolution_finds_an_existing_interpreter` and `native_python_fallback_candidates_prefer_platform_interpreter`; `ipc_roundtrip_worker_probe_completes` and `solver_runner_spawns_probe_worker_and_exits_cleanly` now complete.

### B2. Unix process-tree termination left descendants alive

- File: `src-tauri/src/solver_runner/supervisor.rs`
- Root cause: children inherited the parent process group, so `kill -TERM -<pid>` did not address a private group. After the parent was killed, descendants were reparented and kept running. Separately, procps-ng `/usr/bin/kill -TERM -<pid>` returns success without signalling the group unless `--` ends option parsing. `Drop` also skipped tree termination.
- Fix: spawn Unix children with `process_group(0)`; signal the group with `kill -<SIG> -- -<pid>`; send `TERM`, wait, then `KILL`; `Drop` terminates the tree. After a child has already been reaped, termination does not signal a possibly reused PID. `use std::time::{Duration, Instant}` is gated with `#[cfg(unix)]` because those types are used only by the Unix wait loop.
- Regression test: `src-tauri/tests/solver_runner.rs` `solver_runner_terminates_long_running_process_tree` asserts no descendant matching a unique marker remains.

### B3. WSL2 kill walked only direct children

- File: `src-tauri/src/solver_runner/wsl2.rs`
- Root cause: `pkill -P` reaches only direct children of the Linux worker PID, so grandchildren survived cancel and shutdown.
- Fix: recursive `kill_tree` walk in the WSL kill script, `TERM` then `KILL`.
- Regression test: covered on Windows/WSL by `shutdown_terminates_workers_and_releases_wakelock`. This Linux audit host cannot execute `wsl.exe`; the Unix descendant test in B2 covers the native path.

### B4. Cancel did not persist cancellation for disk-only locate

- Files: `src-tauri/src/state.rs`, `src-tauri/src/jobs/folder.rs`
- Root cause: `cancel_run` discarded partial outputs but left `provenance.json` at `initialized` and wrote no structured cancelled event. `detect_cancelled` then missed cancellation after the in-memory run table was gone.
- Fix: append a `cancelled` / `cancelled_by_user` warning event and persist `execution_state = cancelled` with `updated_utc`.
- Regression tests: `pause_resume_cancel_discards_partial_results`; `provenance_execution_state_update_records_cancelled`.

### B5. Spawn and resume failures left the run marked Running

- File: `src-tauri/src/state.rs`
- Root cause: `create_and_launch_run` inserted `Running` before spawn. A spawn error returned to the caller while the run table stayed `Running`. Resume had the same window.
- Fix: spawn failure marks the run `Failed` with the error; resume spawn failure restores `Paused` and returns the error.
- Regression test: existing lifecycle and pause/resume tests still pass; spawn-failure path is exercised whenever the worker binary cannot start (B1 previously made this the common case).

### B6. Pause could overwrite a completed run

- File: `src-tauri/src/state.rs`
- Root cause: pause validated `Running`, then terminated the worker, then wrote `Paused` without re-checking status. A worker that completed in that window was overwritten to `Paused`.
- Fix: set the pause flag before terminate; refuse the final write unless status is still `Running`.
- Regression test: `pause_resume_writes_and_restores_checkpoint_over_api`.

### B7. Interrupted `result_summary.json` used a boolean `verified` field

- File: `src-tauri/src/jobs/checkpoint.rs`
- Root cause: `write_interrupted_result_summary` wrote `"verified": false`. `result_summary.schema.json` requires an object `{value, reason}`.
- Fix: write `{"value": false, "reason": <failure_reason>}`.
- Regression test: `worker_restart_caps_at_two_and_marks_third_crash_interrupted`.

### B8. Live AppState path did not run the restart supervisor or memory watchdog

- File: `src-tauri/src/state.rs`
- Root cause: `WorkerSupervisor` and `MemoryWatchdog` existed and were unit-tested, but the live poll loop marked any non-zero exit as failed with no restart, and no watchdog tick ran against active runs.
- Fix: live crash path records crashes through `WorkerSupervisor` (cap 2) and respawns; after the cap, the run is failed/interrupted. A 500 ms watchdog loop evaluates Running and Paused runs: warn, pause+checkpoint, or prompt. It never cancels. Actions are de-duplicated by kind so changing RAM byte counts do not spam `events.jsonl`. Pause is retried while the run is still Running.
- Regression tests: `worker_restart.rs`; `watchdog.rs`; `watchdog_live.rs` `live_watchdog_pauses_and_prompts_without_cancelling`.

### B9. Wake-lock Drop after `force_release_all` could decrement a later acquire

- File: `src-tauri/src/resources/wakelock.rs`
- Root cause: shutdown force-released the count to zero. A still-living guard Drop then decremented a subsequent acquire.
- Fix: generation counter; Drop/release from a previous generation is ignored.
- Regression test: `wakelock_force_release_does_not_decrement_a_later_acquire`.

### B10. HTTP and IPC accepted invalid `run_id` values

- Files: `src-tauri/src/api.rs`, `src-tauri/src/ipc.rs`, `src-tauri/src/state.rs`
- Root cause: path `run_id` values were used without the job-folder character rule. Invalid IDs reached locate/get and produced not-found or filesystem lookups.
- Fix: reject invalid IDs with HTTP 400 `invalid_request` on create/get/pause/resume/cancel/WebSocket; IPC handlers return `invalid run_id`.
- Regression tests: `localhost_api_rejects_invalid_run_id`; `ipc_rejects_invalid_run_id`.

### B11. Job-folder listing builder did not match `job_folder.schema.json`

- File: `data/schema_validator.py`
- Root cause: `build_job_folder_listing` emitted `job_id` and top-level `files` arrays. The schema requires `run_id`, nested `input_design` / `openmc_xml` / presence objects, and `additionalProperties: false`. Listing also flagged legitimate M3/M4 outputs and OpenMC `statepoint.*.h5`, `summary.h5`, and `tallies.out` as unexpected.
- Fix: emit a schema-shaped manifest with real SHA-256 and read-only mode bits; keep `job_id` as an alias; allow known M3/M4 result files and OpenMC outputs.
- Regression: `python data/schema_validator.py`; existing `tests/test_provenance.py` listing test still sees `job_id`. Schema meta-validation and `$ref` resolution passed for all 21 schemas.

### B12. Provenance schema rejected live queue and cancel states

- File: `docs/schemas/provenance.schema.json`
- Root cause: `execution_state` allowed only `initialized` and `executed`. The Python serial queue writes `running`, `paused`, `completed`, `failed`, and `cancelled`, plus `updated_utc`, `parent_job_id`, `restarts_used`, and `failure_reason`. The schema uses `additionalProperties: false`, so those records failed validation.
- Fix: extend the enum and declare the extra fields.
- Regression: schema meta-validation; `provenance_execution_state_update_records_cancelled`.

### B13. `result_summary.schema.json` rejected fields written by interrupted and checkpoint-loop results

- File: `docs/schemas/result_summary.schema.json`
- Root cause: `additionalProperties: false` omitted `completed_utc`, which the interrupted-result writer records, and `resumed` / `completed_steps`, which the checkpoint-loop worker records.
- Fix: declare those optional properties.
- Regression: schema meta-validation; worker restart interrupted summary assertions.

### B14. Shutdown test left unused Linux bindings

- File: `src-tauri/tests/shutdown_terminates_workers.rs`
- Root cause: `Command` and `captured_linux_pid` were unused on non-Windows, which fails a warnings-denied compile of tests.
- Fix: cfg-gate the Windows/WSL PID capture and import.
- Regression test: `shutdown_terminates_workers_and_releases_wakelock`.

### B15. Windows native resolver returned a non-executable `python3`

- File: `src-tauri/src/solver_runner/mod.rs`
- Root cause: after the locked interpreter path was absent, the resolver always returned `python3`. On Windows that name is often missing or is the Microsoft Store App Execution Alias, while `python` / `python.exe` is the real interpreter. Windows verification of PR #22 failed `native_python_resolution_finds_an_existing_interpreter` with `resolved interpreter is not executable: python3`.
- Fix: on Windows, probe `python` then `python.exe` before `python3`; accept a candidate only when `--version` exits 0 and prints a CPython-style `Python <digit>` line, which rejects Store stub output.
- Regression test: `native_python_resolution_finds_an_existing_interpreter` requires a successful `--version` when a real native CPython exists. On Windows hosts with only Store stubs, it asserts the resolver did not return the Linux locked path and fell back to `python`. `native_python_fallback_candidates_prefer_platform_interpreter` asserts Windows order.

## (c) Non-blocking observations and follow-ups

1. `physics/worker/main.py` probe mode writes a result payload (`status: ok`, `mode: probe`) that is not a `result_summary.schema.json` document. Checkpoint-loop mode still writes `"verified": false` as a boolean. Those writers are outside the allowed file list for this audit.
2. Rust `SerialJobQueue` in `src-tauri/src/jobs/queue.rs` is unit-tested and unused by `AppState`. Live serial multi-run execution is in `physics/worker/queue.py`.
3. `RunLifecycleState::is_active` is true for `Queued` and `Running` only. A paused run does not trigger the close prompt. Pause already terminates the worker, so this is not an orphaned-process defect.
4. `MemoryPolicy::from_system` uses a 16 GiB total when `/proc/meminfo` or `GlobalMemoryStatusEx` fails. That path is a detection fallback, not a physics value.
5. `DEFAULT_WSL_PYTHON` remains the documented locked interpreter path for WSL2. Native resolution now falls back when that file is absent or `--version` fails. Windows native fallback prefers `python` over `python3`.
6. `result_summary.schema.json` `$defs/value_with_uncertainty` is unused; peaking-factor and coefficient objects inline the same shape. No broken `$ref` was found.
7. `create_and_launch_run` writes a default `input_design` with `"design": null` when the client omits a design. Probe and checkpoint-loop modes do not consume that field. A later ticket should decide whether omitted design must be rejected.
8. Native worker stdout and stderr are discarded; structured state continues to come from `events.jsonl`.

## (d) Verification results

Commands run from `/agent/repos/reactor-sim-v2`:

| Check | Result |
| --- | --- |
| `cargo test --manifest-path src-tauri/Cargo.toml --locked` | passed (52 tests on Linux; Windows re-verification is on BiggestBlackbox) |
| `cargo clippy --manifest-path src-tauri/Cargo.toml --locked -- -D warnings` | passed |
| Draft 2020-12 meta-schema check of `docs/schemas/*.schema.json` | 21 schemas valid; all `$ref` values resolved |
| `python data/schema_validator.py` | passed; 79 JSON files scanned |
| `ruff check data` | passed |

No merge was performed.
