# M4-T13 Full-Core 3D TH Solver

Ticket: M4-T13 (assemble the full-core 3D TH solver that simulates all 6 regimes simultaneously across the 3D core and writes TH results)
Branch: cursor/m4-t13-full-core-th-solver-6e74
Inputs: M4-T03 through M4-T12; docs/M4_Correlation_Approval_Record.md
Related rules: Rev 5 Sections 1.4, 2.6 and 3.5, NN-29, NN-30

## 1. Scope

M4-T13 adds:

- `physics/thermal_hydraulics/solver.py`, re-exported from `physics/thermal_hydraulics/__init__.py`.
- `physics/worker/th_runner.py` for TH run events, Pause/Resume, Cancel and Interrupted handling.
- `th_summary` fields on `docs/schemas/result_summary.schema.json`. A completed TH-only run requires `accuracy_tier` and `th_summary`. A completed neutronics run still requires `keff`, `shannon_entropy` and `provenance`.

Existing modules are reused and not reimplemented:

- M4-T03 mesh and mapped power
- M4-T04 coolant properties
- M4-T05 single-phase forced convection and parallel-channel flow
- M4-T06 liquid-metal channels
- M4-T07 gas, molten salt and pebble-bed channels
- M4-T08 two-phase boiling
- M4-T09 natural and mixed circulation
- M4-T10 radial conduction
- M4-T11 CHF, DNBR and MCPR
- M4-T12 thermal limits and margins

`SOURCES.md` is outside the M4-T13 allowed-file list and was not edited.

## 2. Solver structure

`solve_full_core_th(mesh, power, inputs)`:

1. Resolve total mass flow. Imposed flow uses the declared `total_mass_flow_kg_s`. Natural or mixed circulation calls M4-T09 `solve_natural_circulation_from_design`. The T09 unvalidated loop-solver flag is copied into `th_summary` and is never cleared.
2. Distribute flow among non-pebble channels at equal pressure drop. Imposed flow uses M4-T05 `solve_parallel_channel_flow`. Natural or mixed flow uses M4-T09 `distribute_parallel_core_channels`. A single channel takes the declared total.
3. Solve every channel with the regime that matches its coolant and flow state:
   - H2O / D2O: M4-T05 single-phase. If the single-phase assumption is violated, H2O continues with M4-T08 boiling. D2O boiling heat transfer is refused.
   - Na, Pb, LBE, NaK-78: M4-T06.
   - He, CO2: M4-T07 gas. Pebble-bed meshes use the M4-T07 pebble-bed solver.
   - FLiBe, FLiNaK: M4-T07 molten salt. FLiBe-UF4 is refused. Pure FLiBe values are not substituted.
   - Natural or mixed flow: M4-T09 mixed-convection overlay on each channel.
4. Pin channels with complete declared conduction inputs call M4-T10 `solve_pin_radial_conduction`.
5. Water channels call M4-T11 `evaluate_pin_dnbr`. BWR-type water-only meshes also call `core_mcpr`.
6. M4-T12 evaluates fuel, clad, coolant and declared structure temperatures against the selected built-in tier.
7. Write 3D temperature fields, MDNBR, MCPR, margins, validity flags, accuracy tier and provenance into `th_summary`. Axial and radial temperature profiles and safety-margin data are written for PNG and SVG export.

If a mesh contains both pebble-bed and non-pebble channels, `pebble_mass_flow_kg_s` must be declared. The split is not inferred.

## 3. Numerical settings

These are numerical settings, not physics values.

| Setting | Value | Source |
| --- | --- | --- |
| Parallel-channel relative tolerance | 1e-10 | M4-T05 `solve_parallel_channel_flow` |
| Parallel-channel iteration cap | 200 | M4-T05 `solve_parallel_channel_flow` |
| Single-phase pressure-drop passes | 3 | M4-T05 / M4-T06 |
| Radial-conduction node counts, temperature tolerance, iteration cap | caller-declared | M4-T10 |
| MCPR CPR tolerance, iteration cap, scale cap | caller-declared | M4-T11 |

Nothing in this list is defaulted when the dependent calculation needs a caller-declared value.

## 4. Validity and margins

