# M5-T01 Trade-study sweep engine, presets, Pareto frontier, and API/IPC backend

Ticket: M5-T01 (Track A, UI-free M5 backend)
Related rules: Rev 5 Sections 3.5, 0.2, 0.6, 1.1, 2.9

## 1. Scope

This ticket implements the trade-study backend only. It does not add M5 pages, React components, CSS, or layout.

The localhost API remains bound to `127.0.0.1:18420`. Tauri IPC commands return the same payloads.

Every production sweep point is a live solver evaluation. Surrogate models, interpolation, lookup tables, and preview estimates are not used.

## 2. Sweep engine

`physics/trade_studies/` provides:

- Deterministic 1D (`x_vs_y`) and 2D (`x_y_z`) grid generation
- Explicit axis bounds checks with no silent clamping
- Per-point live evaluation through OpenMC, full-core 3D TH, MWt-bound search, and paired coolant-void coefficient runs
- Per-point provenance, `accuracy_tier`, `verified_reason`, uncertainties (`sigma` on metric records), and margin flags
- `not_usable_for_final_margins` preserved verbatim when the solver supplies it
- Partial-failure recording: a failed point stays in the result with `status: "failed"` and an explicit `error`

Grid order:

- 1D: axis values sorted ascending
- 2D: first axis varies slowest, second axis varies fastest

A request must supply the design snapshot and the grid (`values` or `min_value`/`max_value`/`n_points`). Preset definitions do not invent default numeric ranges.

Live OpenMC evaluation requires explicit `run_config` fields `batches`, `inactive`, `particles`, and `seed`. TH and MWt presets also require explicit `th_inputs`. Missing inputs fail the affected point or the request; they are not defaulted.

Cancellation is cooperative. The runner checks `<jobs_root>/trade_studies/<study_id>/.cancel_request` between points. Remaining points are recorded with `status: "cancelled"`.

CLI:

```text
python -m physics.trade_studies presets
python -m physics.trade_studies validate --request request.json
python -m physics.trade_studies pareto --request pareto.json
python -m physics.trade_studies run --request request.json --jobs-root jobs --study-id study1
python -m physics.trade_studies cancel --jobs-root jobs --study-id study1
python -m physics.trade_studies rpc
```

`rpc` reads one JSON command object from stdin and writes one JSON result to stdout.

## 3. Preset registry

| Preset | Status | Varied parameter | Reported metrics | Live solvers |
| --- | --- | --- | --- | --- |
| `keff_vs_enrichment` | enabled | `enrichment_wt_pct` | `k_eff` | OpenMC eigenvalue |
| `control_elements_vs_keff` | enabled | `rod_position` | `k_eff` | OpenMC eigenvalue |
| `mwt_vs_enrichment` | enabled | `enrichment_wt_pct` | `mwt` | OpenMC, TH, MWt bounds |
| `max_power_vs_core_size` | enabled | `active_height_cm` | `max_power_mwt` | OpenMC, TH, MWt bounds |
| `dnbr_peak_temp_vs_power` | enabled | `thermal_power_mwt` | `mdnbr`, `peak_fuel_temperature_K` | OpenMC, TH |
| `void_worth_vs_moderator_ratio` | enabled | `pitch_cm` | `void_worth_dk_over_k`, `moderator_to_fuel_ratio` | paired OpenMC void runs |
| `lifetime_vs_enrichment` | disabled | `enrichment_wt_pct` | `lifetime` | none in v2.0 |

`lifetime_vs_enrichment` is registered with `enabled: false`, `status: "disabled"`, and `reason: "Later - v2.1 Depletion"`. Validation and execution refuse the preset with `error_code: "preset_disabled"` and write no fabricated lifetime values.

## 4. Pareto frontier math

`compute_pareto_frontier` supports two or more objectives. Each objective is `maximize` or `minimize`.

A valid point `i` is dominated when another valid point `j` is at least as good on every objective and strictly better on at least one.

Rules:

- Failed, cancelled, skipped, or invalid points are excluded and flagged. They are never marked Pareto-optimal.
- Non-finite or missing objective values are excluded and flagged.
- Identical objective vectors are ties. Tied points remain mutually non-dominated.
- Frontier indices are reported in ascending original-point order.
- A single valid point is Pareto-optimal.
- If every point is excluded, the frontier is empty.

## 5. JSON Schema

`docs/schemas/trade_study_result.schema.json` describes the sweep result: preset metadata, axes, per-point inputs, metrics, uncertainties, accuracy tier, provenance, validity flags, Pareto flags, and the frontier summary.

## 6. Localhost API

- `GET /api/v1/trade-studies/presets`
- `POST /api/v1/trade-studies/pareto` — body `{ "points": [...], "objectives": [...] }`
- `POST /api/v1/trade-studies/validate`
- `POST /api/v1/trade-studies/run` — body `{ "study_id"?: "...", "request": { ... } }` returns HTTP 202
- `GET /api/v1/trade-studies/{study_id}`
- `GET /api/v1/trade-studies/{study_id}/result`
- `POST /api/v1/trade-studies/{study_id}/cancel`

Error body: `{ error, error_code, study_id?, details? }`.

The Rust backend launches `python -m physics.trade_studies rpc` through the same cross-platform runner selection as `solver_runner.rs`. Linux uses the native interpreter from `REACTOR_SIM_V2_PYTHON` or `resolve_native_python`, which rejects Microsoft Store `WindowsApps` stubs. Windows uses `wsl.exe` with the locked WSL interpreter `/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python`. Repo, `PYTHONPATH`, working directory, and `jobs_root` paths are translated to `/mnt/<drive>/...` before the WSL process starts. The request JSON is sent on stdin. Python writes `request.json` and `trade_study_result.json` under the translated `jobs_root`; Rust reads those files from the host `jobs_root`. If the subprocess fails, the background thread records the error in `status.json`.

## 7. Tauri IPC commands

- `list_trade_study_presets()`
- `compute_trade_study_pareto(points, objectives)`
- `validate_trade_study(request)`
- `run_trade_study(request, studyId?)`
- `get_trade_study(studyId)`
- `get_trade_study_result(studyId)`
- `cancel_trade_study(studyId)`

## 8. Frontend client

`frontend/src/api/tradeStudyClient.ts` provides typed helpers over HTTP or Tauri IPC. Unit tests live in `frontend/src/api/tradeStudyClient.test.ts`. No UI components are included.

## 9. Verification

Commands:

```text
pytest physics/tests/test_m5_t01_pareto.py physics/tests/test_m5_t01_engine.py
ruff check physics tests data
python data/schema_validator.py
cargo test --manifest-path src-tauri/Cargo.toml --locked
cargo clippy --manifest-path src-tauri/Cargo.toml --locked -- -D warnings
npm --prefix frontend run build
npm --prefix frontend test
```

Results recorded for this ticket:

- `pytest physics/tests/test_m5_t01_*.py`: 19 passed
- `ruff check physics tests data`: passed
- `python data/schema_validator.py`: provenance scan passed (79 JSON files)
- `cargo test --manifest-path src-tauri/Cargo.toml --locked`: passed, including 5 trade-study integration tests
- `cargo clippy --manifest-path src-tauri/Cargo.toml --locked -- -D warnings`: passed
- `npm --prefix frontend run build`: passed
- `npm --prefix frontend test`: 41 passed, including 4 tradeStudyClient tests
