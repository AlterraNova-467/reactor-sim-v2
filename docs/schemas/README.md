# Reactor Sim v2 JSON Schemas (Milestone M1)

Formal JSON Schema files, Draft 2020-12, for the design file, the immutable per-run job folder, the worker event stream, and the result payload (Section 1.4). These schemas are submitted to Nuclear engineer and Nova for review before Milestone M1 closes.

## Index

| File | Describes | Governing sections |
| --- | --- | --- |
| `design.schema.json` | Human-readable design file: `schema_version`, `design_id`, `name`, `units` (constant `nuclear-si`), `archetype`, `hierarchy`, `materials`, `thermal_hydraulics`, `power_conversion`, `content_hash` | 1.4, 2.1, 2.3, 0.9, 3.6 |
| `job_folder.schema.json` | Manifest view of `jobs/<run_id>/`: `input_design.json` (read-only, SHA-256), `openmc_xml/`, `events.jsonl`, `result_summary.json`, `tally_summary.json`, `provenance.json`, optional `checkpoints/`, `worker.log` | 1.4, P.7 |
| `events.schema.json` | One `events.jsonl` record: `ts_utc`, `run_id`, `event_type` (8 values), `stage`, `progress_pct`, `payload` | 1.4 |
| `result_summary.schema.json` | `result_summary.json`: `schema_version`, `run_id`, `status`, `verified`, `accuracy_tier`, `keff`, `shannon_entropy`, `peaking_factors`, `reactivity_coefficients`, `th_summary`, `power_conversion`, `provenance` | 1.4, 2.5, 0.8, 2.9 |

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
```

The tests check every schema against the Draft 2020-12 meta-schema, validate schema-test structural fixtures (clearly marked as fixtures, with no physics or material claims), and confirm that missing or null required fields, wrong units, invalid enums, and missing provenance fail validation.