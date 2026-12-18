# M2-T20 Pre-M2 Geometry Feasibility Report

Prepared by: Reactor Sim v2 Builder
Reviewer: Nuclear engineer (read-only sign-off requested)
Supervisor: Nova
Date: 2026-12-18
Branch: ticket/M2-T20 (off ticket/M2-T18, 71f4ce4); G1 fixed on ticket/M2-T20-g1 (off ticket/M2-T19) after Nova approval
Spec basis: Builder's Instructions Rev 5, Sections 0.8 (NN-35), 0.9, 2.1, 2.3, and 4.2 M2 ("Pre-M2 geometry feasibility check: the archetypes and geometry features can represent AP1000, RBMK-1000, and BWR/4 Mk1 through the UI only. These are test fixtures, never templates.")

## 1. Scope and method

The three benchmark cores were constructed only from user-defined sub-parts (each fixture sub-part carries "origin": "user_defined"), the registered core archetypes, axial features, control systems, and radial layers already implemented in M2-T02 through M2-T10. No geometry module was modified for this ticket. Each core was then passed through the M2-T10 pre-run geometry checks (`run_prerun_geometry_checks`), the concentric pin rules (`check_concentric_pin_rules`), axial stack validation, and radial stack validation, and the OpenMC geometry was built and sampled with `Geometry.find` to confirm that placed sub-parts appear at their intended coordinates.

Hidden fixtures (Section 0.8 NN-35, Section 0.9):

- `tests/fixtures/feasibility/ap1000_feasibility.json`
- `tests/fixtures/feasibility/rbmk1000_feasibility.json`
- `tests/fixtures/feasibility/bwr4_mk1_feasibility.json`

Each fixture is marked `"fixture_class": "hidden_automated_test_fixture"`, `"test_only": true`, `"user_visible": false`, `"design_library_entry": false`, and `"starter_template": false`. The fixtures are stored under `tests/`, outside `data/`, and the test `test_fixtures_are_not_reachable_from_shipped_data_or_ui` confirms that no file in `data/`, `frontend/src/`, or `src-tauri/src/` references them and that no production geometry module loads them. The existing `tests/test_no_templates.py` checks continue to pass.

Note on "through the UI only": the M2 geometry engine is exercised here through its Python interfaces, which are the same interfaces the UI drives. An interactive UI walkthrough is not part of this ticket and remains subject to the no-focus-stealing build rule.

All lengths are in cm (Nuclear-SI, Section 2.1). Inch values from the sources were converted with 1 in = 2.54 cm exactly.

## 2. Sources

- AP1000: Westinghouse AP1000 Design Control Document, Tier 2, Chapter 4, Revision 14 (NRC ADAMS ML063060046), Table 4.1-1 (157 assemblies, 17x17, rod pitch 0.496 in, fuel rod OD 0.374 in, clad thickness 0.0225 in, pellet diameter 0.3225 in, core barrel ID/OD 133.75/137.75 in, active fuel height 168.0 in), Table 4.3-1 (equivalent diameter 119.7 in, top and bottom reflector 10 in water plus steel, 24 guide thimbles per assembly, guide thimble 0.442 in ID x 0.482 in OD), Figure 4.2-1. VEGP 3&4 UFSAR Chapter 4 (NRC ADAMS ML17172A268), Figure 4.2-1 (8.466 in typical assembly dimension) and Figure 4.3-1 (first-core loading arrangement, row counts 3, 7, 9, 11, 13, 13, 15, 15, 15, 13, 13, 11, 9, 7, 3 = 157). AP1000 DCD Tier 2 figures (NRC ADAMS ML11221A079), Figure 2-2 (vessel ID 159.00 in, OD 176.24 in).
- RBMK-1000: IAEA INSAG-7, Annex II, "Design Features of the Soviet RBMK-1000/Chernobyl-4 Reactor" (INIS 18002704), Sections 2.1, 2.1.1, 2.1.2, 2.1.3, 2.1.5 and Table 2.1 (core height 7000 mm, equivalent diameter 11.8 m, 250 x 250 mm lattice, 1661 fuel channels, 211 CPS channels, 2488 graphite columns, block bore 114 mm, pressure tube OD 88 mm x 4 mm wall, CPS tube 88 mm x 3 mm wall, pin clad OD 13.6 mm x 0.825 mm, pellet 11.5 mm, carrier tube 15 mm x 1.25 mm, end reflectors 0.5 m, lateral reflector 1 m, shroud OD 14.52 m x 16 mm, biological shield tank ID 16.6 m / OD 19 m). NUREG/CR-6736 (PNNL-13694), Table 2.1 (pellet outer radius 0.575 cm, clad inner radius 0.5975 cm, clad outer radius 0.68 cm, carrier tube inner radius 0.625 cm, outer radius 0.75 cm) and Table 3.1 (pin centre radii 1.6 cm for the 6 inner pins and 3.1 cm for the 12 outer pins, from the RBMK critical-facility mock-up whose fuel assembly is described as similar to the RBMK).
- BWR/4 Mk1 (Peach Bottom 2): OECD-NEA BWR Turbine Trip Benchmark Volume I, Final Specifications, NEA/NSC/DOC(2001)1 Rev. 1 (2001), Section 2.2, Figure 2.2.1 (764 fuel assemblies plus 124 reflector assemblies), Tables 2.2.1 and 2.2.2.1 (assembly pitch 6.0 in, 7x7 rod pitch 0.738 in, pellet OD 1.23698 cm, clad 1.43002 cm OD x 0.08128 cm wall, gas plenum 40.64 cm, active height 365.76 cm), control blade data (half span 12.3825 cm, full thickness 0.79248 cm). EPRI NP-563 (June 1978), Tables 1, 3, 11 and 12 (channel outside dimensions 5.438 x 5.438 in, channel thickness 0.080 in, Zr-4, 185 control elements, blade travel 144 in). NRC MELCOR documentation (NRC ADAMS ML12208A448): RPV inner diameter 251 in, wall thickness 16.4 cm.

