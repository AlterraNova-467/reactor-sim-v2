# M3-T08 Proposed Shannon Entropy Convergence Criterion (For Nuclear Engineer Review in M3-T22)

Status: Approved. Nuclear engineer approved shannon_entropy_stationarity_v1 in the M3-T22 read-only review, and Nova gave final sign-off (recorded in M3-T23). Originally proposed by Reactor Sim v2 Builder.
Setting location: `physics/neutronics/entropy.py` (`PROPOSED_SHANNON_ENTROPY_CRITERION`, `criterion_id = "shannon_entropy_stationarity_v1"`).

## Literature Basis
F. B. Brown, "On the Use of Shannon Entropy of the Fission Distribution for Assessing Convergence of Monte Carlo Criticality Calculations", PHYSOR-2006, LA-UR-06-3737.

## Proposed Criterion Definition
For an eigenvalue run with `inactive` inactive batches and `active = batches - inactive` active batches, given per-batch Shannon entropy values `H[1..N]` (stored in full float64) computed over the active fuel bounding box:

1. **Minimum batch guard:** Require `inactive >= 5` and `active >= 5`, and all `H[b]` finite and strictly positive.
2. **Stationary reference window:** Compute mean `mu_ref` and sample std-dev `sigma_ref` over the second half of the active batches (at least 3 batches), with `sigma_eff = max(sigma_ref, 1e-4)`.
3. **End-of-inactive stationarity:** Let `H_tail` be the mean of the final `tail_len = max(3, min(5, inactive // 2))` inactive batches. Require both:
   - `|H_tail - mu_ref| <= 2.0 * sigma_eff`
   - `|H_tail - mu_ref| / max(|mu_ref|, 1e-6) <= 0.02` (2% relative offset)
4. **Residual trend guard:** Fit the ordinary least-squares slope `m_tail` across the second half of the inactive batches `H[inactive//2 .. inactive]`. Require:
   - `|m_tail| * len(second_half) <= 2.0 * sigma_eff`

## Unconverged Source Behavior
If any condition fails:
- `source_converged = false`, `unconverged_source = true`, `blocked_from_final_margins = true`.
- A prominent `warning` event with `warning_code: "unconverged_source"` is emitted to `events.jsonl`.
- `result_summary.json` sets `verified.value = false` with the exact reason.
- Full `float64` per-batch entropy and plot data (`entropy_plot_data.json`) remain exposed for inspection.
