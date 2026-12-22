# M3-T21 Calibration Report: Measured Quick, Standard, and High Preset Budgets on BiggestBlackbox

Ticket: M3-T21 (Milestone 3, Checkpoint 5)
Machine: BiggestBlackbox
Record: data/calibration/preset_budgets.json (status: calibrated)
Harness: physics/neutronics/calibration.py (python -m physics.neutronics.calibration)
Record written: 2026-12-21 18:49 ET (23:49 UTC)

## 1. Scope and policy

Section 1.5 and Section 2.5 require the Quick, Standard, and High batch and particle budgets to come from measured calibration runs on BiggestBlackbox, and state that runtime targets are targets only: where a runtime target conflicts with the 6-sigma accuracy criterion or full-core 3D physics, physics accuracy wins, and any preset that cannot meet both must be flagged.

- Runtime targets: Quick 30 s, Standard 180 s, High 900 s.
- Verification criterion (Standard and High): 6 * sigma_k <= 0.0005, that is sigma_k <= 8.333e-5, together with Shannon entropy source convergence.
- Quick results are tagged screening unless they also satisfy the verification criterion.
- Shannon entropy convergence uses the M3-T08 criterion shannon_entropy_stationarity_v1 (proposed, scheduled for Nuclear engineer review in M3-T22).

All runs are live OpenMC 0.16.0 full-core 3D eigenvalue calculations on the hidden verification fixtures tests/fixtures/feasibility/ap1000_feasibility.json, bwr4_mk1_feasibility.json, and rbmk1000_feasibility.json, with ENDF/B-VIII.0, seed 1, and 16 OpenMP threads. No budgets were assumed or invented.

## 2. Measured hardware profile (BiggestBlackbox)

| Item | Measured value |
|---|---|
| CPU model | Intel(R) Core(TM) Ultra 7 255H |
| Physical cores (Windows host and WSL) | 16 |
| Logical processors (Windows host and WSL) | 16 |
| OpenMP threads used by OpenMC (-s) | 16 |
| Windows host physical memory | 31.49 GiB |
| WSL memory limit (.wslconfig memory=24GB) | 23.47 GiB |
| Kernel | 6.18.58.1-microsoft-standard-WSL2 |
| Python / OpenMC | 3.13.18 / 0.16.0 |
| GPU | NVIDIA RTX PRO 1000 Blackwell laptop GPU (rendering only; OpenMC transport is CPU-based) |
| Peak OpenMC resident memory | AP1000 about 796 MiB, BWR/4 Mk1 about 637 MiB, RBMK-1000 about 595 MiB |

Solver note: the RBMK-1000 fixture places fissionable fuel in about 1.7 percent of its source box, below the OpenMC default minimum source rejection fraction of 0.05, so source initialization fails with the default. The harness sets settings source_rejection_fraction = 0.001 for every fixture, which changes only source initialization and keeps the source definition identical across fixtures. The production model builder still uses the OpenMC default, so RBMK-1000 runs launched through the normal runner path will hit this source initialization error until the builder sets a lower fraction. This is reported for review; it was not changed in this ticket.

## 3. Measurement table

Wall-clock runtime is the full harness wall time of run_openmc_eigenvalue, including model build, OpenMC initialization, and result processing. C_stat = sigma_k * sqrt(N_active), with N_active = particles * active_batches active histories, using the OpenMC combined k-effective standard deviation. "Entropy converged" is the M3-T08 criterion evaluated at the run's own inactive batch count.

