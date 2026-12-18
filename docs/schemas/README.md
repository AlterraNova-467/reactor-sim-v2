# Reactor Sim v2 JSON Schemas (Milestone M1)

Formal JSON Schema files, Draft 2020-12, for the design file, the immutable per-run job folder, the worker event stream, and the result payload (Section 1.4). These schemas are submitted to Nuclear engineer and Nova for review before Milestone M1 closes.

## Index

| File | Describes | Governing sections |
| --- | --- | --- |
| `design.schema.json` | Human-readable design file: `schema_version`, `design_id`, `name`, `units` (constant `nuclear-si`), `archetype`, `hierarchy`, `materials`, `thermal_hydraulics`, `power_conversion`, `content_hash` | 1.4, 2.1, 2.3, 0.9, 3.6 |
| `job_folder.schema.json` | Manifest view of `jobs/<run_id>/`: `input_design.json` (read-only, SHA-256), `openmc_xml/`, `events.jsonl`, `result_summary.json`, `tally_summary.json`, `provenance.json`, optional `checkpoints/`, `worker.log` | 1.4, P.7 |
| `events.schema.json` | One `events.jsonl` record: `ts_utc`, `run_id`, `event_type` (8 values), `stage`, `progress_pct`, `payload` | 1.4 |
| `result_summary.schema.json` | `result_summary.json`: `schema_version`, `run_id`, `status`, `verified`, `accuracy_tier`, `keff`, `shannon_entropy`, `peaking_factors`, `reactivity_coefficients`, `th_summary`, `power_conversion`, `provenance` | 1.4, 2.5, 0.8, 2.9 |
| `provenance.schema.json` | Run-archive `provenance.json` (`schema_version`, `run_id`, `execution_state`, `solver`, `version`, `library`, `seed`, `batches`, `particles`, `hardware`, `input_design_sha256`, `created_utc`, `toolchain_versions`) and, under `#/$defs/property_provenance`, the property-level record (`value`, `unit`, `valid_temp_range_K`, `valid_pressure_range_MPa`, `source`, `page_or_table_ref`, `date_added`, `computed_by`, `verification_status`) | 0.2, 2.4, 2.9 |
| `material.schema.json` | Material catalog record: `material_id`, `name`, `category`, `rank`, `ranking_basis`, `isotopics_or_composition`, `nominal_density_g_cm3`, `nominal_temp_K`, `density_correlation`, `valid_temp_range_K`, `valid_pressure_range_MPa`, `s_alpha_beta_table`, `source_citation`, `source_page_or_table`, `date_added`, `verified_by`, with provenance on every property | 0.2, 2.4 |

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
6. `result_summary.json` requires `keff`, `shannon_entropy`, and `provenance` when `status` is `completed`. A `failed` result requires `failure_reason` (interrupted runs are marked failed with the reason, Section 0.8). `verified.value` may be true only when `status` is `completed`. Paused, cancelled, and failed results may omit physics outputs rather than carry placeholder numbers.
7. `accuracy_tier` is `screening` or `verification`, matching the two-tier accuracy rule in Section 2.5.
8. The six reactivity coefficients use the keys `fuel_doppler`, `moderator_temperature`, `coolant_void`, `reflector_worth`, `control_worth`, and `shutdown_margin`, each with `value` and `std_dev`.
9. `th_summary` and `power_conversion` contents are fixed in M4 after the thermal-hydraulics correlation review; in M1 they are objects that reject nulls.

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
4. `verification_status` allows `verified`, `unverified_user_override`, and `extrapolated` as required by Sections 0.2 and 2.4, plus `pending_review` for catalog entries that have a citation but have not yet been signed off by Nuclear engineer. Reviewers may ask to drop `pending_review`.
5. `s_alpha_beta_table` is an object with `applies`, an optional `table` name required when `applies` is true, and its own provenance, so materials without a bound-scattering table carry a cited statement instead of null.
6. `category` includes `constant` so shipped constants can be scanned with the same provenance rules.
7. The automated scan lives in `data/schema_validator.py` and is exercised by `tests/test_provenance.py`. No material values are shipped in M1.
8. `.gitignore` previously ignored every directory named `jobs/`, which kept `src-tauri/src/jobs/` (the M1-T06 Rust job-folder module) out of version control. The rule is now `/jobs/`, and the Rust module is committed with the M1-T08 provenance changes.
