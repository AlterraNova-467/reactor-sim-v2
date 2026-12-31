# Reactor Sim v2 JSON Schemas (Milestone M1)

Formal JSON Schema files, Draft 2020-12, for the design file, the immutable per-run job folder, the worker event stream, and the result payload (Section 1.4). These schemas are submitted to Nuclear engineer and Nova for review before Milestone M1 closes.

## Index

| File | Describes | Governing sections |
| --- | --- | --- |
| `design.schema.json` | Human-readable design file: `schema_version`, `design_id`, `name`, `units` (constant `nuclear-si`), `archetype`, `hierarchy`, `materials`, `thermal_hydraulics`, `power_conversion`, `content_hash` | 1.4, 2.1, 2.3, 0.9, 3.6 |
| `job_folder.schema.json` | Manifest view of `jobs/<run_id>/`: `input_design.json` (read-only, SHA-256), `openmc_xml/`, `events.jsonl`, `result_summary.json`, `tally_summary.json`, `provenance.json`, optional `checkpoints/`, `worker.log` | 1.4, P.7 |
| `events.schema.json` | One `events.jsonl` record: `ts_utc`, `run_id`, `event_type` (8 values), `stage`, `progress_pct`, `payload` | 1.4 |
| `result_summary.schema.json` | `result_summary.json`: `schema_version`, `run_id`, `status`, `verified`, `accuracy_tier`, `keff`, `shannon_entropy`, `peaking_factors`, `reactivity_coefficients`, `th_summary`, `coupling_summary`, `power_conversion`, `provenance` | 1.4, 2.5, 0.8, 2.9 |
| `provenance.schema.json` | Run-archive `provenance.json` (`schema_version`, `run_id`, `execution_state`, `solver`, `version`, `library`, `seed`, `batches`, `particles`, `hardware`, `input_design_sha256`, `created_utc`, `toolchain_versions`) and, under `#/$defs/property_provenance`, the property-level record (`value`, `unit`, `valid_temp_range_K`, `valid_pressure_range_MPa`, `source`, `page_or_table_ref`, `date_added`, `computed_by`, `verification_status`) | 0.2, 2.4, 2.9 |
| `material.schema.json` | Material catalog record: `material_id`, `name`, `category`, `rank`, `ranking_basis`, `isotopics_or_composition`, `nominal_density_g_cm3`, `nominal_temp_K`, `density_correlation`, `valid_temp_range_K`, `valid_pressure_range_MPa`, `s_alpha_beta_table`, `source_citation`, `source_page_or_table`, `date_added`, `verified_by`, with provenance on every property | 0.2, 2.4 |
| `thermal_limits.schema.json` | Built-in cited read-only 3-tier thermal limits (`data/thermal_hydraulics/limits/thermal_limits.json`): Normal Operating, Design-Basis Accident, Melting/Boiling/Freezing, hover citations, and recorded data gaps | 2.6, 0.2, NN-32 |
| `mwt_bounds.schema.json` | Calculated max operating and max safe MWt bounds, coupling mode, search settings and explanatory notes (M4-T16). MWt values are never user-given | 2.7 |
| `power_conversion_result.schema.json` | M4-T17 cycle result payload written as `power_conversion_result.json`: cycle, working fluid, gross and net MWe, component state table, heat sinks and balance residuals | 2.7 |

## Rules applied to every schema

- Undefined values, placeholders, and nulls are rejected. Every schema applies a recursive `no_null` rule, and no schema declares a `default` (Section 0.2).
- Unknown top-level fields are rejected (`additionalProperties: false`), which also keeps template identifiers out of design files (Section 0.9).
- Units follow the single Nuclear-SI system; `units` must be exactly `nuclear-si` (Section 2.1).
- SHA-256 digests are lowercase 64-character hexadecimal strings.

## Design decisions for review