| Group | Fixture | Particles | Batches | Inactive | Active | Wall-clock runtime (s) | Active rate (particles/s) | k-eff | sigma_k | 6 sigma_k | C_stat | Entropy converged | Peak RSS (MiB) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| trajectory_20000_particles | AP1000 | 20000 | 800 | 400 | 400 | 493.20 | 33511.9 | 1.46066 | 0.000295954 | 0.00177573 | 0.8371 | True | 796.4 |
| trajectory_20000_particles | BWR/4 Mk1 | 20000 | 800 | 400 | 400 | 149.59 | 109184.0 | 1.30271 | 0.000323989 | 0.00194393 | 0.9164 | False | 637.2 |
| trajectory_20000_particles | RBMK-1000 | 20000 | 800 | 400 | 400 | 290.07 | 55641.5 | 1.21570 | 0.000321689 | 0.00193014 | 0.9099 | True | 595.0 |
| trajectory_5000_particles | AP1000 | 5000 | 800 | 400 | 400 | 141.52 | 32306.7 | 1.45832 | 0.000632796 | 0.00379677 | 0.8949 | False | 796.4 |
| trajectory_5000_particles | BWR/4 Mk1 | 5000 | 800 | 400 | 400 | 46.18 | 97133.0 | 1.30369 | 0.000616259 | 0.00369756 | 0.8715 | False | 637.2 |
| trajectory_5000_particles | RBMK-1000 | 5000 | 800 | 400 | 400 | 80.30 | 51755.6 | 1.21472 | 0.000698125 | 0.00418875 | 0.9873 | True | 595.0 |
| quick_candidate_1000_particles_435_inactive_493_batches | AP1000 | 1000 | 493 | 435 | 58 | 36.79 | 28266.5 | 1.44961 | 0.00390626 | 0.0234375 | 0.9408 | True | 796.4 |
| quick_candidate_1000_particles_435_inactive_493_batches | BWR/4 Mk1 | 1000 | 493 | 435 | 58 | 13.77 | 57591.6 | 1.30585 | 0.00360399 | 0.021624 | 0.8680 | True | 637.2 |
| quick_candidate_1000_particles_435_inactive_493_batches | RBMK-1000 | 1000 | 493 | 435 | 58 | 15.59 | 40144.9 | 1.22214 | 0.00413325 | 0.0247995 | 0.9954 | False | 595.0 |
| quick_candidate_5000_particles_126_inactive_269_batches | AP1000 | 5000 | 269 | 126 | 143 | 60.38 | 33234.8 | 1.46091 | 0.00105442 | 0.00632651 | 0.8916 | False | 796.4 |
| quick_candidate_5000_particles_126_inactive_269_batches | BWR/4 Mk1 | 5000 | 269 | 126 | 143 | 19.54 | 93926.0 | 1.30128 | 0.00119519 | 0.00717115 | 1.0106 | True | 637.1 |
| quick_candidate_5000_particles_126_inactive_269_batches | RBMK-1000 | 5000 | 269 | 126 | 143 | 29.35 | 51410.5 | 1.21433 | 0.00114153 | 0.0068492 | 0.9653 | False | 595.0 |
| quick_validation_5000_particles_126_inactive_430_batches | AP1000 | 5000 | 430 | 126 | 304 | 84.01 | 32601.0 | 1.46046 | 0.000720818 | 0.00432491 | 0.8887 | True | 796.4 |
| quick_validation_5000_particles_126_inactive_430_batches | BWR/4 Mk1 | 5000 | 430 | 126 | 304 | 26.25 | 101748.0 | 1.30272 | 0.000795134 | 0.0047708 | 0.9803 | True | 637.2 |
| quick_validation_5000_particles_126_inactive_430_batches | RBMK-1000 | 5000 | 430 | 126 | 304 | 44.57 | 52331.0 | 1.21485 | 0.000761579 | 0.00456948 | 0.9389 | True | 595.1 |

Additional probe runs at 5000 particles, 800 batches, and 126 inactive batches (one per fixture) were used to map, for each total batch count, whether the run is entropy-converged at 126 inactive batches. Their stretch results are summarized in Section 4.1.

### 3.1 Findings on Shannon entropy convergence

- At 20000 particles per batch, entropy drifts for several hundred batches on all three fixtures. BWR/4 Mk1 is the slowest: it is not converged at 400 inactive batches in its 800-batch trajectory.
- Entropy behaviour depends on particles per batch, because the entropy noise level changes. Settings that looked converged in the 400-inactive trajectories did not always hold in runs configured with the candidate inactive count.
- Runs with the same seed and inputs diverged after the inactive/active transition when the inactive batch count differed (first difference at batch 129 for the 126-inactive candidates). Candidate settings were therefore confirmed by dedicated runs configured with the candidate inactive count, and the Quick budget was confirmed by actual Quick-budget runs.
- The k-eff values of these fixtures (about 1.46 AP1000, 1.30 BWR/4 Mk1, 1.21 RBMK-1000) are as built from the fixture inputs; calibration uses them only for statistical scaling and timing.

## 4. Derived budgets

### 4.1 Quick (screening)

