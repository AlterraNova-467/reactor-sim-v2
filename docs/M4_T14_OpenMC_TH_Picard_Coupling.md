# M4-T14 OpenMC-TH Picard Coupling

Ticket: M4-T14 (iterative OpenMC <-> 3D TH Picard temperature feedback)
Inputs: M4-T13; M3 SerialJobQueue and eigenvalue runner; docs/M4_Correlation_Approval_Record.md items 16 and 19

## 1. Coupling design

Each Picard iteration:

1. Runs OpenMC through `SerialJobQueue` using the M3 `run_openmc_eigenvalue` runner.
2. Maps pin-zone power with M4-T03 `map_power`.
3. Runs the M4-T13 `solve_full_core_th` solver. Gravity direction is the caller-supplied M4-T13 vector and is not rewritten.
4. Maps the 3D TH field back onto OpenMC distributed-cell instances and recomputes densities with the M2 density correlations at those temperatures.
5. Applies the approved OpenMC temperature treatment for the next eigenvalue run.

OpenMC 0.16.0 `Cell.temperature` and `Cell.density` accept a list with one value per distributed instance. After `Geometry.determine_paths()`, instance index `i` is `cell.paths[i]`. That is the same ordering M4-T03 uses for `CellInstanceFilter` bins `(cell_id, instance)`. Each fuel, clad, structure and coolant instance is matched to a TH channel by the M4-T03 world `(x, y)` path resolution.

Pin-lattice fuel, clad and coolant cells are full-height. TH axial zones are not separate OpenMC cells. Each instance therefore receives the overlap-weighted axial temperature of its channel, and provenance records:

```text
feedback_spatial_resolution = "per_instance_radial; axial_limited_to_existing_cell_discretization"
```

The axial average is recorded with that flag. It is not treated as a resolved 3D axial field.

Per-instance density is supported in OpenMC 0.16.0 and is assigned on the same cells. Per-material volume-weighted temperatures remain only as an explicit fallback for a quantity or cell that cannot be assigned per instance (for example a coolant cell with no matching TH channel, or structure cells when `structure_temperature_K` is not declared). Fallbacks are written to provenance `distributed_cell_feedback.fallbacks`.

No precomputed physics tables are used.

## 2. Approved tolerances

Values are loaded from `data/thermal_hydraulics/approved_correlations.json` record `PICARD-CONVERGENCE-CRITERIA`, which records docs/M4_Correlation_Approval_Record.md item 16 (lines 52-58):

| Criterion | Approved value |
| --- | --- |
| epsilon_P | max(0.01, 2.0 * median_sigma_P_rel), hard ceiling 0.05 |
| epsilon_T_fuel | 5.0 K |
| epsilon_T_coolant_clad | 1.0 K |
| k-eff guard | abs(k_n - k_(n-1)) <= max(2.0 * sqrt(s_n^2 + s_(n-1)^2), 2.0e-4) |
| consecutive iterations | 2 |
| iteration cap | 15; hitting the cap sets Unverified with the reason |
| under-relaxation | omega = 0.5 for boiling/high-void cores or sign-flip oscillation; omega = 1.0 for single-phase cores |

All criteria must hold for two successive iterations.

## 3. Temperature treatment

Approved settings, item 19 and Astra approval 4:

```python
settings.temperature = {
    "method": "interpolation",
    "multipole": True,
    "range": (250.0, 2500.0),
}
```

Provenance records `nuclear_data_library`, `temperature_method` and `wmp_active`. `wmp_active` is true only when WMP library files are actually present. ENDF/B-VIII.0 logs `wmp_active: false` with continuous interpolation. ENDF/B-VII.1 without WMP files raises; nearest-temperature lookup is not used.

Material temperatures outside 250-2500 K are flagged `out_of_validity_range`. Values are not clamped.

## 4. Flags and lifecycle

The M4-T09 unvalidated loop-solver flag and any TH `usable_for_final_margins = False` result propagate to the coupled result.

`physics/worker/coupling_runner.py` follows Pause/Resume, Cancel and Interrupted rules. Paused runs are never marked failed. Iteration history (k-eff, max fuel temperature, max pin-zone power change) is written to `coupling_iteration_history.json`.

## 5. Verification on this implementation host

Mocked OpenMC tests cover convergence, the iteration cap, gravity pass-through, T09 flag propagation, WMP inspection, the three-state lifecycle, and per-instance temperature lists in `cell.paths` order. A live OpenMC test runs only when `OPENMC_CROSS_SECTIONS` is set and checks that a distributed cell temperature is a list whose length equals the number of instances.