1. `hierarchy.sub_parts` holds every user-defined sub-part. `pellets`, `pins`, `channels`, and `blocks_rods` are lists of `component_id` references into `sub_parts`, so each sub-part is defined once. A sub-part without `material_id` is an undefined region that stays void (blank cell rule, Section 2.3).
2. `archetype` is limited to the six v2.0 MVP archetypes in Section 2.3. Homogeneous cores are not an allowed value.
3. `content_hash` is the SHA-256 of the canonical design content used for dirty tracking (Section 3.6). The canonicalization rule will be fixed when design saving is implemented (M2).
4. Optional future-ready slots `run_settings`, `depletion`, and `solver_adapter` may be omitted, but when present they must hold real values and never null.
5. `job_folder.schema.json` validates a manifest built by listing a job folder; the manifest itself is not written into the folder. `openmc_xml/` may be empty in M1 because the OpenMC deck writer arrives in M2. `result_summary.json` and `tally_summary.json` are recorded as present or absent because they are written only when a run reaches a paused or terminal state.
6. `result_summary.json` requires `accuracy_tier` when `status` is `completed`. A completed neutronics run also requires `keff`, `shannon_entropy`, and `provenance`. A completed TH-only run requires `th_summary` (M4-T13). A `failed` result requires `failure_reason` (interrupted runs are marked failed with the reason, Section 0.8). `verified.value` may be true only when `status` is `completed`. Paused, cancelled, and failed results may omit physics outputs rather than carry placeholder numbers.
7. `accuracy_tier` is `screening` or `verification`, matching the two-tier accuracy rule in Section 2.5.
8. The six reactivity coefficients use the keys `fuel_doppler`, `moderator_temperature`, `coolant_void`, `reflector_worth`, `control_worth`, and `shutdown_margin`, each with `value` and `std_dev`.
9. `th_summary` contents are fixed in M4-T13: accuracy tier, temperature fields, margins, usability flags and provenance. Provenance records the normalized gravity direction and channel inclination from vertical. M4-T18 records the per-run `cfd_ignore_toggle` in `th_summary` and provenance. `power_conversion` remains an object that rejects nulls until its M4 ticket. Nulls stay forbidden.
10. `coupling_summary` contents are fixed in M4-T14: convergence flag, approved iteration cap, iteration history, Picard criteria and temperature-treatment provenance (`wmp_active`, `temperature_method`, nuclear data library). After TH feedback is applied, provenance records `feedback_spatial_resolution` for the OpenMC distributed-cell temperature and density lists.

## M5-T29 schema and builder reconciliation

1. Canonical radial storage is `hierarchy.radial_layers`. Runtime consumers resolve layers through `physics.geometry.radial.resolve_radial_stack`. A legacy top-level `radial_stack` remains accepted so the hidden feasibility fixtures keep working. If both declarations are present and disagree, resolution fails closed.
2. Hierarchy radial layers do not store `core_outer_radius_cm`. That runtime value is derived with `resolve_core_outer_radius_cm` from the declared archetype geometry. Derivation failure blocks the run. No fallback radius is invented.
3. `archetype_config` is now a schema property. Its keys are the union of parameters consumed by the six MVP archetypes and the OpenMC model builder. Unknown keys are rejected.
4. Sub-part `origin` and `enrichment_wt_pct` are accepted. `origin` is a Section 0.9 user-created marker used by hidden fixtures. `enrichment_wt_pct` is the wt% enrichment already read by the model builder.
5. Design schema version remains `1.0.0`. The new fields are optional additions. Existing `1.0.0` files stay valid, so `src-tauri/src/library.rs` is not bumped and no migration is added.
6. Missing radial radii or a missing radial `material_id` still pass a draft schema save, and pre-run fails closed instead of skipping the hierarchy declaration.

## Validation

Run from the repository root inside the `reactor_sim_v2` environment:

```
python -m pytest tests -k schemas
python -m pytest tests -k provenance
python data/schema_validator.py
```

