# M3-T22 Review Outcome: Nuclear Engineer Read-Only Physics and Provenance Sign-Off

Recorded by: Reactor Sim v2 Builder
Reviewer: Nuclear engineer (strictly read-only physics and provenance review)
Supervisor and final approver: Nova
Review package: C:\Users\drewm\Projects\Reactor_Sim_v2_Comms\M3_T22_Physics_Review_Package.md
Review package SHA-256: 26d8e8853a2bd4a0fecbdfc5939e02da73a1e26bb70f3af5098fbb6356857ba5
Reviewed revision: main at f6c2f24 (Checkpoint 5, fast-forward merged from db8fe3e and pushed to origin/main)
Requested changes applied in: commit 53b3239 on branch ticket/M3-T23
Date recorded: December 21, 2026

## Overall outcome

Nuclear engineer completed the read-only physics and provenance sign-off on main at f6c2f24 and verified the review package SHA-256 above. The repository was reviewed strictly read-only, with zero files modified by the reviewer.

- 10 items approved: Items 1, 2, 4, 5, 6, 7, 8, 9, 10 and 11.
- 3 items approved with changes: Items 3, 12 and 13. All requested changes were actionable and were applied in commit 53b3239.
- Item 1 (M3-T08 Shannon entropy criterion) was approved by Nuclear engineer and forwarded to Nova, who gave the final sign-off.

Nova then approved M3-T08 and M3-T11, decided the High preset sigma_k alignment, and approved all M3-T22 changes for implementation.

## Nuclear engineer item-by-item sign-off

### Item 1. M3-T08 Shannon entropy criterion (shannon_entropy_stationarity_v1): approved

Ready for Nova's final sign-off. Verified in physics/neutronics/entropy.py: batch guards (at least 5 inactive and at least 5 active batches), finite positive H[b], second-half active reference with sigma_eff = max(sigma_ref, 1e-4), tail window max(3, min(5, inactive // 2)), 2.0 * sigma_eff offset and OLS trend guard, relative offset rel_offset <= 0.02, and verified.value = false with blocked_from_final_margins when unconverged.

### Item 2. M3-T11 tally uncertainty thresholds (tally_uncertainty_thresholds_v1): approved

Keep advisory with explicit warning flags and badges; do not enforce as a hard gate on verified.value. Verified in docs/M3_T11_Tally_Uncertainty_Thresholds_Proposal.md and physics/neutronics/tallies.py: 0.25 percent core kappa-fission, 1.0 percent assembly, axial and radial, 2.0 percent pin or cell, 3.0 percent 3D mesh, 5.0 percent populated spectrum groups; exact 2019 SI EV_TO_JOULES = 1.602176634e-19. Peripheral low-power pins and tail spectrum bins can exceed 2 percent or 5 percent even on valid 6-sigma runs, so advisory per-tally warnings are the right behavior.

### Item 3. M3-T12 spectrum group structures and 1e-5 eV lethargy clamp: approved with changes

Built-in structures, defaults (SHEM-361 for Standard, High and custom; CASMO-70 for Quick) and float64 E*phi(E) are sound. Two fixes requested:
- physics/neutronics/spectrum.py:185: np.maximum(e_lo, LETHARGY_LOWER_CLAMP_EV) clamped non-zero custom edges below 1e-5 eV, causing negative or zero ln(e_hi / e_lo_eff) for sub-1e-5 eV custom bins. Clamp only e_lo == 0.0 (np.where(e_lo == 0.0, LETHARGY_LOWER_CLAMP_EV, e_lo)) and assert np.all(e_hi > e_lo_eff).
- physics/neutronics/presets.py:40-54: VALID_SPECTRUM_GROUP_STRUCTURES omitted ECCO-33 and listed 6 unsupported names (CASMO-4/8/16/25/40, WIMS-69). Import SUPPORTED_GROUP_STRUCTURES from physics.neutronics.spectrum as the single source of truth.

### Item 4. M3-T13 peaking factors and hot-pin q'(z): approved

Verified CellInstanceFilter (exclude_zeros=False) for F_dH, CellInstanceFilter x axial MeshFilter for true 3D F_Q, exact correlated ratio 1-sigma propagation, q'(z) in kW/m, and usable_for_final_margins gating in physics/neutronics/peaking.py and tallies.py.

