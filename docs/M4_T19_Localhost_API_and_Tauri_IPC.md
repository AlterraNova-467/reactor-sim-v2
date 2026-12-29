# M4-T19 Localhost API and Tauri IPC for M4 results

Ticket: M4-T19 (expose TH, decay heat, MWt and power-conversion results and plot data through the localhost API and Tauri IPC)
Inputs: M3-T23 run feedback; M4-T13 through M4-T17
Related rules: Rev 5 Sections 1.1, 1.4, 3.3, 3.5

## 1. Scope

M4-T19 extends the existing M3-T23 result and plot payloads. It does not add M5 pages, React components or viewer layouts.

The localhost API remains bound to `127.0.0.1:18420`. Tauri IPC commands `get_run_result` and `get_run_plot_data` return the same payloads.

Values are copied from job-folder artifacts. Missing artifacts stay absent. Cancelled runs return no results.

## 2. Job-folder artifacts read

| Artifact | Writer | Role |
| --- | --- | --- |
| `result_summary.json` `th_summary` | M4-T13 `th_runner.py`, M4-T14 `coupling_runner.py` | TH summary, temperature fields, margins, flags |
| `th_plot_data.json` | M4-T13 | Axial/radial temperature profiles and safety-margin plot data |
| `th_summary.json` | optional standalone copy | Used when present; otherwise `result_summary.th_summary` |
| `coupling_iteration_history.json` | M4-T14 | Picard iteration history plot |
| `decay_heat_result.json` | optional M4-T15 job-folder write | Decay heat, cooling time, flags. Nested `result_summary.decay_heat` is also read |
| `decay_heat_plot_data.json` | optional | Decay-heat curve plot data |
| `mwt_bounds_result.json` | optional M4-T16 job-folder write | Max operating and max safe MWt. Nested `result_summary.power_conversion` bounds are also read |
| `power_conversion_result.json` | M4-T17 | Gross MWe, net MWe, cycle, flags |

M4-T15 and M4-T16 currently return payloads from library calls and do not write dedicated job-folder files. If those files are absent, the API reports `decay_heat_available: false` and `mwt_bounds_available: false`. No decay-heat curve or MWt value is synthesized.

## 3. Result payload additions

`GET /api/v1/runs/:run_id/result` and IPC `get_run_result` add:

- `th_summary`, `th_summary_available`, `th_summary_source`
- `temperature_fields`
- `usable_for_final_margins`, `margin_usability_reasons`, `unvalidated_loop_solver`, `validity_flags`
- `mdnbr`, `mcpr`, `margins`, `safety_margins`
- `coupling_summary`, `coupling_summary_available`
- `decay_heat`, `decay_heat_available`, `cooling_time_s`
- `mwt_bounds`, `mwt_bounds_available`, `max_operating_mwt`, `max_safe_mwt`
- `power_conversion`, `power_conversion_available`, `net_MWe`, `gross_MWe`

Existing M3 fields remain: `accuracy_tier`, `verified`, `verified_reason`, `result_summary`, provenance and tally usability.

A run with only M4 result files and no `result_summary.json` still returns those M4 fields. A run with neither `result_summary.json`, parent multi-run files, nor M4 artifacts returns 409 `result_not_ready`.

## 4. Plot payload additions

`GET /api/v1/runs/:run_id/plots` and `GET /api/v1/runs/:run_id/plots/:plot_id` add:

- `temperature_profiles` from `th_plot_data.json`
- `safety_margins` from `th_plot_data.json`, otherwise TH summary margins already stored on disk
- `decay_heat_curves` from `decay_heat_plot_data.json` or a curve series already stored in `decay_heat_result.json`
- `coupling_iteration_history` from `coupling_iteration_history.json`

Unavailable series use the M3 form `{ "available": false, "reason": "..." }`.

## 5. Cancellation

Cancelled runs keep the M3-T23 rule: result and plot endpoints return 410 `run_cancelled` with `results_discarded: true`. `CANCELLABLE_OUTPUT_FILES` now includes `th_summary.json`, `th_plot_data.json`, `decay_heat_result.json`, `decay_heat_plot_data.json`, `mwt_bounds_result.json`, `power_conversion_result.json` and `power_conversion_plot_data.json`. `coupling_iteration_history.json` was already listed.

## 6. Frontend helpers

- `frontend/src/api/runFeedbackClient.ts` types the M4 result and plot fields.
- `frontend/src/api/m4ResultsClient.ts` maps those payloads for M5 consumers.
- `frontend/src/utils/m4ResultFormat.ts` surfaces flags and formats M4 plot series.

## 7. Tests

```text
cargo test --locked
npm --prefix frontend test
npx tsc --noEmit
```

## 8. Deviations / Unavailable

- M4-T15 does not write `decay_heat_result.json` in the current worker. Decay-heat curves and cooling time appear only when a job folder already contains that artifact or nested `result_summary.decay_heat`.
- M4-T16 does not write `mwt_bounds_result.json`. Bounds appear when that file exists or when `result_summary.power_conversion` already stores `max_operating` / `max_safe`.
- `src-tauri/src/main.rs` is outside the allowed-file list. No new IPC command names were added; M4 fields travel on the existing `get_run_result` and `get_run_plot_data` commands.
- `src-tauri/tests/**` is outside the allowed-file list. M4-T19 Rust tests live in `src-tauri/src/jobs/m4_results.rs`.
- M5 pages and viewer layout are not built.
