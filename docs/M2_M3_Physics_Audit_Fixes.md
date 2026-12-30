# M2/M3 Physics Audit Fixes

Date: 2026-12-29
Scope: P0 and P1 findings from the Nuclear engineer M2/M3 fresh-context physics audit.
P2 items are unchanged.

## P0-1 Axial layers in the OpenMC geometry

- Files: `physics/neutronics/model_builder.py`, `physics/neutronics/axial_attach.py`, `physics/geometry/axial.py`, `physics/geometry/extent.py`
- Change: `build_full_core_openmc_model` parses declared `axial_layers`, collects their material ids, and calls `AxialStack.build_openmc_axial_cells` through `apply_axial_stack_to_core`. Enrichment zones keep the core lattice fill. Reflector, blanket, plenum, spacer-grid, and end-cap layers are filled with the declared `material_id`. Distinct enrichment zones rebuild fuel materials named `{material_id}__{layer_id}`. Declared axial coordinates are rigidly translated so the active fuel band occupies the origin-centered archetype height `[-height/2, +height/2]` used by M3 tally meshes and the M4 TH axial mesh. Relative layer thicknesses are unchanged. Designs without axial layers keep the previous single-band build.
- Tests: `physics/tests/test_m2_m3_physics_audit_fixes.py::test_p0_1_axial_layers_reach_exported_geometry_for_feasibility_fixtures`, `test_p0_1_multi_zone_enrichment_builds_distinct_fuel_materials`

## P0-2 MOX plutonium vector

- Files: `physics/neutronics/materials_builder.py`, `physics/neutronics/model_builder.py`
- Change: Elemental `Pu` is never passed to `Material.add_element`. The builder expands Pu with `mox_pu_fuel_grade`, `mox_pu_power_grade`, or a user-imported vector, scaled by the catalog Pu fraction. Missing or unknown vectors raise `MissingIsotopicVectorError`. Any other element with an empty OpenMC natural expansion fails closed the same way. Design snapshots may supply `pu_vector_preset`, `mox_pu_preset`, or `pu_isotopics`.
- Tests: `test_p0_2_mox_requires_cited_pu_vector_and_never_adds_elemental_pu`

## P1-5 Enrichment on at%-basis fuels

- Files: `physics/neutronics/materials_builder.py`
- Change: Uranium enrichment is applied for both `wt%` and `at%` catalog entries. The fresh-U wt% vector is converted to the entry basis with `IsotopicVector.to_basis` before scaling.
- Tests: `test_p1_5_at_percent_fuels_apply_enrichment`

## P1-3 Pebble-bed height key

- Files: `physics/geometry/extent.py`, `physics/neutronics/tallies.py`, `physics/neutronics/model_builder.py`
- Change: Core height resolves `cylinder_height_cm` for pebble-bed designs and `height_cm` for the other archetypes. Source box and tally meshes use that height.
- Tests: `test_p1_3_pebble_bed_height_uses_cylinder_height_cm`, `test_p1_3_pebble_bed_neutronics_model_builds`

## P1-2 Core bounding boxes

- Files: `physics/geometry/extent.py`, `physics/neutronics/tallies.py`, `physics/neutronics/model_builder.py`
- Change: The hardcoded `core_radius_cm` default of 50 cm is removed. Hexagonal cores use flat-to-flat size `(2*n_rings - 1)*pitch` and orientation. Pebble beds use `cylinder_radius_cm`. Concentric rings use the outermost `outer_radius_cm`. If the extent cannot be determined, `CoreExtentError` is raised.
- Tests: `test_p1_2_bounding_boxes_come_from_archetype_geometry_not_50_cm`

## P1-1 Hex lattice tally coordinates

- Files: `physics/neutronics/tallies.py`
- Change: `_resolve_instance_xy_cm` uses `Lattice.get_local_coordinates` and subtracts the local (x, y), matching the M4 power-mapping world-coordinate convention. Hex pin centers therefore follow OpenMC HexLattice orientation `x` or `y`.
- Tests: `test_p1_1_hex_lattice_instance_coordinates_match_openmc_geometry`

## P1-4 Radial layers on hex, pebble-bed, and concentric cores

- Files: `physics/neutronics/axial_attach.py`, `physics/neutronics/model_builder.py`
- Change: `_attach_outer_radial_layers` no longer returns the core unchanged when a cylindrical clip is absent or the root has multiple cells. Hexagonal outer prisms receive a cylindrical gap cell, then the declared radial stack. Pebble-bed and concentric-ring cores attach radial layers on the outer cylinder. Radial cells keep the `radial_{role}_{layer_id}` names required by shielding inspection. Axial Z planes on radial cells span the modeled axial stack when one is declared.
- Tests: `test_p1_4_radial_layers_attach_on_hex_pebble_and_concentric_cores`

## P1-6 Li-7 enrichment and D2O purity

- Files: `physics/neutronics/materials_builder.py`, `physics/neutronics/model_builder.py`
- Change: Design inputs `li7_enrichment_at_pct` and `d2o_purity_wt_pct` are applied as Li-6/Li-7 and H-1/H-2 vectors. Values outside the cited catalog ranges raise `CatalogRangeError`. `fuel.flibe_uf4` uses the Li-7 range declared on `coolant.flibe`. `coolant.d2o` uses the D2O purity range declared on `moderator.d2o` or `reflector.d2o`. Unspecified values keep the catalog natural Li or catalog D2O vector.
- Tests: `test_p1_6_li7_enrichment_and_d2o_purity_apply_catalog_ranges`

## P1-7 TRISO coatings and dispersion

- Files: `physics/geometry/shapes.py`, `physics/geometry/archetypes/builders.py`, `physics/geometry/packing/triso_packing.py`, `physics/geometry/subparts.py`
- Change: `TrisoChannelShape` carries optional per-layer material ids, compact height, matrix material, packing fraction, and seed. Particle universes build kernel, buffer, IPyC, SiC, and OPyC spherical shells. Missing coating ids raise; coatings are never dropped silently. Dispersed TRISO in pebbles or compacts requires explicit `packing_fraction` and `seed` and uses Random Sequential Addition. Homogenized TRISO fuel is rejected.
- Tests: `test_p1_7_triso_coatings_and_dispersion_are_explicit`