The tests check every schema against the Draft 2020-12 meta-schema, validate schema-test structural fixtures (clearly marked as fixtures, with no physics or material claims), and confirm that missing or null required fields, wrong units, invalid enums, and missing provenance fail validation.

## Provenance decisions for review (M1-T08)

1. A run archive is written when the job folder is created, before any solver execution. At that point `execution_state` is `initialized`, and `solver`, `version`, `library`, `seed`, `batches`, and `particles` are absent rather than filled with placeholder values. When `execution_state` is `executed`, all six are required. `hardware`, `input_design_sha256`, `created_utc`, and `toolchain_versions` are required from creation and are filled with real detected values.
2. The Python worker and the Rust backend both write this initialized record. The Python writer records `created_utc` (previously `created_at_utc`) and adds `schema_version`, `execution_state`, `hardware`, and `toolchain_versions`. Timestamps end in `Z`.
3. Every numeric or structured material property is stored as a property-level provenance record, so provenance is attached to each property rather than only to the record. A property record must carry `source`, `source_citation`, or `computed_by`.
4. `verification_status` allows exactly `verified`, `unverified_user_override`, and `extrapolated`, as required by Sections 0.2 and 2.4. `pending_review` was removed after the Nuclear engineer M1 review, and the automated scan hard-fails on `pending_review` or `verified_by` equal to `pending_nuclear_engineer_review`.
5. `s_alpha_beta_table` is an object with `applies`, an optional `table` name required when `applies` is true, and its own provenance, so materials without a bound-scattering table carry a cited statement instead of null.
6. `material.schema.json` covers materials only (`fuel`, `clad_structure`, `moderator`, `coolant`, `absorber_burnable_poison`, `reflector`). Shipped constants are property-level provenance records and are validated against `provenance.schema.json#/$defs/property_provenance`, which matches the routing in `data/schema_validator.py`.
7. The automated scan lives in `data/schema_validator.py` and is exercised by `tests/test_provenance.py`. No material values are shipped in M1.
8. `.gitignore` previously ignored every directory named `jobs/`, which kept `src-tauri/src/jobs/` (the M1-T06 Rust job-folder module) out of version control. The rule is now `/jobs/`, and the Rust module is committed with the M1-T08 provenance changes.

## Nuclear engineer M1 review fixes

Applied on branch `ticket/M1-T08-schema-fixes` after the read-only review of the six M1 schemas.

