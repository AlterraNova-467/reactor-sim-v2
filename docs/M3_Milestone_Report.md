# Reactor Sim v2 - M3 Milestone Report (OpenMC 3D Neutronics and Reactivity Suite)

Prepared by: Reactor Sim v2 Builder
Supervisor: Nova
Physics and provenance reviewer: Nuclear engineer (read-only)
Source of truth: /workspace/rsq-builder-spec/Reactor_Sim_v2_Builders_Instructions.pdf (Rev 5 / Builder-Ready), Sections 0.9, 2.5, 4.2 M3, and Playbook P.8
Date: December 21, 2026
Branch: ticket/M3-T24 (branched from ticket/M3-T23 at 9388e64)
Base: main and origin/main at f6c2f24 (Checkpoint 5, M3-T21), untouched by this ticket

## 1. Executive summary

Milestone 3 (OpenMC 3D Neutronics and Reactivity Suite) is implemented on sequential local ticket branches on BiggestBlackbox. The complete M3 exit-check suite passes with 0 failures (Section 3), and every item of the Rev 5 Section 4.2 M3 exit check has recorded evidence (Section 4).

Nuclear engineer completed the M3-T22 read-only physics and provenance review on main at f6c2f24 (review package SHA-256 26d8e8853a2bd4a0fecbdfc5939e02da73a1e26bb70f3af5098fbb6356857ba5): 10 items approved and 3 items approved with changes. Nova gave the final sign-off on the M3-T08 Shannon entropy criterion and the M3-T11 advisory tally uncertainty thresholds, decided that the High preset per-run budget aligns to sigma_k <= 8.333e-5, and approved all M3-T22 changes. All requested changes were applied in commit 53b3239, and the live run feedback API and IPC ticket scope was delivered in commit 9388e64 (Section 5).

Held item: M3-T25 (M2-T21 weapons-limit enforcement rules W1-W5) remains blocked_on_gate_4, awaiting Astra's Gate 4 sign-off on the M2-T21 proposal. No other M3 ticket depends on M3-T25 (Section 6).

No merge to main and no git push were performed by M3-T24. main and origin/main remain at f6c2f24 until Nova approves the M3 closeout.

## 2. Completed tickets (M3-T01 through M3-T24)

Commit hashes are taken from git log on ticket/M3-T24. History from the M2 exit record 9727cca to 9388e64 is linear (no merge commits), and every M3 ticket branch tip from ticket/M3-T01 through ticket/M3-T23 is an ancestor of ticket/M3-T24.

