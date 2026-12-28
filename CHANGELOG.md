# Changelog

All notable changes to Reactor Sim v2 are documented in this file.

## [Milestone 4] - Unreleased

Full-Core 3D TH, CHF/DNBR and Power Conversion (M4-T01 onward).

### Added
- M4-T11: Added physics/thermal_hydraulics/chf.py with 2006 Groeneveld look-up table CHF by trilinear interpolation and approved K1-K8 correction factors, D2O fluid-to-fluid scaling, pin DNBR and MDNBR, iterative BWR channel CPR and MCPR, the W-3 PWR cross-check inside its cited range, and built-in cited DNBR/MCPR limit selection that rejects free numeric entry. Table nodes and Feldman (2014) interpolated examples are reproduced from the M4-T01 staged table. See docs/M4_T11_CHF_DNBR_MCPR.md.
- M4-T09: Added physics/thermal_hydraulics/natural_circulation.py with the closed-loop buoyancy/momentum balance, bisection solution of loop mass flow using M4-T05 Churchill (1977) friction and cited K-losses, parallel-channel equal-dP distribution, Churchill and Chu natural convection, the approved Richardson-number mixed-convection rule, and H2O two-phase natural circulation using M4-T08 Friedel friction and void-weighted elevation density. Missing loop inputs raise MissingTHInputError. Loop mass-flow results carry an unvalidated loop solver flag and usable_for_final_margins False because no retrieved cited loop case was reproduced from published inputs. Mixed-convection Nu_F for He, CO2/sCO2, FLiBe and FLiNaK reuses M4-T07; FLiBe-UF4 keeps the T07 refusal. See docs/M4_T09_Natural_and_Mixed_Circulation.md.
- M4-T07: Added physics/thermal_hydraulics/gas_regime.py with H1/H2/H4 gas Nusselt numbers using CoolProp Helium and CarbonDioxide, the approved variable-property correction (T_b/T_w)^0.5 when T_w/T_b > 1.2, near-critical CO2 flags on the approved band, refusal of unstaged Jackson (2002) evaluation, and an axial gas-channel solver.
- M4-T07: Added physics/thermal_hydraulics/molten_salt.py with H1/H2 molten-salt Nusselt numbers using ORNL FLiBe and FLiNaK properties, Sieder-Tate (mu_b/mu_w)^0.14 or (Pr_b/Pr_w)^0.11, freezing flags below the cited melting points, Poppendiek Eq. (15) fuel-salt internal generation, and refusal of FLiBe-UF4 property evaluation.
- M4-T07: Added physics/thermal_hydraulics/pebble_bed_th.py with Wakao, KTA 3102.2, Gnielinski packed-bed and KTA 3102.3 correlations, Ergun comparison, superficial-velocity Reynolds number, and the M2 design packing fraction from the M4-T03 pebble-bed mesh.
- M4-T07: Added physics/tests/test_m4_t07_gas_regime.py, test_m4_t07_molten_salt.py, test_m4_t07_pebble_bed_th.py and docs/M4_T07_Gas_and_Molten_Salt_Regimes.md.
- M4-T08: Added physics/thermal_hydraulics/boiling.py with Bergles-Rohsenow (1964) onset of nucleate boiling, Thom (1965) subcooled boiling in the approved SI form, Chen (1966) saturated boiling using the CTF curve fits for F and S, and an axial regime map for single-phase liquid, subcooled boiling, saturated boiling and post-CHF. Post-CHF is identified only from a supplied CHF value or flag; the CHF correlation remains M4-T11. D2O boiling heat transfer is refused because B1, B2 and B3 apply to H2O only.
- M4-T08: Added physics/thermal_hydraulics/two_phase.py with equilibrium quality, Saha-Zuber onset of significant void, Chexal-Lellouche void fraction from EPRI NP-3989-SR Revision 1 (the 1992 paper cited on the approved record was not retrieved), Friedel (1979) two-phase friction from IAEA (2024) Eqs. (571)-(575), void-weighted elevation density, and the boiling channel solver. Subcooled flow quality after OSV has no approved relation, so void fraction and two-phase pressure drop are refused there. Saha-Zuber (1974) numeric validity ranges were not retrieved and those evaluations are not usable for final margins.
- M4-T08: Added physics/tests/test_m4_t08_boiling_two_phase.py, including reproduction of the approved Bergles-Rohsenow and Thom formulas, CTF Chen factors, IAEA Friedel equations, and EPRI NP-3989-SR Table A-1 void-fraction samples, and docs/M4_T08_Two_Phase_Boiling_Channels.md.
- M4-T10: Added physics/thermal_hydraulics/conduction.py, physics/thermal_hydraulics/gap.py and physics/materials/thermal_expansion.py. Radial fuel and clad conduction is solved by finite volumes with registry k(T, Bu, p) iterated on temperature; constant conductivity is not used in production solves. Gap conductance follows CTF Theory Manual 4.4 Section 11.2 Eqs. (443)-(457) with US-to-SI conversion. Gap width follows cited UO2 and Zircaloy thermal expansion. Bonded metallic fuel uses bond conductivity directly. TRISO multilayer spherical conduction uses cited layer properties. Missing gap, porosity, burnup, fabrication temperature and operating gap pressure inputs raise. See docs/M4_T10_Radial_Conduction_and_Gap.md.
- M4-T10: Added physics/tests/test_m4_t10_conduction_and_gap.py, including the analytic constant-k cylinder verification case, IAEA-TECDOC-1496 UO2 expansion Table 1, CTF Table 20 helium conductivity, missing-input refusals, temperature-dependent pin conduction, bonded U-10Zr/sodium/HT-9 conduction and TRISO multilayer conduction.
- M4-T15: Added ANSI/ANS-5.1-2005 decay heat (model ans_5_1_2005) from NRC DG-3050 Table 1, with G(t) from RELAP-7 Eq. (931) for cooling time below 1e4 s. U-239/Np-239 constants, Gmax, and 2005 uncertainties are source_coefficients_unavailable and refuse evaluation. ANSI/ANS-5.1-2014 Cs-134 and other-actinide additions are not included; cooling times above 1e4 s are flagged and are not usable for final margins.
- M4-T06: Added physics/thermal_hydraulics/liquid_metal.py, re-exported from physics/thermal_hydraulics/__init__.py, with L1 Mikityuk (2009) rod-bundle Nusselt (30 <= Pe <= 5000, 1.1 <= P/D <= 1.95), L2 Skupinski et al. (1965) tube Nusselt (58 <= Pe <= 1.31e4, 0 <= Pr <= 0.1, 1e4 <= Re <= 5e6) and L3 Seban-Shimazaki (1951) tube cross-check, upgraded Cheng-Todreas (2018) wire-wrapped bundle friction with Rehme (1973) cross-check, cited freezing and boiling checks for Na, Pb, LBE and NaK-78, and the axial liquid-metal channel solver (enthalpy rise, T_b, Pe, Nu, T_co, T_ci with k_clad(T), pressure drop, usable_for_final_margins).
- M4-T06: Out-of-range Peclet, P/D, Reynolds, Prandtl, property, freezing and boiling states carry explicit flags and are never silently extrapolated. Pb and LBE boiling points are OECD-NEA (2015) Eqs. (2.7) and (2.9): 2021 K and 1927 K. NaK-78 boiling is Foust (1972) 785 degC (estimate).
- M4-T06: Added physics/tests/test_m4_t06_liquid_metal.py, docs/M4_T06_Liquid_Metal.md, L1/L2/L3 and LM-FREEZING-FLAG correlation records, and transcribed F6 validity ranges.
- M4-T05: Added physics/thermal_hydraulics/friction.py with the Churchill (1977) Darcy friction factor (coefficient 2.457, explicit relative roughness, eps/D outside 0-0.05 flagged), laminar 64/Re and Colebrook-White handbook references, Subbotin et al. (1972) laminar bare-rod bundle friction with IAEA (2024) Table 33 K values, Cheng-Todreas (1986) bare-rod bundle friction for square and triangular arrays (DOE/ET/37240-109 bare-rod constants, laminar, transition and turbulent regimes, P/D 1.0-1.42), friction, cited form-loss, elevation and acceleration pressure drops, total channel pressure drop, and a parallel-channel flow distribution solver enforcing equal channel pressure drop and conserved total mass flow.
- M4-T05: Added physics/thermal_hydraulics/forced_convection.py with H1 laminar Nusselt numbers (4.364 uniform heat flux, 3.658 uniform wall temperature), H2 Gnielinski (1976) with the Petukhov friction factor, linear H1-H2 blending across 2300 < Re < 3000, the H3 Dittus-Boelter cross-check (Re >= 10^4, 0.6 <= Pr <= 160, L/D >= 10), the H4 Weisman (1959) rod-bundle multiplier, cylindrical clad conduction with temperature-dependent k_clad(T) from the M4-T02 registry iterated on clad temperature, and the axial single-phase channel solver for H2O and D2O: enthalpy integration from M4-T03 mapped cell powers with T_from_h (M4-T04), bulk, clad outer and clad inner temperatures, saturation checks for M4-T08, local pressure from the channel pressure drop, and usable_for_final_margins propagation.
- M4-T05: Added physics/tests/test_m4_t05_forced_convection.py (102 tests) and docs/M4_T05_Forced_Convection.md.
- M4-T04: Added physics/thermal_hydraulics/coolant_properties.py, re-exported from physics/thermal_hydraulics/__init__.py, with evaluate_coolant_state (rho, k, cp, mu, h, Pr at T [K] and P [Pa]), coolant_property, T_from_h (inverse T(h, P) for axial enthalpy integration), saturation_properties, saturation_temperature_K and saturation_pressure_Pa for H2O and D2O, and IF97::Water vs Water cross-check helpers, for all 10 coolants H2O, D2O, He, CO2/sCO2, Na, Pb, LBE, NaK-78, FLiBe and FLiNaK.
- M4-T04: H2O uses CoolProp 8.1.0 IF97::Water as primary backend with CoolProp Water (IAPWS-95) as fallback and cross-check, recording the backend per property; D2O, He and CO2 use CoolProp HeavyWater, Helium and CarbonDioxide; Na, Pb, LBE, NaK-78, FLiBe and FLiNaK reuse the M4-T02 thermophysical registry and M2 density registry, with h(T) - h(T_ref) as the analytic integral of the registered cp(T) from documented reference temperatures (cited melting points; 398.0 K for LBE via lbe_oecd_nea_2015_state). FLiBe-UF4 is refused with SourceCoefficientsUnavailableError.
- M4-T04: Out-of-range states (catalog T and P ranges, per-property cited ranges, cited melting points, sodium normal boiling point, backend domain errors, two-phase (T, P) saturation states) carry explicit out_of_validity_range flags with correlation, variable, value and valid_range, and set usable_for_final_margins False, with no clamping or silent extrapolation. CO2 states report the approved near-critical band as information for M4-T07.
- M4-T04: Added physics/tests/test_m4_t04_coolant_properties.py (138 tests, including IAPWS-IF97 verification points, PWR, BWR saturation, D2O, He, sCO2 and liquid-metal/salt reference states, dh/dT = cp and T_from_h round trips) and docs/M4_T04_Coolant_Properties.md.
- M4-T03: Added physics/thermal_hydraulics (mesh.py, power_mapping.py, inputs.py) with the full-core 3D TH mesh and channel map for square and hexagonal pin lattices, block cores, pebble beds and molten-salt concentric channels, indexed by (channel_id, radial_position, axial_zone), with subchannel flow area, heated and wetted perimeters and hydraulic diameter.
- M4-T03: Added power mapping of per-pin per-axial-zone power from the M3 pin_axial_fission_power statepoint tally (pin lattices and block cores) and mesh_3d_flux_heating (pebble beds and ring channels), reporting Q, q''', q' and q'' per 3D TH cell, enforcing power conservation against the core thermal power within relative tolerance 1e-6, reproducing the peaking hot-pin q'(z) in kW/m exactly, and propagating usable_for_final_margins so runs not usable for final margins stay False.
- M4-T03: Added optional explicit thermal_hydraulics design inputs to docs/schemas/design.schema.json (natural_circulation_loop, form_loss_coefficients, gap_fill_gas, surface_roughness_m, emissivity) with no defaults, and MissingTHInputError checks that block dependent calculations and list missing fields.
- M4-T03: Added physics/tests/test_m4_t03_th_mesh_and_power_mapping.py and docs/M4_T03_TH_Mesh_and_Power_Mapping.md.
- M4-T01: Added docs/M4_Correlation_Approval_Record.md recording all 21 Nuclear engineer pre-M4 thermal-hydraulics correlations sign-off verdicts (4 approved, 17 approved with changes, 0 rejected) and Astra's recorded approvals relayed by Nova.
- M4-T01: Staged data/thermal_hydraulics/approved_correlations.json with 60 approved correlation, rule, limit and coupling records covering all 21 checklist items, including the approved review changes (IF97::Water primary for H2O, LBE enthalpy integral terms, Gnielinski transition blending, Dittus-Boelter Re >= 10^4, Weisman bundle multiplier, Cheng-Todreas replacing Presser, Richardson-number boundaries, Thom SI form with 22.65, Picard criteria, WMP temperature settings and pebble-bed superficial-velocity definitions).
- M4-T01: Added the 24-pressure 2006 Groeneveld CHF look-up table (11592 entries) as data/thermal_hydraulics/groeneveld_2006_chf_lut.json with the unmodified MIT-licensed raw source file, SHA-256 checksums, and cross-verification against Groeneveld et al. (2007) Appendix B, NUREG/KM-0011 Appendix C and the Feldman (2014) ANL/GTRI/TM-14/1 verification triads.
- M4-T01: Added docs/schemas/th_correlation_record.schema.json and docs/schemas/groeneveld_2006_chf_lut.schema.json, and wired thermal-hydraulics record validation into data/schema_validator.py.
- M4-T01: Added physics/tests/test_m4_correlation_records.py and M4 source entries in SOURCES.md.
- M4-T02: Added physics/materials/thermophysical_registry.py, re-exported from physics/materials/thermophysical.py, registering all 89 catalog thermal_conductivity_model, specific_heat_model and viscosity_model IDs. 62 IDs evaluate cited formulas or tables with cited validity ranges; 27 IDs whose cited coefficients could not be verified are registered as source_coefficients_unavailable and refuse evaluation instead of using invented constants. Unknown IDs raise KeyError. Out-of-range evaluations return the cited-expression value with an explicit out_of_validity_range flag (correlation, variable, value, valid_range) and usable_for_final_margins False, with no clamping or table extrapolation. See docs/M4_T02_Thermophysical_Registry.md.
- M4-T02: Fixed lbe_oecd_nea_2015_state h(T) by adding the missing cp(T) integral terms +(1.25e-5/3)*(T**3 - 398.0**3) + 4.56e5*(1/T - 1/398.0) (OECD-NEA 2015 Eq. 2.55). h(T) now matches numerical integration of cp(T) over [400, 1100] K; the previous relative error was 1.6e-3 at 500 K, 2.2e-2 at 800 K and 4.6e-2 at 1100 K.
- M4-T02: Added physics/tests/test_m4_t02_thermophysical_registry.py.

### Changed
- M4-T04a: Fixed `physics/neutronics/tallies.py` `_LATTICE_TOKEN_RE` so OpenMC `determine_paths()` lattice tokens such as `l269(6,0)` parse correctly and `_resolve_instance_xy_cm` records world (x, y) centers for block-core fuel instances (aligned with `physics/thermal_hydraulics/power_mapping.py`).
- M4-T02: Closeout per the Nuclear engineer read-only consultation of Dec 21, 2026. Unblocked 11 thermophysical model IDs with verified open sources: triso_buffer_k (PARFUME INL/EXT-18-44631 Rev. 0 Section 6.6, numerator with rho_0, explicit rho_g_cm3), u10zr_kim_2014_k (FCRD handbook Eq. 78, Ogata), u10zr_metallic_cp (FCRD handbook Eq. 27), ht9_leibowitz_1988_cp (PNNL-39258 MatLib-1.2.2 Eq. 3-40), rpv_steel_asme_k (MATPRO Table 14-7), inconel_718_asme_k (MATPRO Table 10-2), inconel_718_asme_cp (MATPRO Table 10-1 solid enthalpy slope), graphite_iaea_1154_k (grade ig110 from NRC TLR/RES/DE/REB-2021-08 Fig. 2-10, grade gr280 from IAEA 2008 tutorial Table 4.7 with orientation), zrh_simnad_1981_cp (MARVEL INL/RPT-22-68555 Rev. 2 Eq. 14), zrh_simnad_1981_k (derived from MARVEL Eqs. 7, 9, 11, 12 and 14) and beo_tprc_k (IAEA 2008 tutorial Table 4.19). hastelloy_n_ornl_k and hastelloy_n_ornl_cp stay source_coefficients_unavailable because the recommended ORNL-TM-871 tables could not be retrieved and verified. Registry now has 73 evaluating models and 16 unavailable models out of 89.
- M4-T02: Replaced mox_carbajo_2001_k with ORNL/TM-2000/351 Eqs. (6.1) and (6.3)-(6.7) (700-3100 K, 3-15% Pu/(Pu+U), Lucuta FD, FP, FR and FM porosity factor) and mox_carbajo_2001_cp with ORNL/TM-2000/351 Eq. (4.6) mole-fraction weighting at the catalog y = 0.0465.
- M4-T02: Tagged flibe_ornl_2006_k, flibe_ornl_2006_cp and triso_pyc_k as cited_temperature_independent and recorded the Nuclear engineer NN-46 findings, including the documented triso_pyc_k compromise for Nova.
- M4-T02: Models shared by catalog materials with different grades or compositions (triso_buffer_k, graphite_iaea_1154_k, zrh_simnad_1981_cp, zrh_simnad_1981_k) require explicit material parameters and assume no default.
- M4-T02: Updated physics/tests/test_m4_t02_thermophysical_registry.py and docs/M4_T02_Thermophysical_Registry.md for the closeout.
- M4-T02: Updated data/calibration/preset_budgets.json accuracy_criterion.shannon_entropy_criterion_review_status from proposed_for_m3_t22_review to approved_by_nuclear_engineer_and_nova_2026_12_21 (cosmetic label, approved by Nova).

## [Milestone 3] - 2026-12-21

OpenMC 3D Neutronics and Reactivity Suite (M3-T01 through M3-T24). Details and exit-check evidence are in docs/M3_Milestone_Report.md. M3-T25 (M2-T21 weapons-limit enforcement rules W1-W5) is held blocked_on_gate_4 until Astra grants Gate 4 sign-off.

### Added
- M3-T01: Explicit interior_fill support on annular channel sub-parts (Nuclear engineer watch item G2), including RBMK-1000 bore coolant.
- M3-T02: Explicit cylindrical_clip boundary support for rectangular lattices and pre-run lattice-corner vs radial-layer overlap checks (watch items G4/A2).
- M3-T03: Explicit square-annulus block wall support (B1, BWR channel box wall) and explicit top_entry/bottom_entry control insertion direction (B4).
- M3-T04: Full-core 3D OpenMC model builder that writes materials.xml, geometry.xml, settings.xml and tallies.xml into the job folder.
- M3-T05: Ordered pre-run gate registry running the existing M2 checks before job folder creation, with an extensible PreRunRule interface.
- M3-T06: Serial job queue and multi-run job orchestration.
- M3-T07: OpenMC 0.16.0 eigenvalue runner with live events.jsonl events, Pause/Resume checkpoints, Cancel, and error reporting.
- M3-T08: Shannon entropy per batch, the shannon_entropy_stationarity_v1 convergence criterion, unconverged_source warning, and float64 entropy plot data.
- M3-T09: 6-sigma k-effective std-dev trigger, maximum batch cap, float64 storage, and uncertainty-tied k-eff display; runs that miss the criterion are Unverified.
- M3-T10: Quick/Standard/High preset registry and custom-run toggle (budgets calibrated in M3-T21).
- M3-T11: Pin/cell/assembly power, 3D mesh flux and heating, radial and axial profiles, power normalization, and tally_summary schema; tally uncertainty thresholds are advisory warning flags.
- M3-T12: Core flux energy spectrum group structures (SHEM-361, CASMO-70, CASMO-2, ECCO-33, VITAMIN-J-175, CCFE-709 and custom eV edges) and lethargy flux.
- M3-T13: Peaking factors F_xy, F_dH, F_z and true 3D F_Q with correlated 1-sigma uncertainties, and hot-pin axial q'(z) in kW/m for the M4 thermal-hydraulics handoff.
- M3-T14: Explicit accuracy_tier on every single-run and multi-run result, with no silent upgrades.
- M3-T15: All 6 reactivity coefficients by exact paired OpenMC runs, automatic on High and selectable on Quick and Standard, plus N-1 shutdown margin.
- M3-T16: Control curve sweeps from ARO to ARI, integral and differential worth curves, k-range bar, and N-1 shutdown margin parity.
- M3-T17: Criticality search over enrichment, rod position, drum angle, core size and boron concentration through live OpenMC runs in SerialJobQueue.
- M3-T18: Moderator-to-fuel ratio and reflector sizing optimizers, sensitivity sweeps, and optimizer toggle reactivity through live OpenMC runs.
- M3-T19: Two-library k-eff sensitivity on ENDF/B-VIII.0 and ENDF/B-VII.1 with manifest verification, significance judgment, and worst-case selection.
- M3-T20: Coupled neutron-photon shielding transport out to the external building, dose-rate tallies with ICRP-116 AP flux-to-dose coefficients, and radial (r, z) heatmap data.
- M3-T21: Measured preset calibration on BiggestBlackbox with live OpenMC 0.16.0 runs on the hidden verification fixtures, calibrated preset budgets, and docs/M3_T21_Calibration_Report.md.
- M3-T22: Nuclear engineer read-only physics and provenance review of M3 criteria and results (10 items approved, 3 approved with changes); outcome recorded in docs/M3_T22_Review_Outcome.md.
- M3-T23: Live run progress, results and plot data through the localhost API and Tauri IPC from events.jsonl, five plot series for SVG and PNG export, cancellation that discards results, and typed frontend clients.
- M3-T24: M3 exit check and docs/M3_Milestone_Report.md.

### Changed
- M3-T13: Pin power and hot-pin q'(z) tallies switched to true per-physical-pin-instance filtering (commit 4431dab).
- M3-T23 (approved M3-T22 review feedback): spectrum lethargy clamp applies only to a zero lower edge, with validation that every upper edge exceeds its effective lower edge; preset group-structure list derived from spectrum SUPPORTED_GROUP_STRUCTURES; calibrated Standard and High runs have no default 600 s timeout; Standard and High settings.batches lowered to the trigger floor of inactive + 500 (937) with max batch cap 16943; High per-run budget aligned to sigma_k <= 8.333e-5; final statepoint written for trigger runs; production model builder sets source_rejection_fraction = 0.001 with provenance and a failure diagnostic; M3-T08 and M3-T11 sign-offs recorded; delta_rho = rho(pert) - rho(ref) sign convention documented.

### Held
- M3-T25: M2-T21 weapons-limit enforcement rules W1-W5 remain blocked_on_gate_4, awaiting Astra's Gate 4 sign-off on the M2-T21 proposal.

## [M2-T22] - 2026-12-18

### Added
- M2-T22: Added docs/M2_T19_Nuclear_Engineer_Signoff.md recording Nuclear engineer's verbatim written Gate 1 (M2-T19) physics and provenance sign-off and M2-T20 geometry feasibility sign-off (December 18, 2026), including the non-blocking M3/M4 watch items.
- M2-T22: Added docs/M2_Milestone_Report.md with the M2-T01 through M2-T22 branch and commit table, the full M2 exit verification results, the Gate 1 through Gate 5 status, and the M3/M4 watch items.

### Changed
- M2-T22: Updated the top-level verified_by of all 67 material catalog JSON files under data/materials/ to "Nuclear engineer (Gate 1 M2-T19 sign-off, 2026-12-18)" after the Gate 1 sign-off; no other record value changed. The 3 isotopics presets have no top-level verified_by and are unchanged.

## [M2-T20-g1] - 2026-12-18

### Fixed
- M2-T20 G1 (Nova approved): check_block_channel_web_clearances in physics/geometry/checks/overlap_rules.py now checks annular channel sub-parts on their true [r_in, r_out] shells instead of solid outer-radius disks, so a component wholly inside the bore of an annular shell is not reported as overlapping and nested concentric shells that only touch at a shared radius are not overlaps. Pairs of solid channels keep the original bounding-radius rule. The RBMK-1000 feasibility fixture now reports 0 OVERLAP_BLOCK_CHANNELS errors and is not blocked by the pre-run checks.

### Changed
- M2-T20 G1: Replaced the RBMK-1000 documented-gap test in physics/tests/test_geometry_feasibility.py with a test asserting 0 OVERLAP_BLOCK_CHANNELS errors, and added annular-versus-solid overlap unit tests. Updated docs/M2_T20_Geometry_Feasibility_Report.md to record G1 as resolved.

## [M2-T19] - 2026-12-18

### Fixed
- M2-T19 Gate 1 B1: Changed the heavy water hydrogen entry from constituent H (natural hydrogen, 99.9885 percent H-1) to nuclide H2 (deuterium) at 20.1133 wt% in data/materials/coolants/d2o.json, moderators/d2o.json, and reflectors/d2o.json, so OpenMC builds deuterium and the c_D_in_D2O thermal scattering law applies.
- M2-T19 Gate 1 B2: Corrected the porous graphite S(alpha,beta) table names to the case-sensitive OpenMC names c_Graphite_10p (IG-110) and c_Graphite_30p (GR-280) in s_alpha_beta_table.table and s_alpha_beta_table.provenance.value of the moderator and reflector records, and in physics/tests/test_sab_and_import.py, matching the ENDF/B-VIII.0 cross_sections.xml.
- M2-T19 Gate 1 B3: Set nominal_temp_K to 298.15 K (25 deg C) for the H2O and D2O coolant, moderator, and reflector records so the PNNL-15870 Rev. 2 nominal densities (0.997 and 1.1044 g/cm^3, 25 deg C values) agree with CoolProp 8.1.0 IAPWS-95 at 101325 Pa (0.997048 and 1.104468 g/cm^3, differences below 1e-4 g/cm^3).

### Changed
- M2-T19: Aligned coolant.flinak nominal density (2.0191095 g/cm^3 at 973.0 K), its citation, the density_correlation citation, and flinak_ornl_2006_liquid in physics/materials/density.py to the single ORNL/TM-2006/12 Table 4 equation rho = 2.530 - 0.00073*T(deg C) g/cm^3.
- M2-T19: Aligned coolant.lbe nominal density (10.259461 g/cm^3 at 623 K), its citation, the density_correlation citation, lbe_oecd_nea_2015_liquid in physics/materials/density.py, and lbe_oecd_nea_2015_state in physics/materials/thermophysical.py to OECD-NEA 2015 (NEA No. 7268) Eq. 2.30, rho(T) = 11065 - 1.293*T kg/m^3.
- M2-T19: Capped the verified range of the ASTM C996 / ORNL/TM-2005/39 U-234 correlation at LEU/HALEU enrichment [0.711, 20.0] wt% U-235 in data/materials/isotopics_presets/fresh_enriched_u_correlation.json and physics/materials/isotopics.py (new u234_correlation_verification_status helper returning extrapolated outside that range); enrichment remains selectable up to 99 wt% U-235.

## [M2-T17] - 2026-12-18

### Added
- M2-T17: Added data/nuclear_data_manifest.json for the Gate 3 Option B libraries ENDF/B-VIII.0 (primary) and ENDF/B-VII.1 (second library), recording exact download URLs, release versions, archive byte sizes and SHA-256 checksums, extracted sizes and file counts, cross_sections.xml SHA-256 checksums, S(alpha,beta) table inventories, licenses, and tarball cleanup status (both .tar.xz archives deleted after verification, 5,080,882,636 bytes reclaimed).

### Changed
- M2-T17: Changed the default manifest path of data/nuclear_data/verify_manifest.py from data/nuclear_data/manifest.json to data/nuclear_data_manifest.json, so the verifier checks each library's cross_sections.xml SHA-256 on disk under /home/drewm/reactor_sim_v2_data/nuclear_data/.
- M2-T17: Recorded nuclear data provenance in SOURCES.md and nuclear data library licenses in LICENSES.md.

## [M2-T20] - 2026-12-18

### Added
- M2-T20: Added hidden pre-M2 geometry feasibility fixtures for AP1000, RBMK-1000, and BWR/4 Mk1 (Peach Bottom 2) under tests/fixtures/feasibility/, marked test-only and never loaded by any user-facing catalog or Design Library (Sections 0.8 NN-35 and 0.9).
- M2-T20: Added physics/tests/test_geometry_feasibility.py, which builds each benchmark only from user-defined sub-parts, registered archetypes, axial features, control systems, and radial layers, and runs the M2-T10 pre-run geometry and overlap checks.
- M2-T20: Added docs/M2_T20_Geometry_Feasibility_Report.md with the feasibility matrix, documented approximations, and gaps (RBMK-1000 annular bounding-radius false overlap in the block web check; coolant inside the RBMK pressure tube; Zr-Nb alloys absent from the clad catalog).

## [Unreleased]

### Added
- M2-T10: Implemented explicit mathematical overlap rules (`physics/geometry/checks/overlap_rules.py`: Euclidean pin/block clearances, exact square/hex hydraulic diameter, differential thermal-expansion gap, ASME BPVC Sec. III thin-wall hoop-stress clad thickness) and pre-run geometry checks (overlaps, undefined regions, missing materials) with suggested fixes and zero silent auto-adjust.
- M2-T09: Implemented blank-cell pre-run blocking and core growth (`physics/geometry/blank_cells.py`) with Section 2.3 regression tests (blank core grown twice stays uniformly void, patterned core extends seamlessly, void cells block runs without inserting placeholder materials) and frontend conspicuous hazard hatch & quick-fix warning (`frontend/src/components/BlankCellHatch.tsx`).
- M2-T08: Implemented deterministic seeded pebble-bed random packing (`physics/geometry/packing/pebble_packing.py`) with locally computed first-principles packing-fraction bounds, plus `pebble_bed` and `concentric_rings` archetypes, completing all 6 v2.0 MVP archetypes in `DEFAULT_REGISTRY`.
- M2-T07: Implemented ordered, non-overlapping user-defined radial layers out to the external building (`physics/geometry/radial/layers.py`: reflector, core barrel, downcomer, pressure vessel, thermal shield, biological shield, building structure) with OpenMC annular cell construction and radial tally bin export for M5 shielding/dose heatmaps.
- M2-T06: Implemented user-defined control systems (`physics/geometry/control/systems.py`: individual rods, rod clusters, rotating drums, cruciform blades, burnable poison pins and coatings, and combinations) with reference control states (`ARO`, `ARI`, `critical_search`, `user_defined_position`), geometry-bounded insertion validation, and OpenMC cell builders.
- M2-T05: Implemented axial features (`physics/geometry/axial.py`: enrichment zones in wt%, axial blankets, gas plena, spacer grids, end caps, upper/lower reflectors) with strict `z_top_cm > z_bottom_cm` enforcement, contiguous gap/overlap validation, shared-ZPlane OpenMC stack builder, and `enrichment_wt_pct` in `design.schema.json`.
- M2-T04: Implemented heterogeneous OpenMC builders and viewport primitives for `square_pin_lattice`, `hexagonal_pin_lattice`, `square_prismatic_block_core`, and `hexagonal_prismatic_block_core` archetypes, supporting flow around pins, multiple channels in blocks, pins inside blocks, pool/mixed coolant configs, and void blank cells with zero homogenization.
- M2-T03: Implemented the Core Archetype Registry (`physics/geometry/registry.py`) and `CoreArchetype` interface (`physics/geometry/archetypes/base.py`: parameter schema, geometric validation, OpenMC geometry builder, and viewport primitives), explicitly forbidding homogeneous cores and rejecting unregistered archetype IDs.
- M2-T02: Implemented bottom-up modular sub-part model (`physics/geometry/subparts.py`), Nuclear-SI unit helpers (`physics/geometry/units.py`), and shared modular shape interface (`physics/geometry/shapes.py`: circular, annular, square, hexagonal, plate, TRISO, and extensible user-defined/CAD hook) with zero starter templates and positive numeric parameter enforcement.
- M2-T01: Closed Nuclear engineer M1 watch items W1-W4: enforced numeric type on `nominal_density_g_cm3.value` and `nominal_temp_K.value` in `material.schema.json` and `data/schema_validator.py`; added calendar-aware date/timestamp validation and substring placeholder checks; added `build_job_folder_listing` unexpected-file reporting; documented deferred W4 depletion unit note in `docs/schemas/README.md`.
- M1-T14: Fast-forwarded main to 3d7f7ef after Nuclear engineer M1 physics and provenance schema sign-off and Nova checkpoint approval; ran the full Milestone 1 exit check (cargo test --locked 29/29, cargo clippy --locked and clippy --lib --bins -D warnings clean, frontend npm ci, build, and Vitest 7/7, ruff check clean, WSL pytest tests physics/tests 205/205, provenance scan passed, zero emojis across 101 tracked files, no v1 references); Milestone 1 exit checklist recorded for Nova review.
- M1-T08 schema fixes (Nuclear engineer re-verification): Removed the result_summary rule that required verified.value true whenever accuracy_tier is verification, in docs/schemas/result_summary.schema.json and data/schema_validator.py, so verification-tier runs that miss the six-sigma limit, end with unconverged Shannon entropy, or are paused can be saved as Unverified (verified.value false with a reason); added tests for completed and paused unverified verification-tier results.
- M1-T08 schema fixes: Added result_summary verification rules (verified results require completed status, keff.six_sigma <= 0.0005, keff.std_dev <= 0.0005 / 6, and converged Shannon entropy), cancelled-result keff rejection, Section 2.5 reactivity coefficient unit enums, and a six_sigma = 6 * std_dev consistency check plus job_folder_listing_errors helper in data/schema_validator.py.
- M1-T08 schema fixes: Added page-or-table reference requirements for cited provenance records, placeholder-string rejection in schemas and the provenance scan, physical lower bounds, and RFC 3339 / YYYY-MM-DD date patterns.
- M1-T13: Added src-tauri/src/solver_adapter/mod.rs defining the reserved SolverAdapter trait, SolverAdapterSlotConfig (with per-run ignore_for_run toggle), and empty SolverAdapterRegistry (zero fake future solver stubs).
- M1-T13: Added physics/models/depletion_ready.py (optional BurnupStep, DepletionConfig, and SolverAdapterSlot dataclasses and validators) and extended docs/schemas/design.schema.json depletion slot with optional burnup_steps and track_nuclide_inventory; added solver_adapter Rust test and tests/test_depletion_ready.py.
- M1-T12: Added src-tauri/src/worker_supervisor/mod.rs (WorkerSupervisor) enforcing an exact 2-restart automatic recovery cap, logging every crash/restart to worker.log and events.jsonl (warning on restarts 1/2 and 2/2, terminal error + Interrupted/failed result_summary.json on 3rd crash).
- M1-T12: Added frontend/src/components/CrashNotice.tsx surfacing the primary failure reason concisely with full diagnostic logs behind an expandable details toggle; added worker_restart Rust tests (2 tests) and CrashNotice Vitest test.
- M1-T11: Added src-tauri/src/shutdown.rs (ShutdownCoordinator) and wired Tauri WindowEvent::CloseRequested (prompting via confirm_close_active_run when runs are active) and RunEvent::Exit to terminate every worker/WSL process tree and release wake-lock.
- M1-T11: Added frontend/src/components/CloseConfirmModal.tsx and refined StartupOverlay.tsx with explicit startup stages, accessible progressbar, and slow-launch notice; added shutdown_terminates_workers Rust test and frontend Vitest tests.
- M1-T10: Implemented three-state run lifecycle state machine (Paused, Interrupted, Cancelled) in src-tauri/src/lifecycle/ (mod.rs, state_machine.rs) and checkpoint write/restore/discard helpers in src-tauri/src/jobs/checkpoint.rs and physics/worker/checkpoint.py.
- M1-T10: Exposed Pause/Resume/Cancel over Tauri IPC (pause_run, resume_run, cancel_run) and localhost REST API (POST /api/v1/runs/{run_id}/pause, /resume, /cancel); added lifecycle, pause_resume, and test_checkpoint.py tests.
- M1-T09: Implemented resource rules in src-tauri/src/resources/ (memory.rs with detected-RAM minus 6 GiB configurable cap, cpu.rs with full-thread default and 50% low-priority mode, wakelock.rs with Windows SetThreadExecutionState RAII guard) and src-tauri/src/watchdog/ (memory watchdog that warns, pauses+checkpoints without cancelling healthy runs, and prompts user if RAM stays above cap while paused).
- M1-T09: Wired CPU thread policy (OMP_NUM_THREADS, OPENMC_THREADS, --threads, --low-priority) into SolverRunner (including WSL2 launcher env exports), AppState, and physics/worker/main.py; added resources, watchdog, and wakelock Rust test suites.
- M1-T08: Added docs/schemas/provenance.schema.json (run-archive provenance.json plus property-level provenance records) and docs/schemas/material.schema.json (all Section 0.2 and Section 2.4 material catalog fields, provenance on every property).
- M1-T08: Added data/schema_validator.py and data/README.md with the automated provenance scan (fails on missing source/computed_by metadata, missing Section 2.4 fields, null placeholders, composition sums other than 100%, and inverted validity ranges), plus data/__init__.py. No material values are shipped in M1.
- M1-T08: Updated physics/worker/job_folder.py and src-tauri/src/jobs/folder.rs so provenance.json written at job creation carries schema_version, execution_state, created_utc, hardware, and toolchain_versions and validates against provenance.schema.json; added tests/test_provenance.py and a Rust provenance export test.
- M1-T08: Changed .gitignore rule jobs/ to /jobs/ and committed src-tauri/src/jobs/ (events.rs, folder.rs, mod.rs), which the rule had excluded from version control since M1-T06.
- M1-T07: Added formal JSON Schema Draft 2020-12 files docs/schemas/design.schema.json, job_folder.schema.json, events.schema.json, and result_summary.schema.json matching the Section 1.4 field lists, with recursive rejection of null placeholder values, and removed the docs/schemas/.gitkeep placeholder.
- M1-T07: Added docs/schemas/README.md (schema index and review notes) and tests/test_schemas.py (64 tests: meta-schema validation, Section 1.4 field and enum checks, valid schema-test structural fixtures, and negative cases for missing or null required fields, wrong units, invalid enums, bad hashes, and missing material provenance).
- M1-T06: Implemented Playbook P.7 immutable per-run job folders in src-tauri/src/jobs/ (folder.rs, events.rs, mod.rs) and physics/worker/ (job_folder.py, events.py), enforcing read-only input_design.json with SHA-256 provenance verification, openmc_xml/, lazy checkpoints/, and strict JSON-lines events.jsonl parsing/streaming.
- M1-T06: Added docs/JOB_LAYOUT.md, Rust job_folder tests (2 tests), and Python physics/tests/test_events_jsonl.py (3 tests).
- M1-T05: Implemented cross-platform SolverRunner trait in src-tauri/src/solver_runner/ (mod.rs, path_translation.rs, wsl2.rs, native.rs, supervisor.rs) with Windows-to-WSL path translation, headless CREATE_NO_WINDOW execution, and full Windows + WSL2 Linux process-tree termination.
- M1-T05: Wired AppState worker execution through SolverRunner and added path_translation (5 tests) and solver_runner (3 tests) suites, all passing under cargo test --locked.
- M1-T04: Split src-tauri into library (lib.rs) and binary (main.rs), implemented Tauri IPC commands (health_check, backend_info, start_worker_probe, get_run_status) and mirror localhost-only Axum REST + WebSocket API bound strictly to 127.0.0.1:18420 (/api/v1/health, /api/v1/info, /api/v1/runs, /api/v1/runs/{run_id}, WS /api/v1/runs/{run_id}/events).
- M1-T04: Added Python physics worker entrypoint (physics/worker/main.py) with verified environment probe mode, docs/API.md, Rust ipc_roundtrip and localhost_api tests, and pytest integration test tests/integration/test_worker_launch.py.
- M1-T03: Built React + TypeScript + Vite + Tailwind CSS + Three.js desktop frontend shell in frontend/ with real startup health-probe overlay (Tauri IPC with localhost API fallback), neutral Three.js WebGL viewport host (zero placeholder designs), and 4 Vitest unit tests.
- M1-T03: Generated programmatic application icons in src-tauri/icons/, approved esbuild install script via npm install-scripts approve esbuild, and verified frontend (npm ci, npm run build, npm test) and Tauri Rust shell (cargo build --locked).
- M1-T02: Created isolated WSL `reactor_sim_v2` environment (OpenMC 0.16.0, Python 3.13.18, CoolProp 8.1.0, pytest 9.2.0, jsonschema 4.26.0, ruff 0.17.7) and exported `physics/conda-lock-linux-64.txt`, `physics/requirements.lock`, and `physics/pyproject.toml`.
- M1-T02: Installed Windows MSVC C++ Build Tools 17.14.47 (cl.exe 14.44.35207, Windows SDK 10.0.26100.0) and Rust 1.100.1 (stable-x86_64-pc-windows-msvc).
- M1-T02: Authored minimal `frontend/package.json` and `src-tauri/Cargo.toml` (zero starter templates), generated and locked `frontend/package-lock.json` and `src-tauri/Cargo.lock`.
- M1-T02: Documented all verified toolchain versions in `docs/ENVIRONMENT_LOCK.md` and updated `SOURCES.md` and `LICENSES.md`.
- M1-T01: Initialized isolated Reactor Sim v2 monorepo directory layout (`frontend/`, `src-tauri/`, `physics/`, `data/`, `tests/`, `installer/`, `docs/`, `docs/schemas/`).
- M1-T01: Added MIT `LICENSE`, `.gitignore`, `README.md`, `CHANGELOG.md`, `SOURCES.md`, and `LICENSES.md`.

### Fixed
- M1-T08 schema fixes: Removed pending_review from shipped verification_status enums and made the provenance scan hard-fail on pending_review and verified_by pending_nuclear_engineer_review; removed constant from material.schema.json categories so constants validate as property-level provenance records; forbade solver, version, library, seed, batches, and particles in initialized provenance.json; relaxed events.schema.json ts_utc from Z-only to RFC 3339 so Rust backend events with a +00:00 offset validate; updated schema-test fixtures, docs/schemas/README.md, and tests.

## [M2-T11] - 2026-12-18
- Added 12 provenance-verified baseline fuel catalog records under data/materials/fuels/.
- Added tests/test_materials_fuels.py and updated SOURCES.md.

## [M2-T12] - 2026-12-18
- Added 15 provenance-verified clad and structure catalog records under data/materials/clad_structure/.
- Added tests/test_materials_clad_structure.py and updated SOURCES.md.

## [M2-T13] - 2026-12-18
- Added 40 provenance-verified catalog records across data/materials/moderators/ (9), coolants/ (10), absorbers/ (9), and reflectors/ (12).
- Added tests/test_materials_m2_t13.py and updated SOURCES.md.

## [M2-T14] - 2026-12-18
- Implemented physics/materials/catalog.py, density.py (CoolProp 8.1.0 + ANL-RE-95/2 + OECD-NEA 2015 + ORNL/TM-2006/12 + IAEA-TECDOC-1496 correlations with 0-5000 K / 0-50 MPa UI bounds and clamp/manual_override/cancel policy), and thermophysical.py (non-constant k(T, Bu, p), cp, viscosity, saturation).
- Added physics/tests/test_density_correlations.py.

## [M2-T15] - 2026-12-18
- Implemented physics/materials/isotopics.py (sum-to-100% validation, wt%/at% conversion, wt% enrichment up to 99 wt% with ASTM C996 / ORNL U-234 correlation, burned-fuel CSV/JSON import).
- Added cited MOX Pu and fresh enriched U presets under data/materials/isotopics_presets/ and routed them through property_provenance validation in data/schema_validator.py.
- Added physics/tests/test_isotopics.py.

## [M2-T16] - 2026-12-18
- Implemented physics/materials/sab.py (automatic S(alpha,beta) attachment with hard MissingThermalScatteringError block, zero free-gas fallback) and physics/materials/importer.py (official-library material import, blocks hand-defined materials).
- Added data/nuclear_data/verify_manifest.py scaffold (ready for M2-T17 post-Gate 3) and physics/tests/test_sab_and_import.py.

## [M2-T18] - 2026-12-18
- Added tests/test_no_templates.py covering full shipped data/ provenance scan (70 files) and Section 0.9/2.4 no-template and no-hand-defined-material UI checks.
- M3-T11: Added neutronics tallies (pin/cell/assembly fission power, 3D regular mesh flux & heating, radial & axial 10-20 zone profiles), thermal-power normalization, tally_summary.schema.json, and proposed tally uncertainty thresholds doc for Nuclear engineer M3-T22 review.
- M3-T12: Added core flux energy spectrum tallies using OpenMC 0.16.0 built-in GROUP_STRUCTURES (SHEM-361 default for Standard/High, CASMO-70 for Quick, plus CASMO-2, ECCO-33, VITAMIN-J-175, CCFE-709), validated custom eV edges, provenance, and lethargy flux E*phi(E) with 1-sigma uncertainties.
- M3-T13: Added peaking factors F_xy, F_dH, F_z, and true 3D F_Q with first-order correlated 1-sigma uncertainty propagation, hot-pin/hot-channel coordinates, hot-pin axial LHGR profile q'(z) in kW/m for M4 T-H handoff, and unconverged/unverified final-margin usability blocking.
- M3-T14: Added explicit accuracy_tier enforcement (physics/neutronics/accuracy_tier.py), strict result_summary.schema.json invariant forbidding verification tier on unverified runs, multi-run child_accuracy_tiers rollup, and runtime guards across result_summary.json, tally_summary.json, and events.