### Item 5. M3-T15 six reactivity coefficients and N-1 SDM: approved

Verified all 6 paired OpenMC perturbations (+300 K Doppler, +50 K moderator with density and S(alpha,beta), +10 percent and full void, reflector worth, control worth, N-1 SDM = (1 - k)/k), top_entry, bottom_entry and rotating_drum handling, exact uncertainty propagation, and 2-sigma significance on both z-scores in physics/neutronics/coefficients.py. Minor UI note: keep the delta_rho = rho(pert) - rho(ref) sign convention clearly labeled in reports.

### Item 6. M3-T16 control sweeps, k-range bar and N-1 parity: approved

Verified shared-ARO covariance term in differential dk/k uncertainty, exact 1/k_(i-1) - 1/k_i for delta_rho, k_range_bar, and direct reuse of coefficients.py for N-1 parity in physics/neutronics/control_sweeps.py.

### Item 7. M3-T17 and M3-T18 criticality search and optimizers: approved

Verified live OpenMC via SerialJobQueue, zero precomputed tables, and the criticality search tolerance max(0.001, 2 * sigma_k), together with the optimizer definitions listed in the review package.

### Item 8. M3-T19 two-library significance rule and worst-case selection: approved

Verified delta_k, delta_rho, sigma_delta_rho, |delta_k| > 2 * sigma_delta_k, and conservative worst-case selection in physics/neutronics/library_sensitivity.py.

### Item 9. M3-T19 ENDF/B-VII.1 nuclide reconciliation: approved

Verified apply_nuclide_mapping conserves total atoms and preserves every unmapped nuclide's atom density across wo, ao and atom/b-cm inputs. O-18 -> O-16 in both libraries (below 1 pcm effect, like-for-like) and natural carbon -> C0 in ENDF/B-VII.1, with a fail-fast error on missing targets, are physically sound.

### Item 10. M3-T20 ICRP-116 (2010) AP dose-coefficient citation and provenance: approved

Verified exact citation (doi:10.1016/j.icrp.2011.10.001, Annex A Tables A.1 and A.5, 55 photon and 68 neutron points) and OpenMC 0.16.0 provenance hashes in data/shielding/flux_to_dose_coefficients.json and SOURCES.md.

### Item 11. M3-T20 shielding dose locations, power normalization, units and compact fixture note: approved

Verified S = P_th / (kappa_fission * 1.602176634e-19), volume division, pSv/s -> Sv/h, mSv/h, mrem/h, quadrature uncertainties, and (n_z, n_r) cylindrical mesh reshape in physics/neutronics/shielding.py. Compact shared-cell fixture note acknowledged.

### Item 12. M3-T21 calibrated preset budgets, accuracy_wins, 437 inactive and predicted runtimes: approved with changes