| Ticket | Branch | Commit | Scope | Status |
|---|---|---|---|---|
| M3-T01 | ticket/M3-T01 | 3b6243d | Explicit interior_fill for annular channels and RBMK-1000 bore coolant (Nuclear engineer watch item G2) | done |
| M3-T02 | ticket/M3-T02 | 2344c6d | Cylindrical clipping for rectangular lattices and radial-layer corner checks (G4/A2) | done |
| M3-T03 | ticket/M3-T03 | 749a4d1 | BWR square-annulus channel box wall (B1) and explicit top/bottom-entry control insertion (B4) | done |
| M3-T04 | ticket/M3-T04 | 2c5ce76 | Full-core 3D OpenMC model builder and job-folder XML writer | done |
| M3-T05 | ticket/M3-T05 | f55ce37 | Ordered pre-run gate registry for existing M2 checks with extensible rule interface | done |
| M3-T06 | ticket/M3-T06 | 77a2c02 | Serial job queue and multi-run job orchestration | done |
| M3-T07 | ticket/M3-T07 | 6a00f59 | OpenMC 0.16.0 eigenvalue runner with live events, Pause/Resume checkpoints, Cancel, and error reporting | done |
| M3-T08 | ticket/M3-T08 | 5d86ee8 | Shannon entropy convergence check, unconverged_source warning, float64 plot data | done |
| M3-T09 | ticket/M3-T09 | c909909 | 6-sigma std-dev trigger, max batch cap, float64 storage, uncertainty-tied k-eff display | done |
| M3-T10 | ticket/M3-T10 | ee546a9 | Quick/Standard/High preset registry (calibration_pending until M3-T21) and custom-run toggle | done |
| M3-T11 | ticket/M3-T11 | 972b5b2 | Pin/cell/assembly power, 3D mesh flux and heating, radial/axial profiles, power normalization, tally_summary schema | done |
| M3-T12 | ticket/M3-T12 | c74b7a9 | Core flux energy spectrum group structures and lethargy flux | done |
| M3-T13 | ticket/M3-T13 | d0fb861, 4431dab | Peaking factors F_xy, F_dH, F_z, 3D F_Q with correlated 1-sigma uncertainties and hot-pin q'(z); 4431dab switched pin power and hot-pin q'(z) tallies to true per-physical-pin-instance filtering (M3-T11/M3-T13) | done |
| M3-T14 | ticket/M3-T14 | 4b0aa0c | Explicit accuracy_tier across single/multi-run results, tally summaries, and result_summary schema, no silent upgrades (branch ticket/M3-T14 tip is 4431dab) | done |
| M3-T15 | ticket/M3-T15 | 89e39d3 | All 6 reactivity coefficients by exact paired OpenMC runs | done |
| M3-T16 | ticket/M3-T16 | 26de594 | Control curve sweeps ARO to ARI, integral/differential worth curves, k-range bar, N-1 shutdown margin parity, PNG/SVG plot data | done |
| M3-T17 | ticket/M3-T17 | 587a0d7 | Criticality search over enrichment, rod position, drum angle, core size, and boron, via live OpenMC runs through SerialJobQueue | done |
| M3-T18 | ticket/M3-T18 | db8fe3e | Moderator-to-fuel and reflector sizing optimizers, sensitivity sweeps, optimizer toggle reactivity, via live OpenMC runs | done |
| M3-T19 | ticket/M3-T19 | 0275235 | Two-library k-eff sensitivity (ENDF/B-VIII.0 vs ENDF/B-VII.1) with significance judgment and worst-case selection | done |
| M3-T20 | ticket/M3-T20 | cb12514 | Coupled neutron-photon shielding out to the external building, ICRP-116 AP dose-rate tallies, (r, z) heatmap data | done |
| M3-T21 | ticket/M3-T21 | f6c2f24 | Measured preset calibration on BiggestBlackbox, calibrated budgets, calibration report | done |
| M3-T22 | (read-only review) | none of its own; outcome recorded in 9388e64 (docs/M3_T22_Review_Outcome.md) | Nuclear engineer read-only review of M3 criteria and results | done |
| M3-T23 | ticket/M3-T23 | 53b3239, 9388e64 | 53b3239: approved M3-T22 physics review feedback; 9388e64: live run progress, results and plot data through the localhost API and Tauri IPC from events.jsonl | done |
| M3-T24 | ticket/M3-T24 | this report's commit | M3 exit check, CHANGELOG Milestone 3 section, and this milestone report | in_review (awaiting Nova M3 closeout approval; no merge, no push) |
| M3-T25 | none | none | M2-T21 weapons-limit enforcement rules W1-W5 | blocked (blocked_on_gate_4) |

Note on M3-T23 scope: tickets.json and M3_Ticket_Plan.md title M3-T23 "Live run progress, results and plot data via API and events stream". Nova's clearance after the M3-T22 review also assigned the approved review feedback to M3-T23. Both scopes were delivered on ticket/M3-T23, as two commits (53b3239 review feedback, 9388e64 live feedback API/IPC).

## 3. M3 exit check verification suite (ticket/M3-T24, HEAD 9388e64 before this commit)

All commands were run on BiggestBlackbox. Windows commands used cargo and npm from C:\Users\drewm\.cargo\bin and C:\Program Files\nodejs; Python commands ran in the WSL Ubuntu reactor_sim_v2 environment (Python 3.13.18, OpenMC 0.16.0).