1. B1, verified results (`result_summary.schema.json`): when `verified.value` is true, `status` must be `completed`, `keff.six_sigma` must be at most 0.0005, `keff.std_dev` must be at most 0.0005 / 6, and `shannon_entropy.source_converged` must be true. A result with `accuracy_tier` equal to `verification` may still be saved with `verified.value` false and a reason (`Unverified`) when the run misses the six-sigma limit, ends with unconverged Shannon entropy, or is paused (Sections 2.5 and 0.8, NN-26); this implication was removed after Nuclear engineer re-verification. A `cancelled` result must not carry `keff`, because Section 0.8 discards partial results. `data/schema_validator.py` also checks that `keff.six_sigma` equals 6 times `keff.std_dev` within 1e-9.
2. B1, units and bounds: every `reactivity_coefficients.*.unit` is one of `(dk/k)/K`, `(dk/k)/% void`, or `dk/k` (Section 2.5). `keff.mean` and `peaking_factors.F_Q.value` must be greater than 0; `keff.std_dev` and `keff.six_sigma` must be at least 0.
3. B2, verification status: `pending_review` is removed from all shipped schemas. `data/schema_validator.py` hard-fails on `pending_review`, on any other status outside the three Section 0.2 values, and on `verified_by` equal to `pending_nuclear_engineer_review`.
4. B3, page or table references: in `provenance.schema.json#/$defs/property_provenance` and in `design.schema.json` `material_reference.provenance`, a record with `source` must carry `page_or_table_ref`, and a record with `source_citation` must carry `source_page_or_table`. Records with only `computed_by` are exempt. `material.schema.json` already requires both `source_citation` and `source_page_or_table` at record level, and its nested property records use `property_provenance`.
5. B4, constants: `constant` is removed from the `material.schema.json` category enum. Constants under `data/constants/` or with `constant_id` must be complete property-level provenance records.
6. B5, initialized archives: when `execution_state` is `initialized`, `solver`, `version`, `library`, `seed`, `batches`, and `particles` are forbidden, whether null, placeholder, or real. The Python and Rust job-folder writers already omit these keys when initialized, and tests confirm this.
7. Placeholder strings: citation, source, page or table, computed-by, reviewer, solver, version, library, ranking basis, and failure reason strings reject `TBD`, `placeholder`, `TODO`, `FIXME`, `N/A`, and `pending_nuclear_engineer_review` regardless of case. The scan also rejects any such field that contains `placeholder`.
8. Hardening: `nominal_density_g_cm3.value`, `nominal_temp_K.value`, density override `temperature_K`, and temperature validity range bounds must be greater than 0; pressure validity range bounds must be at least 0. `date_added` must match `YYYY-MM-DD`. `created_utc` must be an RFC 3339 timestamp ending in `Z`, as both writers produce. `events.schema.json` `ts_utc` accepts any RFC 3339 timestamp, because the Python worker writes `Z` while the Rust backend writes chrono timestamps with a `+00:00` offset; the earlier `Z$` rule rejected real Rust events.
9. Job folder listing: `data/schema_validator.py` `job_folder_listing_errors(job_dir)` lists entries that are not part of the P.7 layout, including unexpected files in `openmc_xml/` and `checkpoints/`. The transient control file `.pause_request` and the WSL2 runner files `.worker_launch.sh` and `.worker_wsl.pid` are recognized.

## M2-T01 Validator Hardening & Deferred Watch Items

- **W1 (Numeric density/temperature type check):** `material.schema.json` requires `type: "number"` with `exclusiveMinimum: 0` on `nominal_density_g_cm3.value` and `nominal_temp_K.value`, rejecting numeric strings such as `"1.0"`.
- **W2 (Calendar-aware date/timestamp validation):** `data/schema_validator.py` validates `date_added` and RFC 3339 timestamp fields against real calendar dates (rejecting impossible dates such as `2026-13-01T00:00:00Z` or `2026-02-30`).
- **W3 (Substring placeholder detection):** `data/schema_validator.py` rejects placeholder tokens (`TBD`, `TODO`, `FIXME`, `N/A`, `placeholder`, `pending_nuclear_engineer_review`) even when embedded as substrings (e.g. `"Solver TBD"`).
- **W4 (Deferred depletion unit note):** `burnup_steps[].power_w` in `design.schema.json` and `result_summary.schema.json` is currently expressed in watts (W), whereas Spec Section 2.1 uses MWt for reactor thermal power. Depletion is deferred to Later; align this unit when depletion execution ships.
- **Job folder listing builder:** `build_job_folder_listing(job_dir)` in `data/schema_validator.py` constructs the `job_folder.schema.json` manifest and returns any unexpected extra files or directories.

## M5-T16 Containment and internals sub-part records

- Optional `hierarchy.plant_subparts` holds user-created containment and vessel-internals records. The slot is outside the core lattice and outside `hierarchy.radial_layers` and `radial_stack`.
- Plant records use generic `kind` values plus a required `plant_role` label. Core `hierarchy.sub_parts` kinds are unchanged.
- New plant shapes are `sphere`, `dome`, `lightbulb`, `torus`, and `box`. Existing circular, annular, square, plate, and hexagonal shapes remain available on plant records.
- Every present plant dimension is a cited object with a source. The literal `source to be identified` is accepted, and the numeric value then stays absent. Bare numbers are rejected. Missing keys stay absent. No default dimensions exist.
- Design `schema_version` stays `1.0.0` because the new slot is optional. `additionalProperties` remains false. See `docs/M5_T16_Containment_Subpart_Schema.md`.