Any channel, correlation, power map, conduction result, CHF result or thermal-limit evaluation that is outside range or not usable sets `th_summary.usable_for_final_margins` to False and appends the reason. Missing Normal Operating limits recorded by M4-T12 remain data gaps. Missing structure temperature or structure material is recorded; the structure field stays empty unless `structure_temperature_K` is declared. No structure heat path is invented.

Boiling-channel pressure drop includes two-phase acceleration from MIT OCW 22.06 Fall 2010 Eq. (2), `dP_acc = G^2 (1/rho_m,out - 1/rho_m,in)`, with `rho_m` the M4-T08 void-weighted mixture density. Declared channel form losses are passed into the boiling pressure drop and evaluated with MIT OCW 22.06 Fall 2010 Eq. (5), `dP_form = K G^2 / (2 rho_m)`, using the inlet-zone mixture density. If a mixture density is missing, or declared form losses are not passed in, the boiling pressure drop is flagged and is not usable for final margins. Form losses are not silently set to zero.

Subcooled single-phase zones before onset of significant void (`flow_quality = 0.0`) contribute single-phase friction pressure drop. A missing friction term, including a pre-OSV zone, marks the assembled boiling pressure drop incomplete. Subcooled post-OSV zones continue to refuse two-phase friction.

Acceleration uses the first and last zone-midpoint mixture densities, not the channel inlet and outlet states. On the M4-T13 two-pin fixture the midpoint evaluation gives 3788 Pa; using the inlet liquid density instead of the first-zone midpoint gives 4279 Pa. All declared form losses, including the outlet loss, use the inlet-zone mixture density because the form-loss input has no declared location state.

Unavailable combinations stay unavailable:

- FLiBe-UF4 properties and Nusselt evaluation
- D2O boiling heat transfer (B1-B3 apply to H2O only)
- D2O CHF fluid-to-fluid scaling is not usable for final margins
- Unstaged Jackson (2002) near-critical CO2 evaluation
- M4-T09 loop solver, flagged unvalidated
- M4-T09 loop solver results that remain outside the 29 December 2026 approved Annex 13 scoped criterion stay flagged `unvalidated loop solver`

## 5. Worker lifecycle

`run_th_solve` follows the neutronics runner:

- `events.jsonl` records `stage_start`, `heartbeat`, `checkpoint`, `warning`, `complete` and `error`.
- Pause writes `checkpoints/checkpoint.json` and `status` `paused`. Paused runs are never marked failed.
- Resume reloads the checkpoint and continues remaining channels.
- Cancel discards partial outputs.
- An interrupted crash is `status` `failed` with `failure_reason`.

## 6. Outputs

`th_summary` includes accuracy tier, flow mode, total flow, regimes present, per-channel records, 3D fuel/clad/coolant/structure temperature fields, MDNBR, MCPR, margins, `usable_for_final_margins`, `margin_usability_reasons`, validity flags and provenance.

`th_plot_data.json` holds axial temperature profiles, radial temperature profiles, radial conduction profiles and safety-margin data, with export formats `png` and `svg`.

## 7. Gravity direction

The mesh channels remain axial in core coordinates. Gravity is configurable:

- `gravity_direction`: 3-component vector in core coordinates. The zero vector is rejected. The vector is normalized. Default `(0, 0, -1)`.
- `inclination_from_vertical_deg`: channel inclination from vertical, in `[0, 180]`. Default `0`.
- `channel_inclination_from_vertical_deg`: optional per-channel override of the inclination.

The hydrostatic scale is `-g_hat · channel_axis`. Default vertical flow gives scale `1`. A horizontal channel gives scale `0`. A tilt `theta` from vertical with default gravity gives scale `cos(theta)`.

That scale is applied to the elevation / hydrostatic pressure term in the M4-T05 through M4-T08 channel solvers and is passed into the M4-T09 loop solver for the buoyancy driving head. Mixed-convection Grashof uses the along-channel gravity component `g |scale|`.

Horizontal two-phase flow-regime physics is not added. If a channel is non-vertical and a correlation in use is validated only for vertical flow (Chexal-Lellouche void fraction, Churchill-Chu natural convection, and Groeneveld K7 at intermediate tilt), the channel is flagged `out_of_validity_range` and `usable_for_final_margins` is False. No substitute correlation is applied.

`th_summary.provenance` records the normalized gravity direction, inclination, per-channel inclinations and elevation scale.
