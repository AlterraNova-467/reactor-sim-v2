# Changelog

All notable changes to Reactor Sim v2 are documented in this file.

## [Unreleased]

### Added
- M1-T11: Added src-tauri/src/shutdown.rs (ShutdownCoordinator) and wired Tauri WindowEvent::CloseRequested (prompting via confirm_close_active_run when runs are active) and RunEvent::Exit to terminate every worker/WSL process tree and release wake-lock.
- M1-T11: Added frontend/src/components/CloseConfirmModal.tsx and refined StartupOverlay.tsx with explicit startup stages, accessible progressbar, and slow-launch notice; added shutdown_terminates_workers Rust test and frontend Vitest tests.
- M1-T10: Implemented three-state run lifecycle state machine (Paused, Interrupted, Cancelled) in src-tauri/src/lifecycle/ (mod.rs, state_machine.rs) and checkpoint write/restore/discard helpers in src-tauri/src/jobs/checkpoint.rs and physics/worker/checkpoint.py.
- M1-T10: Exposed Pause/Resume/Cancel over Tauri IPC (pause_run, resume_run, cancel_run) and localhost REST API (POST /api/v1/runs/{run_id}/pause, /resume, /cancel); added lifecycle, pause_resume, and test_checkpoint.py tests.
- M1-T09: Implemented resource rules in src-tauri/src/resources/ (memory.rs with detected-RAM minus 6 GiB configurable cap, cpu.rs with full-thread default and 50% low-priority mode, wakelock.rs with Windows SetThreadExecutionState RAII guard) and src-tauri/src/watchdog/ (memory watchdog that warns, pauses+checkpoints without cancelling healthy runs, and prompts user if RAM stays above cap while paused).
- M1-T09: Wired CPU thread policy (OMP_NUM_THREADS, OPENMC_THREADS, --threads, --low-priority) into SolverRunner (including WSL2 launcher env exports), AppState, and physics/worker/main.py; added resources, watchdog, and wakelock Rust test suites.
- M1-T08: Added docs/schemas/provenance.schema.json (run-archive provenance.json plus property-level provenance records) and docs/schemas/material.schema.json (all Section 0.2 and Section 2.4 material catalog fields, provenance on every property).
- M1-T08: Added data/schema_validator.py and data/README.md with the automated provenance scan (fails on missing source/computed_by metadata, missing Section 2.4 fields, null placeholders, composition sums other than 100%, and inverted validity ranges), plus data/__init__.py. No material values are shipped in M1.
- M1-T08: Updated physics/worker/job_folder.py and src-tauri/src/jobs/folder.rs so provenance.json written at job creation carries schema_version, execution_state, created_utc, hardware, and toolchain_versions and validates against provenance.schema.json; added tests/test_provenance.py and a Rust provenance export test.
- M1-T08: Changed .gitignore rule jobs/ to /jobs/ and committed src-tauri/src/jobs/ (events.rs, folder.rs, mod.rs), which the rule had excluded from version control since M1-T06.
- M1-T07: Added formal JSON Schema Draft 2020-12 files docs/schemas/design.schema.json, job_folder.schema.json, events.schema.json, and result_summary.schema.json matching the Section 1.4 field lists, with recursive rejection of null placeholder values, and removed the docs/schemas/.gitkeep placeholder.
- M1-T07: Added docs/schemas/README.md (schema index and review notes) and tests/test_schemas.py (64 tests: meta-schema validation, Section 1.4 field and enum checks, valid schema-test structural fixtures, and negative cases for missing or null required fields, wrong units, invalid enums, bad hashes, and missing material provenance).
- M1-T06: Implemented Playbook P.7 immutable per-run job folders in src-tauri/src/jobs/ (folder.rs, events.rs, mod.rs) and physics/worker/ (job_folder.py, events.py), enforcing read-only input_design.json with SHA-256 provenance verification, openmc_xml/, lazy checkpoints/, and strict JSON-lines events.jsonl parsing/streaming.
- M1-T06: Added docs/JOB_LAYOUT.md, Rust job_folder tests (2 tests), and Python physics/tests/test_events_jsonl.py (3 tests).
- M1-T05: Implemented cross-platform SolverRunner trait in src-tauri/src/solver_runner/ (mod.rs, path_translation.rs, wsl2.rs, native.rs, supervisor.rs) with Windows-to-WSL path translation, headless CREATE_NO_WINDOW execution, and full Windows + WSL2 Linux process-tree termination.
- M1-T05: Wired AppState worker execution through SolverRunner and added path_translation (5 tests) and solver_runner (3 tests) suites, all passing under cargo test --locked.
- M1-T04: Split src-tauri into library (lib.rs) and binary (main.rs), implemented Tauri IPC commands (health_check, backend_info, start_worker_probe, get_run_status) and mirror localhost-only Axum REST + WebSocket API bound strictly to 127.0.0.1:18420 (/api/v1/health, /api/v1/info, /api/v1/runs, /api/v1/runs/{run_id}, WS /api/v1/runs/{run_id}/events).
- M1-T04: Added Python physics worker entrypoint (physics/worker/main.py) with verified environment probe mode, docs/API.md, Rust ipc_roundtrip and localhost_api tests, and pytest integration test tests/integration/test_worker_launch.py.
- M1-T03: Built React + TypeScript + Vite + Tailwind CSS + Three.js desktop frontend shell in frontend/ with real startup health-probe overlay (Tauri IPC with localhost API fallback), neutral Three.js WebGL viewport host (zero placeholder designs), and 4 Vitest unit tests.
- M1-T03: Generated programmatic application icons in src-tauri/icons/, approved esbuild install script via npm install-scripts approve esbuild, and verified frontend (npm ci, npm run build, npm test) and Tauri Rust shell (cargo build --locked).
- M1-T02: Created isolated WSL `reactor_sim_v2` environment (OpenMC 0.16.0, Python 3.13.18, CoolProp 8.1.0, pytest 9.2.0, jsonschema 4.26.0, ruff 0.17.7) and exported `physics/conda-lock-linux-64.txt`, `physics/requirements.lock`, and `physics/pyproject.toml`.
- M1-T02: Installed Windows MSVC C++ Build Tools 17.14.47 (cl.exe 14.44.35207, Windows SDK 10.0.26100.0) and Rust 1.100.1 (stable-x86_64-pc-windows-msvc).
- M1-T02: Authored minimal `frontend/package.json` and `src-tauri/Cargo.toml` (zero starter templates), generated and locked `frontend/package-lock.json` and `src-tauri/Cargo.lock`.
- M1-T02: Documented all verified toolchain versions in `docs/ENVIRONMENT_LOCK.md` and updated `SOURCES.md` and `LICENSES.md`.
- M1-T01: Initialized isolated Reactor Sim v2 monorepo directory layout (`frontend/`, `src-tauri/`, `physics/`, `data/`, `tests/`, `installer/`, `docs/`, `docs/schemas/`).
- M1-T01: Added MIT `LICENSE`, `.gitignore`, `README.md`, `CHANGELOG.md`, `SOURCES.md`, and `LICENSES.md`.