| # | Check | Location | Result | Exit code |
|---|---|---|---|---|
| 1 | cargo test --locked -j 2 | src-tauri | 38 passed, 0 failed (lib 4, ipc_roundtrip 2, job_folder 3, lifecycle 3, localhost_api 2, path_translation 5, pause_resume 2, resources 3, run_feedback 5, shutdown_terminates_workers 1, solver_adapter 1, solver_runner 3, wakelock 1, watchdog 1, worker_restart 2) | 0 |
| 2 | cargo clippy --locked -- -D warnings | src-tauri | clean, 0 warnings | 0 |
| 3 | npm run build (tsc --noEmit && vite build) | frontend | built successfully, 40 modules transformed (Vite chunk-size advisory only, not an error) | 0 |
| 4 | npx vitest run | frontend | 5 test files passed, 24 tests passed, 0 failed (vitest 3.2.7) | 0 |
| 5 | ruff check physics tests data | WSL reactor_sim_v2 | All checks passed | 0 |
| 6 | python data/schema_validator.py | WSL reactor_sim_v2 | 73 JSON files scanned; provenance scan passed | 0 |
| 7 | python data/nuclear_data/verify_manifest.py | WSL reactor_sim_v2 | Manifest verified cleanly (data/nuclear_data_manifest.json) | 0 |
| 8 | python -m pytest tests physics/tests -q | WSL reactor_sim_v2 | 481 passed, 1 skipped, 0 failed (280.79 s). The skip is tests/test_provenance.py:293, which requires cargo on PATH; cargo test is run separately as check 1 | 0 |
| 9 | Zero-emoji scan | repo-wide | 0 emoji code points in 31 changed text files in f6c2f24..HEAD and in all 301 tracked text files (306 tracked files, 5 binary icons skipped) | n/a |
| 10 | Zero-starter-template check | repo-wide | tests/test_no_templates.py 3 passed; no template or starter file names among tracked files; the 8 text matches for template terms are statements that no starter templates exist or fixture flags "starter_template": false | n/a |
| 11 | v1-isolation check | repo-wide | 0 changed files in f6c2f24..HEAD reference v1. Repo-wide, the only v1 reference is the documentation statement in docs/ENVIRONMENT_LOCK.md:43 that the pre-existing v1 environment was not modified or reused; the two "No reactor design loaded" UI strings are not v1 references. No source file references the v1 project folder or the v1 conda environment; the Rust worker launches /home/drewm/miniforge3/envs/reactor_sim_v2/bin/python. No v1 path was accessed by this ticket | n/a |

Targeted suite counts from the same run (python -m pytest with -k, all passed): shannon_entropy 4, six_sigma 5 in test_six_sigma_trigger.py, presets_and_custom 7, flux_spectrum 11, peaking 3, reactivity_coefficients 7, control_sweeps 6, library_sensitivity 22, shielding_and_dose 12, calibration 12, model_build 12, accuracy_tier 6, no_templates 3.

## 4. Rev 5 Section 4.2 M3 exit-check evidence

Section 4.2 M3 exit check: "entropy and 6-sigma Unverified flags work; the coefficient suite runs on High; two-library sensitivity runs on both libraries; dose-rate tallies and heatmap are produced; the calibration report is logged."