1. Candidate from the 20000-particle trajectories: 1000 particles, 435 inactive, 493 total batches. Validation failed: RBMK-1000 entropy unconverged, and AP1000 took 36.79 s (above 30 s).
2. Candidate from the 5000-particle, 400-inactive trajectories: 5000 particles, 126 inactive, 269 total batches. Validation failed: AP1000 and RBMK-1000 entropy unconverged (see divergence note above).
3. Probe runs at 5000 particles with 126 inactive and 800 batches: converged at 126 inactive on AP1000 for totals 179-251 and 430-800; on BWR/4 Mk1 for totals 161-183, 204-269, 282-284, and 318-800; on RBMK-1000 for totals 191-249 and 380-800. The smallest total at which all three fixtures are converged is 430.
4. Quick validation at 5000 particles, 126 inactive, 430 total (304 active): entropy converged on AP1000, BWR/4 Mk1, and RBMK-1000.

| Preset | Particles | Inactive | Active | Total | Trigger | Tier |
|---|---|---|---|---|---|---|
| Quick | 5000 | 126 | 304 | 430 | none | screening |

Measured Quick runtimes: AP1000 84.01 s, BWR/4 Mk1 26.25 s, RBMK-1000 44.57 s. Measured 6 sigma_k: AP1000 0.00432, BWR/4 Mk1 0.00477, RBMK-1000 0.00457, all above 0.0005, so Quick stays screening.

### 4.2 Standard (verification)

- Worst measured C_stat = 1.010627 (run quick_validation_final_bwr4_mk1, 143 active batches).
- Safety margin = 1 + 1 / sqrt(2 * (143 - 1)) = 1.059339.
- Design C_stat = 1.010627 * 1.059339 = 1.070596.
- Required active histories = (1.070596 / 8.33333e-5)^2 = 165,049,458.
- At 20000 particles per batch: active batches = ceil(165,049,458 / 20000) = 8253.
- Inactive batches = 437: at 20000 particles per batch, 437 inactive is stably converged on every fixture for total batch counts from 691 through the end of the 800-batch trajectories, and that stretch reaches the trajectory end, which suits runs whose std-dev trigger extends the total.
- Total batches = 437 + 8253 = 8690.
- Maximum batch cap = 437 + 2 * 8253 = 16943, giving the std-dev trigger room to double the active batches if the realized sigma_k is worse than predicted.

| Preset | Particles | Inactive | Active | Total | Max batch cap | Trigger | Tier |
|---|---|---|---|---|---|---|---|
| Standard | 20000 | 437 | 8253 | 8690 | 16943 | std_dev, sigma_k <= 8.333e-5 | verification |

### 4.3 High (verification plus all 6 reactivity coefficients)

High uses a tighter statistical margin: half the Standard 1-sigma limit, sigma_k <= 4.16667e-5 (6 * sigma_k <= 0.00025).

- Required active histories = (1.070596 / 4.16667e-5)^2 = 660,197,830.
- At 20000 particles per batch: active batches = ceil(660,197,830 / 20000) = 33010.
- Inactive batches = 437; total = 33447; maximum batch cap = 437 + 2 * 33010 = 66457.

| Preset | Particles | Inactive | Active | Total | Max batch cap | Trigger | Tier |
|---|---|---|---|---|---|---|---|
| High | 20000 | 437 | 33010 | 33447 | 66457 | std_dev, sigma_k <= 8.333e-5 (budget sized for 4.167e-5) | verification |

### 4.4 Runtime model used for Standard and High

wall_clock_s = overhead_s + seconds_per_history * batches * particles, fitted from each fixture's 20000-particle trajectory:

| Fixture | Overhead (s) | Seconds per history |
|---|---|---|
| AP1000 | 13.379 | 2.9547e-5 |
| BWR/4 Mk1 | 3.6107 | 9.0094e-6 |
| RBMK-1000 | 2.8003 | 1.7888e-5 |

Predicted runtimes:

| Preset | AP1000 | BWR/4 Mk1 | RBMK-1000 | Target |
|---|---|---|---|---|
| Quick (predicted) | 76.90 s | 22.98 s | 41.26 s | 30 s |
| Quick (measured validation) | 84.01 s | 26.25 s | 44.57 s | 30 s |
| Standard (predicted, one run) | 5148.63 s (85.8 min) | 1569.44 s (26.2 min) | 3111.76 s (51.9 min) | 180 s |
| High (predicted, one run) | 19778.47 s (5.49 h) | 6030.34 s (100.5 min) | 11968.88 s (199.5 min) | 900 s |

Standard and High were not executed at full budget because the predicted AP1000 runtimes are about 86 minutes and about 5.5 hours for a single eigenvalue run. They are validated against the measured C_stat and the measured runtime scaling, as planned for this ticket.

## 5. Flagged presets