## 3. Feasibility matrix

| Item | AP1000 | RBMK-1000 | BWR/4 Mk1 (Peach Bottom 2) |
|---|---|---|---|
| Archetype used | square_prismatic_block_core (one block per assembly, pitch 21.50364 cm) | square_prismatic_block_core (one block per graphite column, pitch 25 cm) | square_prismatic_block_core (one block per assembly cell, pitch 15.24 cm) |
| Why not square_pin_lattice | Assembly pitch 8.466 in is larger than 17 x 0.496 in = 8.432 in, so the core-wide pin pitch is not uniform; a single-pitch pin lattice cannot hold the inter-assembly gap | Channel-type core of graphite blocks | Wide and narrow water gaps make the core-wide pin spacing non-uniform |
| Fuel pins | 17x17 per assembly: 264 rods, 24 guide thimbles, 1 instrument tube, placed as block channels with explicit coordinates | 18 pins on two rings (6 at 1.6 cm, 12 at 3.1 cm) plus central carrier rod, inside the pressure tube | 7x7 = 49 rods per assembly (initial 7x7 fuel, type 1) |
| Core map | 15x15 assembly grid, 157 assembly envelopes, peripheral positions filled with bypass water blocks (no blank cells) | 50x50 column grid; test arrangement with 1561 fuel-channel blocks, 195 CPS-channel blocks, 744 reflector blocks | 32x32 cell grid digitized from benchmark Figure 2.2.1: 764 fuel assemblies, 124 reflector cells, remaining cells water |
| Active height | 426.72 cm | 700 cm | 365.76 cm |
| Axial features | lower reflector 25.4 cm, active fuel, upper reflector 25.4 cm; contiguous | lower reflector 50 cm, active core, upper reflector 50 cm; contiguous | active fuel plus gas plenum 40.64 cm; contiguous |
| Control system | RCCA rod cluster, reference state ARO, validates | CPS individual rods, reference state ARI, validates | 185 cruciform blades, reference state ARI, 185 OpenMC blade cells built |
| Radial layers | water region, core barrel, downcomer, pressure vessel; contiguous, no errors | lateral reflector, shroud, biological shield tank; 2 radial gap warnings | downcomer water, pressure vessel; contiguous, no errors |
| OpenMC build | builds; sampled points land in pellet, matrix water | builds; sampled points land in pellet, clad, carrier rod, pressure tube, graphite rings | builds |
| Pin fuel-clad rules | pass | pass | pass |
| Pre-run checks | 0 issues, run not blocked | 0 OVERLAP_BLOCK_CHANNELS errors after the G1 fix (was 40 false positives) and 2 RADIAL_LAYER_GAP warnings (gap G5); run not blocked | 0 issues, run not blocked |
| Verdict | Feasible, with documented approximations A1-A4 | Representable as geometry; G1 resolved, and coolant inside the pressure tube is not represented (G2) | Feasible, with documented approximations B1-B4 |

## 4. Documented approximations

AP1000:
- A1. The welded core shroud follows the core periphery and is not cylindrical; its thickness is not tabulated in the extracted DCD tables. It is not modelled as a separate radial layer. The radial stack starts at the half-width of the 15x15 assembly lattice (161.2773 cm).
- A2. The square lattice bounding box of the 15x15 grid has a corner radius of about 228.1 cm, which extends beyond the barrel inner radius (169.8625 cm) and the vessel inner radius (201.93 cm), because the corner cells of the rectangular lattice lie outside the circular vessel. The M2-T10 checks do not test lattice corners against radial layers. Clipping a rectangular lattice by a cylinder is not supported.
- A3. Spacer grid axial elevations and plenum lengths were not extracted from the DCD tables used, so spacer grid and gas plenum layers are not included for AP1000. The features exist in the axial module.
- A4. RCCA rodlets are represented by the RCCA bank definition only; the rodlet outer diameter was not extracted, so no rodlet radius is asserted. Guide thimbles are modelled with the upper-section dimensions (0.442 in ID x 0.482 in OD); the dashpot (lower) section is not separately modelled.