| Exit-check item | Evidence | Status |
|---|---|---|
| Entropy Unverified flags work | physics/neutronics/entropy.py implements shannon_entropy_stationarity_v1 (approved by Nuclear engineer and Nova in M3-T22). physics/tests/test_shannon_entropy.py: test_drifting_entropy_flags_unconverged_and_blocks_margins and test_insufficient_inactive_batches_flags_unconverged set verified.value = false and block final margins; test_live_openmc_unconverged_warning_and_float64_plot_data passes on live OpenMC 0.16.0. 4 of 4 passed | pass |
| 6-sigma Unverified flags work | physics/tests/test_six_sigma_trigger.py: test_verification_gate_requires_both_convergence_and_six_sigma, test_live_openmc_trigger_reached_stops_before_max_batch_cap, and test_live_openmc_max_batch_cap_reached_marks_unverified; k-eff display never exceeds supported digits. 5 of 5 passed. physics/tests/test_model_build.py::test_live_openmc_standard_style_trigger_extends_past_batches_floor confirms the M3-T23 trigger floor lets keff_trigger early-stop | pass |
| Coefficient suite runs on High | physics/neutronics/coefficients.py ALL_COEFFICIENTS = fuel_doppler, moderator_temperature, coolant_void, reflector_worth, control_worth, shutdown_margin. test_preset_defaults_high_auto_vs_quick_standard_checkboxes asserts CoefficientSuiteConfig.for_preset("high") selects all 6 while Quick and Standard default to unselected and remain selectable. test_suite_all_six_coefficients_and_accuracy_tier_rollup_no_silent_upgrade and test_live_openmc_paired_coefficients_via_serial_job_queue pass. data/calibration/preset_budgets.json High keeps includes_six_reactivity_coefficients = true. 7 of 7 passed | pass |
| Two-library sensitivity on ENDF/B-VIII.0 and ENDF/B-VII.1 | physics/neutronics/library_sensitivity.py verifies both libraries against data/nuclear_data_manifest.json before use, runs identical core, settings and seed through SerialJobQueue, records library provenance, judges significance against the combined uncertainty, and selects the worst case when not significant. physics/tests/test_library_sensitivity.py 22 of 22 passed, including test_two_library_manifest_verification_passes_for_both_libraries and test_live_openmc_two_library_sensitivity | pass |
| Coupled n-gamma ICRP-116 AP dose tallies and (r, z) heatmap | physics/neutronics/shielding.py runs coupled neutron-photon transport out to the external building, tallies dose rates outside the vessel, outside the biological shield, and at the external building with ICRP-116 (2010) AP flux-to-dose coefficients (doi:10.1016/j.icrp.2011.10.001), and writes radial (r, z) heatmap data to shielding_heatmap_data.json. physics/tests/test_shielding_and_dose.py 12 of 12 passed, including test_live_openmc_coupled_neutron_photon_shielding_dose and the coefficient integrity tests | pass |
| Measured calibration report logged, with M3-T23 revision | docs/M3_T21_Calibration_Report.md (mirrored to C:\Users\drewm\Projects\Reactor_Sim_v2_Comms\M3_T21_Calibration_Report.md and /workspace/rsq-comms/M3_T21_Calibration_Report.md) records live OpenMC 0.16.0 measurements on the hidden AP1000, BWR/4 Mk1 and RBMK-1000 fixtures. Section 8 records the M3-T23 revision: High aligned to sigma_k <= 8.333e-5 (20000 particles, 437 inactive, 8253 nominal active, 8690 nominal total, cap 16943), Standard and High settings.batches floor 937 (inactive + 500), no default timeout for calibrated Standard and High runs, final statepoint written for trigger runs, and production source_rejection_fraction = 0.001. data/calibration/preset_budgets.json: Quick 5000 particles, 126 inactive, 304 active, 430 total (screening); Standard and High 20000 particles, 437 inactive, 8253 nominal active, cap 16943; all runtime_target_exceeded = true and accuracy_wins = true. physics/tests/test_calibration.py 12 of 12 and test_presets_and_custom_run.py 7 of 7 passed | pass |
| Live API/IPC progress, results and 5 plot series from events.jsonl, cancel discards results | src-tauri/src/jobs/feedback.rs, api.rs and ipc.rs expose progress (stage, elapsed, ETA, current k-eff, hardware usage when emitted, queue position, warnings and errors), result payloads (k_eff_display, accuracy_tier, verified and verified_reason) and plot data for keff_by_batch, shannon_entropy_by_batch, power_profiles, flux_spectrum and control_worth_curves for SVG and PNG export. cargo test run_feedback 5 of 5 passed: progress_is_read_from_events_jsonl, queued_runs_report_queue_position, result_payload_carries_keff_display_tier_and_verified_reason, plot_data_exposes_all_five_series, cancel_discards_results_and_refuses_result_and_plot_payloads. vitest runFeedbackClient.test.ts 5 passed and plotDataFormat.test.ts 7 passed | pass |

## 5. Review sign-offs

### 5.1 M3-T22 Nuclear engineer read-only review (13 items)

Reviewed main at f6c2f24; package SHA-256 26d8e8853a2bd4a0fecbdfc5939e02da73a1e26bb70f3af5098fbb6356857ba5 verified; repository reviewed strictly read-only. Full record: docs/M3_T22_Review_Outcome.md.

| Item | Subject | Outcome |
|---|---|---|
| 1 | M3-T08 Shannon entropy criterion (shannon_entropy_stationarity_v1) | approved |
| 2 | M3-T11 tally uncertainty thresholds (advisory with warning flags and badges) | approved |
| 3 | M3-T12 spectrum group structures and 1e-5 eV lethargy clamp | approved with changes (applied in 53b3239) |
| 4 | M3-T13 peaking factors and hot-pin q'(z) | approved |
| 5 | M3-T15 six reactivity coefficients and N-1 SDM | approved |
| 6 | M3-T16 control sweeps, k-range bar and N-1 parity | approved |
| 7 | M3-T17 and M3-T18 criticality search and optimizers | approved |
| 8 | M3-T19 two-library significance rule and worst-case selection | approved |
| 9 | M3-T19 ENDF/B-VII.1 nuclide reconciliation (O-18 to O-16 in both libraries, natural carbon to C0) | approved |
| 10 | M3-T20 ICRP-116 (2010) AP dose-coefficient citation and provenance | approved |
| 11 | M3-T20 shielding dose locations, power normalization, units and compact fixture note | approved |
| 12 | M3-T21 calibrated preset budgets, accuracy_wins, 437 inactive and predicted runtimes | approved with changes (applied in 53b3239) |
| 13 | Production model_builder.py source_rejection_fraction | approved with changes (applied in 53b3239) |

