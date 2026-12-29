# M4-T18 CFD ignore toggle and reserved SolverAdapter slot

Ticket: M4-T18 (keep the per-run CFD ignore toggle and reserved SolverAdapter slot wired so v2.0 full-core 3D TH does not depend on 3D turbulent CFD)
Inputs: M1-T13 SolverAdapter slot; M4-T13 full-core 3D TH solver
Related rules: Rev 5 Section 2.6; Section 4.2 M4

## 1. Scope

M4-T18 wires the existing M1 reserved CFD / SolverAdapter slot into the M4-T13 thermal-hydraulics run path.

- `thermal_hydraulics.cfd_ignore_toggle` is accepted per run on `THSolveInputs` (the M4-T13 TH solver and worker input object) and from `design.thermal_hydraulics.cfd_ignore_toggle`.
- An omitted toggle defaults cleanly to `True`: the reserved CFD slot is ignored. This is a run-control default, not a physics value. v2.0 ships no 3D turbulent CFD solver, so full-core 3D TH uses the M4 correlation solver.
- The resolved toggle is written to `th_summary.cfd_ignore_toggle` and to `th_summary.provenance` / result `provenance`.
- The reserved SolverAdapter slot remains the M1 interface only. The Python reserved registry and the Rust `SolverAdapterRegistry` start empty. No placeholder, dummy, or stub CFD solver is registered.

`physics/worker/th_runner.py` is outside the M4-T18 allowed-file list. The worker already passes `THSolveInputs` into `solve_full_core_th`, so a per-run `cfd_ignore_toggle` on that object is accepted without a runner edit.

## 2. Toggle behavior

| Input | Resolved `cfd_ignore_toggle` | Source recorded in provenance |
| --- | --- | --- |
| `THSolveInputs.cfd_ignore_toggle=True` | `True` | `th_solve_inputs` |
| `THSolveInputs.cfd_ignore_toggle=False` | `False` | `th_solve_inputs` |
| omitted on inputs; design field omitted | `True` | `v2_default_reserved_cfd_slot_ignored` |
| omitted on inputs; design field `true` or `false` | design value | `design.thermal_hydraulics.cfd_ignore_toggle` |

Non-boolean values and a null design placeholder raise `THSolverError`. Nothing is coerced.

Both `True` and `False` are honored and recorded. Because no CFD solver ships in v2.0, neither value dispatches a CFD solve. Provenance records `cfd_used=False`, `cfd_solver_shipped_in_v2=False` and `th_depends_on_3d_turbulent_cfd=False`.

## 3. Identical TH results

`solve_full_core_th` evaluates every channel with the M4-T13 correlation path for both toggle values. Temperatures, pressures, margins, MDNBR and MCPR are therefore the same whether the reserved slot is ignored or not. Provenance differs only in the recorded toggle and its source.

## 4. Reserved slot state

- Python: `reserved_solver_adapter_ids()` returns `()`. `reserved_cfd_solver_registered()` is `False`. `reserved_slot_contains_placeholder_solver()` is `False`.
- Rust: `SolverAdapterRegistry::new()` has empty `registered_ids()` and `registered_cfd_ids()`. `resolve_cfd_for_run(true)` and `resolve_cfd_for_run(false)` both return `Ok(None)` on the empty v2.0 registry.
- The M1 generic `resolve_for_run` path is unchanged: a named adapter that is not registered still errors unless `ignore_for_run=true`.

## 5. Tests

```text
pytest physics/tests -k "cfd or solver_adapter"
cargo test --locked
```