RBMK-1000:
- R1. The exact channel map (INSAG-7 Figure 2.1a) is a drawing and was not digitized. The fixture uses a 50x50 test arrangement: columns within the 590 cm equivalent core radius are core columns, CPS blocks are placed on every third row and column intersection, and the rest are fuel blocks. Resulting counts are 1561 fuel-channel blocks and 195 CPS-channel blocks, versus the cited 1661 and 211. This arrangement is not the plant map.
- R2. Enrichment zone uses 2.0 wt%, the feed enrichment cited for later RBMK-1000 units.
- R3. The CPS absorber radius (3.2825 cm, half of the 6.565 cm absorber tube OD) is taken from NUREG/CR-6736 Table 3.1 (mock-up) and is used only as a control sub-part definition.
- R4. Graphite density in INSAG-7 is 1.65 g/cm^3; the shipped GR-280 catalog record is 1.67 g/cm^3. Geometry only references the material id.

BWR/4 Mk1:
- B1. The channel box is a square annulus. The block builder fills the block interior outside the placed pins with one matrix material, so the channel box is represented by a coolant-filled square envelope of the channel outside width (13.81252 cm) inside the 15.24 cm pitch cell, with bypass water outside it. The Zircaloy-4 channel wall (0.080 in) is not a separate region.
- B2. Only the initial-core 7x7 type 1 fuel is modelled; the cycle 2 core also contained 8x8 reload assemblies (188 assemblies at the turbine trip test).
- B3. Control blade positions are a test arrangement (185 positions, matching the cited count of 185 control elements) and not the plant blade map. Blade wings are modelled by the cruciform builder as two rectangular arms; the cited tip radius 0.39624 cm is not modelled.
- B4. BWR blades enter from the bottom, while the control insertion model applies top-entry insertion. With reference state ARI (insertion fraction 1.0) the full blade span is built, so the reference state geometry is correct, but partial insertion positions would be mirrored axially.
- B5. The core shroud inner diameter was not legible in the extracted EPRI NP-563 shroud drawing, so the radial stack runs from the lattice half-width (243.84 cm) through downcomer water to the vessel inner radius (318.77 cm) and vessel wall. The shroud is not a separate layer.

## 5. Gaps requiring a decision or follow-up

- G1 (RBMK-1000, pre-run overlap check): RESOLVED on ticket/M2-T20-g1. Originally, check_block_channel_web_clearances compared channel centre distances with the sum of bounding radii, so the annular pressure tube, graphite rings, and carrier rod were treated as solid disks of their outer radius, and the pins and carrier rod physically inside the tube bore were reported as overlapping (40 OVERLAP_BLOCK_CHANNELS errors). The block web check now evaluates annular channel sub-parts on their true [r_in, r_out] shells: two circular channel regions overlap only if their outer disks meet and neither lies wholly inside the bore of the other, and boundary contact between nested concentric shells that share a radius is not an overlap. Pairs of solid channels keep the original bounding-radius rule. The RBMK-1000 fixture now reports 0 OVERLAP_BLOCK_CHANNELS errors and is not blocked; only the 2 RADIAL_LAYER_GAP warnings (G5) remain. Unit tests cover a pin wholly inside an annular bore (not an overlap), a pin intersecting the shell (overlap), a pin outside the shell (not an overlap), nested concentric annuli (contact only, not an overlap), and offset annuli (overlap).
- G2 (RBMK-1000, coolant inside the pressure tube). The bore of the annular pressure tube is filled by the block matrix material (graphite), not by coolant, because sibling channel placements subtract only the annulus itself. The built geometry therefore has graphite, not water, between the fuel pins inside the channel. Proposed follow-up: allow a placed annular channel to carry an interior fill, or support nested channel placements.
- G3 (materials). Zr-1%Nb pin cladding and Zr-2.5%Nb pressure tubes and carrier rods are not in the shipped clad catalog. The fixtures reference `clad.zircaloy_2` as the nearest shipped zirconium alloy for geometry material-id resolution only. This is a catalog gap for Nuclear engineer review; no new material was created.
- G4 (rectangular lattice versus cylindrical boundary). See A2. Applies to any core whose assembly grid corners fall outside the vessel.
- G5 (RBMK-1000 radial layers). The radial stack has two unfilled gaps: 34.4 cm between the lateral reflector outer radius (690 cm) and the shroud inner radius (724.4 cm), and 104 cm between the shroud outer radius (726 cm) and the biological shield tank inner radius (830 cm). The intermediate media are not identified with cited materials in the sources used, so no material was assigned. The gaps are warnings, and the pre-run report counts them as undefined regions.

## 6. Verification

Run in the ticket/M2-T20 worktree on BiggestBlackbox. Results are recorded in the ticket report to Nova.

G1 fix verification on ticket/M2-T20-g1: physics/tests/test_geometry_feasibility.py passes, including the new annular-versus-solid overlap unit tests and the RBMK-1000 check of 0 OVERLAP_BLOCK_CHANNELS errors; AP1000 and BWR/4 Mk1 pre-run checks remain clean.

## 7. Review status

Staged for Nuclear engineer read-only review. Not merged to main.