### 5.2 Nova final sign-offs and decisions

- M3-T08 (shannon_entropy_stationarity_v1): final sign-off approved.
- M3-T11: advisory tally uncertainty thresholds with explicit warning flags and badges, not a hard gate on verified.value: approved.
- High preset sigma_k: align High's per-run budget to sigma_k <= 8.333e-5 (6 * sigma_k <= 0.0005, Section 2.5), matching the Standard per-run trigger, while High automatically runs all 6 reactivity coefficients.
- All three M3-T22 change items approved for M3-T23 and applied in 53b3239:
  - spectrum.py clamps only e_lo == 0.0 and validates that every upper edge exceeds its effective lower edge; presets.py derives its group-structure list from spectrum SUPPORTED_GROUP_STRUCTURES.
  - Standard and High timeout_s defaults to None unless explicitly set; settings.batches lowered to the floor 937 (437 inactive + 500) with trigger_max_batches kept at 16943.
  - Production model_builder.py sets source_rejection_fraction = 0.001, recorded in provenance.json, with a source-rejection failure diagnostic.
  - Stale C0 comment in test_library_sensitivity.py corrected; delta_rho = rho(pert) - rho(ref) sign convention documented in coefficients.py.

## 6. Held items

| Ticket | Status | Reason |
|---|---|---|
| M3-T25 | blocked (blocked_on_gate_4) | Held until Astra grants Gate 4 sign-off on the M2-T21 weapons-limit proposal. No weapons-limit enforcement code has been written. No other M3 ticket depends on M3-T25, and M3-T24 does not wait for it; M3-T25 is implemented only after Gate 4 clears. |

## 7. Open issues and handoff notes for M4 and M5

1. Merge gate: ticket/M3-T24 is not merged to main and not pushed. Merge (fast-forward main to ticket/M3-T24 and push origin/main) only after Nova approves the M3 closeout.
2. IPC command registration: src-tauri/src/main.rs registers the M3-T23 commands get_run_progress, get_run_events, get_run_result and get_run_plot_data in tauri::generate_handler! alongside the earlier commands. The localhost API mirrors them at /api/v1/runs/:run_id/progress, /events/snapshot, /result, /plots and /plots/:plot_id on 127.0.0.1:18420. M5 run control and plot pages should consume these through frontend/src/api/runFeedbackClient.ts and frontend/src/utils/plotDataFormat.ts; no M5 page is built in M3.
3. Worker telemetry fields for M5: progress hardware_usage is filled only from hardware fields present in events.jsonl (cpu_percent, cpu_usage_percent, memory_rss_mb, ram_used_mb, memory_percent, gpu_percent, gpu_memory_mb, threads). The eigenvalue runner heartbeat currently emits only elapsed_s and last_batch, so hardware_usage is null unless a worker emits those fields. If M5 must display live CPU, RAM or GPU usage, the worker should emit those fields in heartbeat payloads; eta_s falls back to elapsed * (100 - progress_pct) / progress_pct when the worker does not emit eta_s.
4. q'(z) kW/m hot-pin handoff for M4: physics/neutronics/peaking.py exports the hot-pin axial linear heat generation rate q'(z) in kW/m with 1-sigma uncertainties and peak_lhgr, computed on true per-physical-pin instances (4431dab), gated by usable_for_final_margins when a run is unconverged or Unverified. This is ready for the M4 full-core 3D thermal-hydraulics coupling. M4 correlations still require Nuclear engineer approval before coding.
5. Calibration limitations carried forward: Standard and High inactive 437 is inferred from converged stretches reaching the end of the 800-batch trajectories; Standard and High runtimes are predicted from measured scaling, not measured at full budget. The runtime std-dev trigger, max batch cap, and run-time M3-T08 entropy check still govern each run.
6. data/calibration/preset_budgets.json still carries accuracy_criterion.shannon_entropy_criterion_review_status = "proposed_for_m3_t22_review" although the criterion was approved in M3-T22; this is a stale metadata label only and does not affect budgets or run behavior. It can be updated in a later ticket if Nova wants it.
7. M3-T25 remains blocked on Gate 4 (Section 6).