All three presets are flagged with runtime_target_exceeded: true and accuracy_wins: true. The full accuracy-meeting budgets are kept; the 6 * sigma_k <= 0.0005 criterion was not weakened.

| Preset | Runtime target | Measured or predicted worst runtime | runtime_target_exceeded | accuracy_wins | Why accuracy wins |
|---|---|---|---|---|---|
| Quick | 30 s | measured 84.01 s (AP1000), 44.57 s (RBMK-1000) | true | true | Reliable Shannon entropy convergence on all three fixtures needs 430 batches at 5000 particles per batch; AP1000 initialization alone takes about 12-14 s. Quick remains screening. |
| Standard | 180 s | predicted 5148.63 s (AP1000) | true | true | 6 * sigma_k <= 0.0005 needs about 1.65e8 active histories on the worst measured C_stat. |
| High | 900 s | predicted 19778.47 s (AP1000, one run) | true | true | Tighter limit 6 * sigma_k <= 0.00025 needs about 6.60e8 active histories, and High also runs all 6 reactivity coefficients automatically. |

## 6. Code and tests

- physics/neutronics/calibration.py: calibration harness with CLI, hardware telemetry, peak RSS sampling, heartbeats to agent.log and live.log, entropy convergence analysis, and budget derivation.
- data/calibration/preset_budgets.json: calibrated record with hardware profile, all measurements, derived scaling constants, flags, and provenance.
- physics/neutronics/presets.py: reads calibrated budgets; exposes runtime_target_exceeded for flagged presets; custom-run toggle unchanged.
- physics/tests/test_presets_and_custom_run.py and physics/tests/test_calibration.py: calibrated-record, flag, budget-consistency, and helper tests.

## 7. Limitations for review (M3-T22)

- The Shannon entropy criterion is still the proposed M3-T08 criterion pending Nuclear engineer review; the inactive batch counts derived here depend on it.
- The Standard and High inactive count of 437 comes from 20000-particle trajectories configured with 400 inactive batches, and convergence beyond 800 total batches is inferred from the converged stretch that reaches the end of those trajectories. The std-dev trigger and max batch cap still govern termination, and an unconverged source is still flagged by the M3-T08 check at run time.
- Standard and High runtimes are predicted from measured scaling, not measured at full budget.
- The RBMK-1000 source rejection fraction issue in the production model builder (Section 2) needs a decision.

## 8. M3-T23 revision (M3-T22 review feedback, approved by Nuclear engineer and Nova)

- High preset per-run budget aligned to sigma_k <= 8.333333333333333e-5 (6*sigma_k <= 0.0005, Section 2.5), matching the Standard per-run trigger keff_trigger_std_dev. High now uses 20000 particles, 437 inactive, 8253 nominal active batches, 8690 nominal total batches, and max batch cap 16943 (previously 33010 active, 33447 total, cap 66457, sized for 4.16667e-5). High keeps includes_six_reactivity_coefficients = true, runtime_target_exceeded = true, and accuracy_wins = true. Predicted one-run High runtimes are now the Standard predictions: AP1000 5148.63 s, BWR/4 Mk1 1569.44 s, RBMK-1000 3111.76 s, before the 6 reactivity coefficient pairs.
- Standard and High settings.batches lowered to the trigger floor inactive + 500 = 937 total batches, recorded as min_active_batches_before_trigger = 500, nominal_expected_active_batches = 8253, and settings_batches_floor = 937. OpenMC checks keff_trigger only from settings.batches onward, so the previous settings.batches of 8690 prevented early stopping. trigger_max_batches stays 16943.
- Calibrated Standard and High runs resolved through resolve_run_config now have timeout_s = None (no wall-clock timeout) unless the caller passes an explicit timeout. Quick and custom runs keep the 600 s default. The previous 600 s default would have terminated every Standard and High run at 10 minutes.
- When the keff trigger is active and the run is not being paused, the runner no longer writes an explicit statepoint batch list, so OpenMC writes the final statepoint at the batch where the trigger stops (which can be past settings.batches).
- Production physics/neutronics/model_builder.py now sets settings.source_rejection_fraction = 0.001 (DEFAULT_SOURCE_REJECTION_FRACTION, fixed value, configurable per build), records it in provenance.json, and the runner classifies OpenMC source-rejection failures with a diagnostic stating that the fissionable fraction in the source box fell below source_rejection_fraction = 0.001. A live RBMK-1000 run through the production runner path completed with this setting.
- Sections 4.3 and 5 above describe the original M3-T21 High budget and are kept as the historical record; this section supersedes the High budget values.
