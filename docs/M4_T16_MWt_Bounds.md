# M4-T16 Calculated MWt Bounds

Ticket: M4-T16 (calculate MWt bounds from core geometry and materials with max operating or max safe MWt selection and one-way or two-way coupling)
Inputs: M4-T12 thermal limits; M4-T13 `solve_full_core_th`; M4-T14 Picard loop; M4-T11 DNBR/MCPR limits; approved record `MWT-BOUNDS`
Related rules: Rev 5 Sections 2.7, 2.6 and 4.2 M4

## 1. Scope

M4-T16 adds:

- `physics/power_conversion/mwt_bounds.py` — calculated max operating and max safe MWt.
- `physics/coupling/mwt_eval.py` — one-way power-shape scaling and two-way Picard evaluation.
- Schema `docs/schemas/mwt_bounds.schema.json`, plus design and result-summary schema notes.

Existing modules are reused and not reimplemented:

- M4-T13 `solve_full_core_th` (imported as-is; `solver.py` is not edited).
- M4-T12 `evaluate_material_tier` and the 3-tier cited limits.
- M4-T11 `select_thermal_limit` and `evaluate_limit_status`.
- M4-T14 `run_picard_coupling` for two-way coupling.

A user never supplies an MWt value. Numeric overrides are rejected. The user selects only `max_operating` or `max_safe` (schema aliases `max_operating_mwt` / `max_safe_mwt` are accepted) and coupling mode `one_way` (default) or `two_way`.

## 2. Bound definitions

### 2.1 Max operating MWt

Highest core thermal power at which every available cited limit in this set is met:

- M4-T12 Normal Operating temperature limits for the declared fuel, clad, coolant and structure materials.
- M4-T11 operating DNBR/MCPR thresholds:
  - `LIMIT-DNBR-DEFAULT`: operating threshold is `warning_below` = 1.50 (Rev 5 engineering warning level on the M4-T11 record). The safety numeral 1.30 is not used for this bound.
  - `LIMIT-MCPR-DEFAULT`: operating threshold is `warning_below` = 1.30 when MCPR is applicable (BWR-type). Citation status remains `default_numeric_citation_incomplete`.

### 2.2 Max safe MWt

Highest core thermal power at which every available cited limit in this set is met:

- M4-T12 Design-Basis Accident temperature limits.
- M4-T12 melting / boiling / freezing limits, including M4-T04 saturation boiling for H2O and D2O.
- M4-T11 safety DNBR limit 1.30 (`LIMIT-DNBR-DEFAULT`) and MCPR limit 1.20 (`LIMIT-MCPR-DEFAULT`) where applicable.

Upper-bound temperature limits are evaluated at the maximum field temperature. Lower-bound freezing or liquidus limits are evaluated at the minimum coolant temperature.

### 2.3 Data gaps

M4-T12 records no cited Normal Operating temperature limit for most catalog materials, including `fuel.uo2` and `clad.zircaloy_4`. Those gaps are listed. No replacement limit is invented. The bound is then limited by the cited limits that do exist (for a PWR water fixture, typically the DNBR operating or safety threshold plus any cited melting, boiling or DBA clad PCT). `usable_for_final_margins` is False and `limited_by_available_cited_limits` is True.

## 3. Coupling

- One-way (default): the mapped OpenMC power shape is held fixed and scaled to the candidate total power. M4-T13 `solve_full_core_th` is then called.
- Two-way: M4-T14 `run_picard_coupling` is run at each candidate power so temperatures feed back to OpenMC.

Control-element repositioning is not searched. The declared control state is held fixed.

## 4. Search method

Bracketed bisection on core thermal power.

1. Start from the reference mapped power.
2. If that power is infeasible, halve until a feasible power is found or the expansion cap is reached.
3. Double until a cited limit is violated or the TH/Picard solve fails, which closes the upper bracket.
4. Bisect until the relative bracket width is within the numerical tolerance or the bisection cap is reached.
5. Return the highest feasible power found.

