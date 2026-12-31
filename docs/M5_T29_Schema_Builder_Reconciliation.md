# M5-T29 Schema and Builder Reconciliation

Ticket: M5-T29 (Track A, UI-free backend fix)
Governing sources: Rev 5 Sections 2.3, 0.2, 0.9 and 1.4; `AGENTS.md`
Date: 2026-12-31

This ticket is a plumbing fix. No physics value, correlation, or nuclear-data setting is changed.

## Defect

`design.schema.json` stored radial layers only at `hierarchy.radial_layers`. Pre-run, the OpenMC model builder, shielding, reactivity coefficients, coupling, and the radial optimizers read only a top-level `radial_stack`. A hierarchy-only design therefore passed pre-run with no radial findings, and exported `geometry.xml` contained no radial layer cells. A missing radial material was caught on `radial_stack` and skipped on the hierarchy key.

The schema also omitted `archetype_config`, which the builder requires, and omitted sub-part `origin` and `enrichment_wt_pct`, which existing snapshots and the builder already use. A strictly schema-valid design could not run.

Axial layers already fall back from top-level `axial_layers` to `hierarchy.axial_layers` in `physics/neutronics/axial_attach.py`. Radial resolution follows that dual-read precedent, with hierarchy as the canonical store.

## Decisions

1. Shared resolver: `physics/geometry/radial/resolve.py` `resolve_radial_stack`. Every former direct `radial_stack` consumer calls it.
2. Canonical location: `hierarchy.radial_layers`.
3. Legacy location: top-level `radial_stack` remains accepted so `tests/fixtures/feasibility/` keeps working unchanged.
4. Dual declaration: if both are present and the layer lists and core outer radii agree, the design is accepted. If they disagree, resolution raises `radial_layers_conflict`.
5. `core_outer_radius_cm`: hierarchy-only designs derive it with `resolve_core_outer_radius_cm` (`physics/geometry/extent.py`). Legacy `radial_stack` keeps its explicit `core_outer_radius_cm`. Derivation failure blocks the run. No default radius is invented.
6. Missing `inner_radius_cm`, `outer_radius_cm`, or `material_id` on a declared radial layer fails closed in pre-run. The schema still allows a draft layer with only `layer_id` and `role` so an incomplete design can be saved.
7. `archetype_config` is added to the schema with the union of keys consumed by the six MVP archetypes and the model builder. `additionalProperties` remains false.
8. Sub-part `origin` is an optional non-empty string. Hidden fixtures use `user_defined`. The builder does not branch on this field.
9. Sub-part `enrichment_wt_pct` is an optional number in `[0, 100]` wt%, matching the axial-feature field and the model builder.
10. Design `schema_version` stays `1.0.0`. The new fields are optional. Existing saved designs remain valid. `src-tauri/src/library.rs` is unchanged and no migration is added.
11. Optimizers that edit radial layers write the canonical list they read. When a legacy `radial_stack` is also present, the resolver sync keeps the two declarations aligned.

## Consumers updated

- `physics/prerun/registry.py`
- `physics/neutronics/model_builder.py`
- `physics/neutronics/shielding.py`
- `physics/neutronics/coefficients.py`
- `physics/coupling/distributed.py`
- `physics/optimizers/criticality_search.py`
- `physics/optimizers/parameters.py`
- `physics/optimizers/toggle_manager.py`

## Verification

`physics/tests/test_m5_t29_schema_builder_reconciliation.py` covers schema acceptance, hierarchy-only pre-run, missing hierarchy material, conflict and agreement, consumer resolution, feasibility-fixture identity against the pre-change parser, and OpenMC `geometry.xml` export of radial cells.