Three issues requested:
- Critical (runner.py:108 and presets.py:257-268): EigenvalueRunConfig.timeout_s defaults to 600.0 s and is not overridden in resolve_run_config, which would kill every Standard (1,569-5,149 s) and High (6,030-19,778 s) run at 10 minutes. Override or disable timeout_s (or scale from max-cap predicted runtime) for calibrated verification presets.
- High (presets.py:257-268 and model_builder.py:397, 421-427): setting settings.batches to the worst-case total (8690 / 33447) defeats OpenMC keff_trigger early stopping, since settings.batches is the minimum batch count before the trigger is checked. Set settings.batches to a lower minimum floor (for example inactive + 500 or inactive + 1000) while keeping trigger_max_batches = 16943 and recording the nominal expected active batches in metadata.
- High (preset_budgets.json and presets.py:266): High sized active_batches = 33010 for sigma_k <= 4.1667e-5 (4x histories, about 5.5 hours per AP1000 run, more than 50 hours for the 6-coefficient suite), while presets.py:266 still passed keff_trigger_std_dev = 8.333e-5. Section 2.5 specifies 6 * sigma_k <= 0.0005 (sigma_k <= 8.333e-5) for both Standard and High; High's distinction is the automatic 6 reactivity coefficients. Recommended aligning High's per-run budget to 8.333e-5 (matching Standard's per-run trigger and lower batches floor); if Nova explicitly wanted 4.1667e-5 on High, pass 4.1667e-5 to keff_trigger_std_dev so trigger and budget match.

### Item 13. Production model_builder.py source_rejection_fraction: approved with changes

Approve fixed 0.001 (not an adaptive rule). In OpenMC, source_rejection_fraction is purely a batch-0 abort threshold; lowering 0.05 -> 0.001 adds zero extra work on high-fuel-fraction cores and does not alter transport or tallies. Record source_rejection_fraction = 0.001 in provenance.json and emit a clear diagnostic if a core still fails below 0.001.

## Nova decisions and final sign-offs

1. Final sign-off: M3-T08 (shannon_entropy_stationarity_v1) and M3-T11 (advisory tally uncertainty thresholds with explicit warning flags and badges, not a hard gate on verified.value) are both approved.
2. High preset sigma_k: align High's per-run budget to sigma_k <= 8.333e-5 (6 * sigma_k <= 0.0005, per Section 2.5 and Nuclear engineer's recommendation), matching presets.py:266, while High automatically runs all 6 reactivity coefficients (keeping runtimes above 50 hours off the table).
3. All three M3-T22 change items approved for implementation:
   - spectrum.py:185 (e_lo == 0.0 clamp plus np.all(e_hi > e_lo_eff)) and presets.py importing SUPPORTED_GROUP_STRUCTURES.
   - Disable or override the 600.0 s EigenvalueRunConfig.timeout_s for Standard and High runs, and lower settings.batches to a minimum floor (inactive + 500 or inactive + 1000) while keeping trigger_max_batches = 16943 so OpenMC keff_trigger can early-stop cleanly.
   - Set source_rejection_fraction = 0.001 in production model_builder.py, log it in provenance.json, and emit a clear diagnostic if a core still fails below 0.001.
   - Include the minor stale C0 comment cleanup in test_library_sensitivity.py and the delta_rho = rho(pert) - rho(ref) sign documentation.
4. M3-T25 remains blocked on Gate 4.

## Implementation of the requested changes (commit 53b3239)

| Requested change | Implementation in 53b3239 |
|---|---|
| Item 3: lethargy clamp | physics/neutronics/spectrum.py clamps only e_lo == 0.0 to 1e-5 eV and validates that every upper edge exceeds its effective lower edge. |
| Item 3: group structure list | physics/neutronics/presets.py derives its group-structure list from spectrum SUPPORTED_GROUP_STRUCTURES (ECCO-33 added; unsupported CASMO-4/8/16/25/40 and WIMS-69 removed). |
| Item 12: timeout | Standard and High timeout_s defaults to None unless explicitly set, so calibrated verification runs are not killed at 600 s. |
| Item 12: trigger floor | settings.batches floor 937 (437 inactive + 500), min_active_batches_before_trigger 500, nominal_expected_active_batches 8253 recorded in metadata, trigger_max_batches 16943. Trigger runs no longer write an explicit statepoint batch list, so the final statepoint is written. |
| Item 12: High sigma_k | High per-run budget aligned to sigma_k <= 8.333e-5 (8253 active, cap 16943), keeping includes_six_reactivity_coefficients, runtime_target_exceeded and accuracy_wins true. |
| Item 13: source rejection | Production model_builder.py sets source_rejection_fraction = 0.001, recorded in provenance.json (schema extended), with a source-rejection failure diagnostic; a live RBMK-1000 run through the production path completed. |
| Item 1 and Item 2 sign-offs | M3-T08 criterion review_status set to approved_by_nuclear_engineer_and_nova_m3_t22; M3-T11 thresholds status set to approved_advisory_warning_flags_only with enforcement advisory_warning_flags_and_badges_not_a_hard_gate_on_verified; proposal docs updated. |
| Polish | Stale C0 comment in physics/tests/test_library_sensitivity.py corrected; delta_rho = rho(pert) - rho(ref) sign convention documented in physics/neutronics/coefficients.py. |

Verification recorded for 53b3239: ruff clean; schema_validator 73 JSON files clean; nuclear data manifest clean; pytest 481 passed, 1 skipped; cargo test 33 passed; vitest 12 passed; emoji and v1 reference scan of 18 changed files clean. Commit 53b3239 is on ticket/M3-T23 and was not merged to main or pushed.