A TH or Picard refusal at a candidate power is treated as infeasible. If the closed upper bracket failed because the solve was refused, the governing constraint is recorded as `th_or_picard_solve_unavailable` and the bound is not usable for final margins. If the expansion cap is reached while the candidate still meets cited limits, the reported value is a lower estimate and is not usable for final margins. Bracketed bisection assumes feasibility is monotonic in core power. If an evaluated feasible point lies above an evaluated infeasible point, the result is flagged and is not usable for final margins.

### Numerical settings (not physics values)

| Setting | Default | Role |
| --- | --- | --- |
| `relative_tolerance` | 1.0e-4 | Stop when `(hi - lo) / hi` is at or below this value |
| `max_bisection_iterations` | 48 | Bisection cap |
| `max_bracket_expansions` | 48 | Halving / doubling cap |

Callers may declare different numerical settings. They are not material properties or correlation coefficients.

## 5. Explanatory note

Every MWt estimate carries a note that states:

- assumptions
- active limit tiers
- governing limiting constraint
- coupling mode
- data gaps
- unvalidated flags propagated from TH / M4-T09

## 6. Design updates

The result records a SHA-256 `design_fingerprint` of geometry, materials, flow and declared TH inputs. Recalculation after a design or flow change produces a new fingerprint and new bounds.

## 7. Fixture results

These fixtures are verification cases, not starter designs.

Stub TH solver, two-pin square lattice, two axial zones, one-way coupling. MDNBR = `6.0e4 / P_W`:

- Max operating MWt = 0.040. Governing constraint: DNBR operating warning threshold 1.50.
- Max safe MWt = 0.04615. Governing constraint: DNBR safety limit 1.30.
- `fuel.uo2`, `clad.zircaloy_4` and `coolant.h2o` Normal Operating data gaps are listed. No Normal Operating temperature limit is invented. Both bounds are not usable for final margins.

Real M4-T13 solver, same two-pin lattice, two axial zones, inlet 553 K, 15.5 MPa, 0.64 kg/s, one-way coupling. Fixture numerical settings: relative tolerance 0.02, bisection cap 8, expansion cap 6:

- Max operating MWt = 0.365. Bracket `[365000, 370000]` W. MDNBR at the returned feasible point = 3.306. Direct evaluation at 0.370 MWt gives MDNBR = 1.402, below the 1.50 operating threshold. Governing constraint: DNBR operating warning threshold.
- Max safe MWt = 0.380. Bracket `[380000, 385000]` W. MDNBR = 1.314, above the 1.30 safety limit and below the next infeasible point. Governing constraint: DNBR safety limit.
- Fuel, clad and H2O Normal Operating data gaps remain. Both bounds are not usable for final margins.

A one-axial-zone solve of the same lattice becomes unavailable near 0.439 MWt because channel pressure drop cannot be evaluated. That solver refusal is treated as infeasible and is not replaced with another correlation.

## 8. Tests

```text
pytest physics/tests -k "mwt"
ruff check physics tests data
```

Most tests use a stub TH solver whose MDNBR is `6.0e4 / P_W`, so the operating DNBR threshold 1.50 is reached at 0.04 MWt and the safety DNBR limit 1.30 is reached at `6.0e4 / 1.30` W. One fixture test calls the real M4-T13 solver on the two-pin square lattice with two axial zones.

Two-way tests monkeypatch `physics.coupling.picard.run_picard_coupling`. No global `sys.modules` replacement is used.

## 9. Deviations / Unavailable

- Control-element search for max safe MWt is not implemented. The declared control state is held fixed.
- Missing M4-T12 Normal Operating and DBA temperature limits are not filled.
- MCPR default 1.20 / warning 1.30 remain `default_numeric_citation_incomplete` as recorded by M4-T11.
- `SOURCES.md` is outside the allowed-file list and was not edited.
- Power-conversion cycle models and net MWe are M4-T17, not this ticket.
