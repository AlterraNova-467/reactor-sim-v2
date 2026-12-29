# M4-T20 Physics Audit Report

Auditor: Nuclear engineer
Date: December 29, 2026 (ET)
Repository: AlterraNova-467/reactor-sim-v2, main at 37ef8732d5351b679b5b558a5e6428cf659eb3ce (PRs #1 through #15 merged)
Baseline: Reactor Sim v2 Rev 5 builder spec, and docs/M4_Correlation_Approval_Record.md at 37ef873
Scope: M4-T04a, T05, T06, T07, T08, T09, T10, T11, T12, T13, T14, T15, T16, T18. M4-T17 and M4-T19 are not merged and are out of scope.
Also addressed: V2 Build Foreman kickoff ask-dzrrz2 logged items.

## 0. Method and constraints

- Read-only. Repo files were read through the GitHub connector at commit 37ef873. Nothing was cloned, checked out, commented on, or changed on GitHub.
- BiggestBlackbox was not used. All file work and calculations ran on the shared Linux box.
- Local snapshot of the audited files: /workspace/m4-t20-audit/repo/.
- Calculation environment on the Linux box: Python 3.13.5, CoolProp 8.1.0, numpy 2.6.0, scipy 1.18.1, in /workspace/m4-t20-audit/venv. OpenMC is not installed on the box, so T14 was audited by code and documentation review only; no OpenMC run was made.
- Public sources retrieved for this audit and stored under /workspace/m4-t20-audit/sources/:
  - BARC/2001/E/034 (Vijayan et al.), Wayback copy of the INIS PDF (the direct INIS URL returned 404).
  - IAEA-TECDOC-1474, https://www-pub.iaea.org/MTCD/Publications/PDF/TE_1474_web.pdf
  - CTF Theory Manual Version 4.4, ORNL/SPR-2023/3125, OSTI purl/2369220
  - NUREG/KM-0011, Wayback snapshot (NRC direct download returned 403)
  - CENPD-387-NP-A, ML003721597, Wayback
  - RELAP-7 Theory Manual, INL/EXT-14-31366 Rev 3, OSTI purl/1498781
  - SCDAP/RELAP5/MOD3.3 Code Manual Vol. 1 Rev 2, NUREG/CR-6150, ML010310283, Wayback
- Not retrieved: Tong (1967) original; Tong (1972) TID-25887 was retrieved but its text layer is OCR; Yang (2014) STNI 462460 (publisher returned 403); Churchill and Chu (1975) original; Churchill (1977) original; Chexal and Lellouche (1992) original; Saha and Zuber (1974) original; Groeneveld et al. (2007) PDF (the staged LUT numeric file and NUREG/KM-0011 were available); Jackson (2002); ASME BPVC Section III Division 5.

Computed numbers in this report come from these scripts, run on the Linux box:

- /workspace/m4-t20-audit/scripts/m4_t20_natcirc_diag.py (copy at /tmp/m4_t20_natcirc_diag.py), output /workspace/m4-t20-audit/scripts/m4_t20_natcirc_diag.out. Inputs: BARC/2001/E/034 Table A-3.4 VHVC rows, Table 12 VHVC lengths, Section 3 geometry and K values, repo M4-T09 solver and M4-T04 water properties. CoolProp 8.1.0.
- /workspace/m4-t20-audit/scripts/m4_t20_poppendiek.py. Analytic laminar circular-tube solutions by quadrature. numpy 2.6.0, scipy 1.18.1.

## 1. Overall verdict

The merged M4 physics is mostly honest: missing sources are refused or flagged, and no placeholder physics values were found being presented as final margins. The main defects are:

1. M4-T09 natural-circulation validation is correctly fenced, but the benchmark formulation is not the physical steady state, and the BARC VHVC data scatter more than any single geometry or loss change can fix. Keep it unvalidated.
2. M4-T13 assembles boiling-channel pressure drop without the two-phase acceleration term and without declared form losses.
3. Several citation and page-reference defects (TRISO melting page refs, NaK boiling estimate, MCPR citation label, SOURCES.md) need a documentation pass.
4. Several physics gaps are real but honestly fenced (D2O CHF, Jackson 2002, FLiBe-UF4, ANS-5.1 U-239/Np-239 and Gmax, ASME Div. 5, control-element search for max safe MWt).

No P0 item blocks the code from staying merged, because every affected result is already marked not usable for final margins or fenced. The P0 items below are the ones M4-T21 must fix or explicitly re-fence before any of those results can be called validated.

## 2. M4-T09 natural and mixed circulation (PR #8, eaab1d6) - top priority

### 2.1 What the ticket reports

docs/M4_T09_Natural_and_Mixed_Circulation.md compares the closed-loop solver with BARC/2001/E/034 Table A-3.4, VHVC orientation, at 105, 150 and 305 W, and reports misses of about -21%, -37% and +30%. The result is fenced as unvalidated.

### 2.2 Reproduction

The diagnostic reproduced the documented comparison exactly (script m4_t20_natcirc_diag.py, section A):

| Q (W) | W measured (kg/s) | W M4-T09 (kg/s) | error |
| --- | --- | --- | --- |
| 105 | 0.012561 | 0.009892 | -21.2% |
| 150 | 0.020527 | 0.012866 | -37.3% |
| 305 | 0.01826 | 0.023733 | +30.0% |

Momentum residuals evaluated at the measured flow: 105 W -1.665 Pa, 150 W -4.730 Pa, 305 W +3.793 Pa. The sign reversal is already visible in the residual.

### 2.3 Causes ruled out

- Friction correlation. At the tabulated Reynolds numbers 736, 1501 and 1295, Churchill (1977) with eps/D = 0 equals 64/Re to five decimals (diagnostic section B). The laminar friction model is not the cause.
- Boussinesq approximation. The ratio of the Boussinesq buoyancy term to the density-difference term is about 0.998 to 1.000 at these points. Not the cause.
- Smooth-wall assumption. Because the flow is laminar, eps/D does not enter Churchill's laminar branch here. Roughness is not the cause of these three misses. It remains an undocumented BARC input, and it is recorded as an assumption in the ticket doc (line 104).
- Pressure assumption. BARC says the loop is open to atmosphere, near atmospheric. Using 101325 Pa is a documented assumption (doc line 103). It changes water properties only slightly over the tabulated temperatures and cannot produce errors of 20 to 40 percent with sign reversal. Not the dominant cause.
- Driving height. A multi-segment VHVC model built from Fig. 1a and Table 12 with linear heater and cooler profiles gives an effective height of 0.5*Lh + L1 - L2 - 0.5*Lc = 0.865 m, against the published delta-zc of 0.9025 m. Solved with the M4-T09 solver and explicit segments, the fixed-delta-T errors are -24.1%, -39.5% and +25.9% (section D). Geometry height changes the numbers but does not remove the misses.

### 2.4 Root cause

Two things combine.

First, the benchmark holds the leg temperatures fixed at the measured heater temperature rise. In a real steady state the temperature rise is not an independent input: delta-Th = Q / (W cp). The tabulated W is itself derived from Q and delta-Th; the diagnostic checked W cp delta-Th / Q and found about 1.000 for all 18 VHVC rows. So a validation should impose heater power and solve flow and temperature rise together. Doing that, with the two-leg model, delta-zc 0.9025 m and K = 4.8, gives -11.9%, -22.7% and +16.1% (section F). The coupled multi-segment model gives -13.6%, -24.1% and +14.0%. Coupling roughly halves the errors but does not remove them.

Second, the BARC VHVC rows are not mutually consistent with one constant loop model. Across all 18 VHVC rows (section E and G):

| Formulation | mean error | mean absolute error | range |
| --- | --- | --- | --- |
| M4-T09 fixed delta-T | +2.7% | 18.6% | -37.3% to +49.8% |
| coupled, delta-zc 0.9025 m, K = 4.8 | +1.6% | 11.9% | -22.7% to +33.7% |
| coupled, multi-segment 0.865 m, K = 4.8 | +0.1% | 12.1% | -24.1% to +31.6% |
| coupled, multi-segment 0.865 m, K = 0 | +13.8% | 16.7% | -12.9% to +49.4% |

The driving height implied by the measured losses divided by rho beta g delta-Th ranges from about 0.45 m to about 1.62 m across the 18 rows (section B and E), against a geometric height near 0.87 to 0.90 m. No single height and K fits all rows, and the error sign changes from row to row. That is data scatter, not one systematic model bias. Dropping K = 4.8 makes the high-power rows worse (+35% to +38% at 305 W), so the form losses should stay.

A plausible contributor is temperature measurement. BARC Section 3.2 states thermocouple accuracy of 0.4%, plus or minus 1.1 C. The tabulated heater rises are 1.75 to 4 C at the low-power rows. If the two readings are independent, a derived combined uncertainty is sqrt(2) * 1.1 = 1.56 C, which is 78% of delta-Th at 105 W and 89% at 150 W (section H). That combined figure is my derivation, not a BARC statement, and it should be labeled that way. BARC Section 3.3.1 says power was raised in steps of about 100 W to 1000 W and then lowered from 950 W, and the rows interleave two temperature families, which is consistent with hysteresis between the raising and lowering paths. The table does not tag which path each row belongs to, so this is a consistency observation, not a proven assignment.

### 2.5 Logged source gaps

- Churchill and Chu (1975) original not retrieved. Nu_N uses the retrieved Chapter 9 transcription, Eq. (9.6). Acceptable if the transcription is kept cited as a transcription, not as the original.
- Churchill (1977) original not retrieved. The n = 3 combination and Ri boundaries come from approval record item 8, which states them explicitly. Acceptable as an approved transcription.
- BARC pressure and roughness assumed, as above. Both are logged. Neither explains the misses.

### 2.6 Advice for M4-T21: benchmark resolution

- Do not unfence M4-T09 on the three BARC rows.
- Reformulate the BARC comparison as a coupled, power-imposed steady state: impose Q, solve W and delta-Th together, and report both the coupled and the fixed-delta-T comparison so the formulation change is visible.
- Build the VHVC loop from Fig. 1a and Table 12 segment lengths, keep K = 4.8, and keep eps/D = 0 and 101325 Pa as logged assumptions.
- Compare all 18 VHVC rows, not three, and report mean, mean absolute and range, plus the implied driving height per row.
- Add an independent check against the generalized steady-state correlations in IAEA-TECDOC-1474 Annex 13 (Vijayan and Nayak), Eqs. (20) and (21): laminar Re = 0.1768 [(Grm) delta-zc / N_G]^(1/2) and turbulent Re = 1.96 [(Grm) delta-zc / N_G]^(1/2.75). These are open, retrievable, and summarize uniform-diameter loop data for all four heater/cooler orientations, so they test the solver without depending on the scatter of individual BARC rows. Annex 13 states the uniform-diameter database covers loop diameters 6 to 40 mm and heights 0.38 to 2.3 m. The BARC loop diameter is 26.9 mm, inside that range, but the correlations are for uniform-diameter loops and the comparison must say so.
- Acceptance criterion: BARC states its data are very close to the correlation but gives no numeric tolerance. M4-T21 should not invent one and present it as BARC's. Propose a criterion for Nuclear engineer approval, for example agreement with the Annex 13 correlation within the spread that Annex 13 itself shows for its database, and report the BARC row-by-row scatter separately. I do not know a published numeric tolerance for the BARC table.
- Keep natural_circulation unvalidated until that approved criterion is met.

## 3. M4-T07 gas and molten salt, Poppendiek

Approval record item 7 gives the example "laminar circular channel with adiabatic wall T_w - T_b = 11 q''' R^2 / (48 k)".

Numeric check (m4_t20_poppendiek.py):

- No generation, uniform wall heat flux: (Tw - Tb) k / (q'' R) = 0.458333 = 11/24, so Nu = 4.36364 = 48/11.
- Uniform generation, adiabatic wall: (Tw - Tb) k / (q''' R^2) = 0.062500 = 1/16. The value 11/48 = 0.229167 does not match.
- Poppendiek Eq. (15), (11F - 8)/48, matches the numeric solution for F = 1, 1.5 and 0.5.

physics/thermal_hydraulics/molten_salt.py line 62 uses 1.0/16.0 and records the approval example 11/48 separately. The code is physically correct. The approval-record example wording is wrong. Do not change the code to 11/48. Correct the record wording in M4-T21, with a note that the correction is a documentation fix.

Refusals:

- Jackson (2002) is required by approval item 6 inside the near-critical CO2 band, but the formula was not staged. Evaluation is refused and near-critical CO2 is not usable for final margins. This is the correct honest behavior. It stays a gap until a verified Jackson formula is staged and approved.
- FLiBe-UF4 properties flibe_uf4_ornl_cp/k/mu are source_coefficients_unavailable, and pure FLiBe is not substituted. Correct refusal.
- Turbulent and annular fuel-salt generation differences are refused. Correct, because no closed cited formula is staged.

Local test note: in the box snapshot, pytest for M4-T09 gave 13 passed and 1 failed, test_mixed_convection_flibe_uf4_keeps_t07_refusal, with KeyError flibe_uf4_ornl_cp. The snapshot did not include every material file, so this failure is not established as a repo defect. It should be re-run in a complete checkout during M4-T21. The BARC benchmark test itself passed and reproduced the documented residuals.

## 4. M4-T11 CHF, DNBR and MCPR

- W-3 coefficient. chf.py line 687 uses 2.022. CTF 4.4 Eq. (544) prints 2.022. The TID-25887 OCR prints 2.002. The implemented value matches the retrieved CTF manual, which is the better text. Keep 2.022 and record the OCR discrepancy as resolved in favor of CTF.
- LUT quality limit. The staged 2006 table has quality nodes through 1.0. CTF prints a quality upper limit of 0.9. The ticket applies the approved table range to 1.0 and documents the difference. Acceptable, but results with quality between 0.9 and 1.0 should carry a note that CTF limits the table at 0.9.
- MCPR 1.20 and warning 1.30. LIMIT-MCPR-DEFAULT is labeled default_numeric_citation_incomplete. Rev 5 Section 2.6 states MCPR >= 1.20 with warning below 1.30, and approval item 11 approves those Rev 5 defaults while asking for NUREG-0800 SRP 4.4 / GE OLMCPR citations. Retrieved NUREG-0800 Rev. 2 does not print 1.20. NUREG-1433 Rev. 4 SL 2.1.1.2 prints a 1.07 two-loop safety limit and puts the operating limit in the COLR. So 1.20 is a Rev 5 default, not a universal cited operating limit. Fix the label to say that, and keep the cited 1.07 option separate. Do not present 1.20 as an NRC limit.
- Groeneveld 2007 PDF not retrieved. The numeric LUT was cross-verified in M4-T01 against NUREG/KM-0011 Appendix C (11592 of 11592 cells) and the 2007 Appendix B cells recorded there. The missing PDF is a citation-retrieval gap, not a numeric gap, as long as that cross-verification stands.
- D2O CHF. The approved matching groups P/Pc, Xe and G (D/(rho_l sigma))^0.5 are implemented with CoolProp HeavyWater. The CHF conversion after matching uses a KIT boiling-number match that the approved record does not print, so D2O CHF sets usable_for_final_margins False. Keep that fence until the conversion is sourced from a retrieved reference and approved.
- Tong F-factor. Implemented from CTF Eqs. (548)-(549), C = 0.15 (1 - x)^4.31 / (G/1e6)^0.478 per inch. The approval record names the CTF form. Tong (1967) was not retrieved. CENPD-387-NP-A prints a Tong C with coefficient 1.8 per foot; 0.15 per inch times 12 = 1.8 per foot, so the units are consistent. A search snippet of Yang (2014) suggests different constants for W-3 and BW-2, but that paper was not retrieved, so I do not treat the snippet as evidence against CTF. ONB in the F-factor path is approximated by the first zone with equilibrium quality >= 0; that approximation should be stated on the result.
- Low-flow correction. The doc says a Groeneveld low-flow correction for 0 < G < 100 kg/(m^2 s) is not in the approved CTF K1-K8 set and is not applied. The staged table includes mass-flux nodes 0, 50 and 100 kg/(m^2 s), so interpolation does use tabulated low-flow columns. CTF K8 is the downward-flow replacement. I did not retrieve a Groeneveld statement requiring a separate upward low-flow correction, so I cannot confirm that one is missing. Leave the note, and do not add an uncited correction.

## 5. M4-T08 two-phase boiling

- Chexal-Lellouche. Approval item 13 selects Chexal-Lellouche (1992), Nucl. Technol. 98:116-130, or Dix (1971). The implementation uses the 1986 EPRI NP-3989-SR Rev. 1 form because the 1992 paper was not retrieved. The correlation ID still says 1992. M4-T21 should either retrieve the 1992 paper and confirm the implemented equations match it, or relabel the record as the 1986 EPRI form and get approval for that substitution. Until then, keep void results that depend on it flagged as using a source different from the approved citation.
- Saha-Zuber. The original 1974 paper was not retrieved, so numeric validity ranges were not transcribed, and OSV results are not usable for final margins. Approval record line 114 says those ranges are transcribed at implementation. That requirement is not met. Retrieve the ranges or keep the flag.
- D2O boiling, void and two-phase pressure drop are refused. The retrieved Chexal-Lellouche form is steam-water. Honest refusal. D2O boiling channels therefore cannot produce final margins.
- Chen. Original range 0.055 to 3.48 MPa. The code treats 7 to 15.5 MPa as a documented extension citing CTF 4.4 Sections 12.7.3 and 12.8.1, and flags pressures between 3.48 and 7 MPa and above 15.5 MPa. Approval item 9 allows the extension when CTF/RELAP5 Section 12.7.3 is cited. In the retrieved CTF 4.4 text I did not find a printed 7 to 15.5 MPa range. So the extension is approved in principle, but the cited range itself is not confirmed from the retrieved manual. M4-T21 should locate the page that states 7 to 15.5 MPa or relabel the extension as unverified. Chen nucleate coefficient in CTF is 2.34, which the code uses.
- Subcooled post-OSV flow quality is refused. Honest.

## 6. M4-T10 radial conduction and gap

Checked against CTF 4.4 text:

- Eq. (448) mixture factor Psi_ij = phi_ij [1 + 2.41 (Mi - Mj)(Mi - 0.142 Mj)/(Mi + Mj)^2], with phi_ij using the 2^(3/2) denominator. gap.py implements this as printed. The psi here is the mixture factor, not a pressure unit. No assumption found.
- Eq. (447) contact factor C = 1.98 exp(-8.8e-5 Pint). CTF does not print the Pint unit. The code uses psi, citing GAPCON-THERMAL-2. That is a logged unit assumption. It is reasonable because CTF attributes the model to the GAPCON lineage, but it should stay labeled as taken from GAPCON, not from CTF.
- Eq. (455) Rf/lambda_f = exp[0.5285 ln(Rf - 5.738)], Rf in microinches. The code refuses Rf <= 5.738 microinches, where the logarithm is undefined. Correct.
- Eqs. (456)-(457) radiation. Documented with sigma = 1.714e-9 BTU/(hr ft^2 R^4) as printed. No defect found in the documentation review.
- Eq. (700) Meyer hardness, Zircaloy, from MATPRO-11. Contact conductance for non-zirconium clad is refused. Correct.
- Eq. (454) undefined band 0.0001 <= Pint/HZ <= 0.001 is refused. Correct.

## 7. M4-T12 thermal limits

- ASME BPVC Section III Division 5 was not retrieved, so Normal Operating limits for SS316H, Alloy 800H, HT-9 and Hastelloy-N that approval item 17 names are gaps. Honest gaps, but they limit final margins.
- DBA clad PCT 1477.594 K and 0.17 oxidation are present for Zircaloy-2/4 and ZIRLO. M5 DBA is a gap.
- NaK-78 boiling 1058.15 K is marked estimate: true in the limits record, source note "785 degC (estimate)". It must not govern a final margin while marked estimate.
- TRISO PyC and SiC melting page references point to density tables. Confirmed in data/materials/fuels/triso_sic.json, triso_ipyc.json, and the limits record: melting_point_K cites "IAEA-TECDOC-1674 Table 2-1" density entries (SiC 3003 K, PyC 3800 K). The values may be right, but the cited location does not support a melting point. Replace with a retrieved melting, sublimation or decomposition citation, or mark the values unverified.
- UO2 melting 3120 K is the fresh-fuel value from IAEA-TECDOC-1496 Section 6.1.1.12 (3120 +/- 30 K). The record notes that the TECDOC does not recommend a burnup-adjusted Normal Operating melting temperature. Approval item 17 asks for a burnup-adjusted UO2 melt. So the fresh-fuel value is cited, but the burnup adjustment is missing. Label it fresh fuel on the margin output.

## 8. M4-T13 full-core 3D TH, gravity and two-phase pressure drop

- Gravity. hydrostatic scale = -g_hat dot channel_axis. Default gravity (0, 0, -1), inclination 0 is vertical upward, scale 1. Horizontal gives 0. The scale is passed to the single-phase, liquid-metal, boiling and loop solvers. This matches the documented definition.
- Non-vertical channels flag correlations that are vertical-only (Chexal-Lellouche, Churchill-Chu, Groeneveld K7). Correct direction.
- Defect: solver.py _boiling_pressure_drop assembles dP_total = friction + elevation only. It sets dP_acc_Pa = 0.0 and dP_form_Pa = 0.0, and the call at line 713 does not pass inputs.form_losses. Single-phase friction.py and liquid_metal.py do include acceleration and form losses. So a boiling channel drops the two-phase acceleration pressure change and any declared form losses. For parallel-channel equal-pressure-drop distribution this can bias the flow split. The two-phase elevation term is void-weighted, which is consistent with approval item 13 (do not use HEM for buoyancy).
- Fix: add the two-phase acceleration term using the momentum density at inlet and outlet of the boiling channel, add declared form losses with a cited two-phase multiplier or flag them if no approved two-phase form-loss treatment exists, and set usable_for_final_margins False if either term cannot be evaluated.

## 9. M4-T14 OpenMC coupling

- Radial per-instance feedback uses OpenMC 0.16 distributed cell temperatures. Axial TH zones are not separate OpenMC cells, so each full-height instance gets the overlap-weighted axial temperature, and provenance records feedback_spatial_resolution = "per_instance_radial; axial_limited_to_existing_cell_discretization". distributed.py _overlap_weighted_temperature weights by overlap length, not by power. That is acceptable as a documented axial limitation, but a length-weighted average is not a power-weighted average, and the doc should say which one it is. It already says overlap-weighted.
- Picard criteria in the T14 doc match approval item 16: epsilon_P, 5.0 K fuel, 1.0 K coolant/clad, k-eff guard, 2 consecutive iterations, cap 15, omega 0.5 for boiling/high-void or sign-flip, omega 1.0 for single phase. The approved text allows omega 1.0 or 0.7 for single phase; using 1.0 is within that.
- WMP. ENDF/B-VIII.0 has no WMP files in this setup, so wmp_active is false and continuous interpolation is used. That matches approval item 19 as recorded in the T14 doc. ENDF/B-VII.1 without WMP raises instead of using nearest-temperature lookup. Acceptable, provided provenance keeps wmp_active false visible.

## 10. M4-T15 decay heat

- 2005 fission-product tables come from DG-3050, which states the tabulated values are from ANSI/ANS-5.1-2005.
- U-239/Np-239 constants are refused. RELAP-7 prints the equations but not the constants. SCDAP/RELAP5 prints U-239 0.474 MeV, Np-239 0.419 MeV, lambda_U 4.91e-4 1/s, lambda_Np 3.42e-6 1/s, tied to the ANSI/ANS-5.1-1979 model. Those public constants are not verified as the 2005 values, so refusing them is correct until a 2005 source is retrieved.
- Gmax for t >= 1e4 s is refused. SCDAP Table 4-3 gives G factors for t > 10000 s, but I did not verify that this is ANS-5.1-2005 Table 13 Gmax. Keep refused.
- 2005 uncertainty tables are not implemented. Every result is usable_for_final_margins False. Correct.
- Non-LWR results are flagged lwr_only_applicability. Correct.
- Minor: decay_heat.py flags explicit Cs-134 for t > 1.0e4, while the Gmax refusal is stated for t at or above 1e4 s. At exactly 1e4 s the two cutoffs differ. Align the boundary.

## 11. M4-T16 MWt bounds

- Numeric MWt overrides are rejected. The user chooses max operating or max safe, and one-way is default. Matches Rev 5 Section 2.7.
- Max operating uses the warning thresholds DNBR 1.50 and MCPR 1.30; max safe uses 1.30 and 1.20. Documented.
- The bounds inherit M4-T12 gaps: limited_by_available_cited_limits is True and usable_for_final_margins is False when cited Normal Operating limits are missing. Honest.
- Rev 5 says max safe MWt is the highest achievable considering power, flow, and control elements. M4-T16 holds the declared control state fixed and does not search control-element positions. That is a Rev 5 gap. It is disclosed.

## 12. Remaining tickets

- M4-T04a. The lattice token regex is fixed: tallies.py line 50 and power_mapping.py line 50 both use ^l(\d+)\(([^)]+)\). Clean.
- M4-T05. Weisman square P/D upper bound 1.3 is enforced; wider square lattices such as about 1.326 are flagged out of range and not usable for final margins. Matches approval item 3. Clean, with the known range limitation.
- M4-T06. Mikityuk, Skupinski and Seban-Shimazaki ranges are documented, and Pe < 30 is flagged. NaK boiling is the estimate noted under T12. No other defect found in the documentation review.
- M4-T18. CFD ignore toggle defaults to True, provenance records the source, and the correlation solver is used for both toggle values. No CFD solver is registered. Matches the ticket intent. Clean on documentation and the solver wiring inspected.

## 13. SOURCES.md

At 37ef873, SOURCES.md has an M4-T01 section and no sections for M4-T04a through M4-T18. Line 34 still says M4 thermal-hydraulics sign-off is pending. A consolidated SOURCES.md pass is needed in M4-T21: add the sources actually used by each merged M4 ticket, record retrieval status (retrieved, transcription, not retrieved), and update the pending line only after sign-off.

## 14. Prioritized M4-T21 change list

### P0 - must fix or explicitly keep fenced before the affected result is called validated

1. M4-T09. physics/thermal_hydraulics/natural_circulation.py and docs/M4_T09_Natural_and_Mixed_Circulation.md. Root cause: benchmark holds measured delta-Th fixed instead of solving the coupled steady state, and BARC VHVC Table A-3.4 rows scatter (implied driving height about 0.45 to 1.62 m). Fix: coupled power-imposed comparison, full VHVC geometry from Fig. 1a and Table 12, all 18 rows, plus IAEA-TECDOC-1474 Annex 13 Eqs. (20)-(21) as an independent check. Keep unvalidated until an approved acceptance criterion is met. Citations: BARC/2001/E/034; IAEA-TECDOC-1474 Annex 13.
2. M4-T13. physics/thermal_hydraulics/solver.py _boiling_pressure_drop. Root cause: boiling-channel pressure drop omits acceleration (dP_acc_Pa = 0.0) and declared form losses (dP_form_Pa = 0.0; form_losses not passed). Fix: add two-phase acceleration from inlet and outlet momentum density, and add form losses or flag them if no approved two-phase form-loss treatment exists. Mark incomplete sums unusable for final margins.
3. M4-T08. physics/thermal_hydraulics/two_phase.py. Root cause: Chexal-Lellouche implemented from 1986 EPRI NP-3989-SR Rev. 1 while approval item 13 names the 1992 paper. Fix: retrieve 1992 and confirm equivalence, or relabel and obtain approval for the 1986 form.

### P1 - required for final margins or for Rev 5 completeness

4. M4-T08. Saha-Zuber validity ranges missing; OSV not usable for final margins. Retrieve Saha and Zuber (1974) ranges.
5. M4-T08. Chen 7 to 15.5 MPa extension not found in the retrieved CTF 4.4 text. Locate the stating page or relabel the extension unverified.
6. M4-T08. D2O boiling, void and two-phase pressure drop refused. Keep refused unless an approved D2O treatment is staged.
7. M4-T11. D2O CHF conversion uses a KIT boiling-number match not on the approved record. Keep unusable for final margins until sourced and approved. Approval item 10.
8. M4-T11. MCPR 1.20 / warning 1.30 citation incomplete. Relabel as Rev 5 Section 2.6 defaults; keep cited 1.07 two-loop safety limit separate.
9. M4-T07. Jackson (2002) formula not staged; near-critical CO2 refused. Stage a verified formula or keep refused. Approval item 6.
10. M4-T07. FLiBe-UF4 properties unavailable. Keep refused; do not substitute pure FLiBe.
11. M4-T12. ASME Div. 5 not retrieved; Normal Operating limits for high-temperature alloys are gaps. Retrieve or keep gaps.
12. M4-T12. TRISO PyC/SiC melting page refs point to IAEA-TECDOC-1674 Table 2-1 density entries. Replace citation or mark unverified.
13. M4-T12. NaK-78 boiling 1058.15 K marked estimate. Do not use for final margins until a non-estimate citation is retrieved.
14. M4-T12. UO2 melt 3120 K is fresh fuel only. Label it fresh fuel; burnup-adjusted value not available from the retrieved TECDOC.
15. M4-T15. U-239/Np-239 constants, Gmax for t >= 1e4 s, and 2005 uncertainties missing. Keep refused. Public SCDAP constants are tied to the 1979 model and are not verified as 2005 values.
16. M4-T16. Control-element search for max safe MWt not implemented, while Rev 5 Section 2.7 requires max safe to consider power, flow and control elements. Implement or keep disclosed as incomplete. Bounds remain not usable for final margins while T12 gaps remain.
17. Cross-cutting. SOURCES.md consolidated pass for M4-T04a through M4-T18, including retrieval status.

### P2 - documentation or minor consistency

18. M4-T07. Approval record item 7 example says 11/48 for adiabatic laminar generation. Correct value is 1/16. Fix the record wording only; code is correct.
19. M4-T09. Churchill and Chu (1975) and Churchill (1977) originals not retrieved. Keep transcription citations labeled as transcriptions.
20. M4-T09. BARC pressure 101325 Pa and eps/D = 0 are assumptions. Keep logged. They are not the cause of the VHVC misses.
21. M4-T10. Eq. (447) Pint unit psi is taken from GAPCON-THERMAL-2, not printed by CTF. Keep labeled. Psi in Eq. (448) matches CTF.
22. M4-T11. W-3 2.022 matches CTF Eq. (544); TID-25887 OCR 2.002 is the discrepant reading. Record as resolved.
23. M4-T11. LUT quality 0.9 (CTF) vs 1.0 (approved table). Keep 1.0 and note the CTF limit for quality above 0.9.
24. M4-T11. Groeneveld 2007 PDF not retrieved. Numeric table cross-verification from M4-T01 stands; record the PDF as not retrieved.
25. M4-T11. Tong (1967) not retrieved; F-factor follows CTF. State the ONB approximation on results.
26. M4-T11. Low-flow correction note. No separate correction added without a retrieved source. Table already has G = 0, 50, 100 nodes.
27. M4-T14. Axial feedback is overlap-length-weighted on full-height cells. Keep the axial limitation flag. WMP inactive for ENDF/B-VIII.0 is as approved.
28. M4-T15. Align the t > 1e4 s and t >= 1e4 s cutoffs.
29. M4-T09 local test. Re-run test_mixed_convection_flibe_uf4_keeps_t07_refusal in a complete checkout; the box snapshot was incomplete.

### Clean

- M4-T04a lattice token regex.
- M4-T05 Weisman range handling.
- M4-T06 liquid-metal correlation ranges, apart from the NaK boiling estimate carried into T12.
- M4-T10 gap equations checked against CTF, apart from the logged psi-unit assumption.
- M4-T14 Picard criteria against approval item 16.
- M4-T18 CFD ignore toggle.

Signed: Nuclear engineer


## M4-T17 Addendum (PR #16, 1a7c378)

Auditor: Nuclear engineer
Date: December 29, 2026 (ET)
Audited commit: 1a7c378d74cf0da22ca0d01cdea3fc77f7a60ce1, M4-T17 Power conversion (MWt to MWe), PR #16.
Note: main has since moved to 6a513e82381821d7911c35b1d1e9ee706335d2cc (M4-T19, PR #17). This addendum audits the tree at 1a7c378, as requested. M4-T19 was not audited.
Request: V2 Build Foreman ask-dxddtk.

### A. Method

- Read-only through the GitHub connector. No clone, checkout, comment or write on GitHub. BiggestBlackbox was not used.
- Files compared between 37ef873 and 1a7c378. Changed or added: CHANGELOG.md, data/power_conversion/cycle_fluid_compatibility.json, data/power_conversion/efficiency_sources.json, docs/M4_T17_Power_Conversion.md, docs/schemas/README.md, docs/schemas/design.schema.json, docs/schemas/power_conversion_result.schema.json, docs/schemas/result_summary.schema.json, physics/power_conversion/__init__.py, components.py, errors.py, inputs.py, properties.py, selection.py, solver.py, physics/tests/test_m4_t17_power_conversion.py, physics/tests/test_m4_t17_combined_indirect.py. mwt_bounds.py was not changed. SOURCES.md was not changed.
- Local run tree: /workspace/m4-t20-audit/repo_run, the 37ef873 snapshot overlaid with the 1a7c378 files. The snapshot is incomplete for unrelated tests, so only the two M4-T17 test files were run: 15 passed. This does not reproduce the reported full-suite count of 1038 passed, 1 skipped.
- Environment on the Linux box: Python 3.13.5, CoolProp 8.1.0, numpy 2.6.0, scipy 1.18.1, jsonschema installed into /workspace/m4-t20-audit/venv for the schema test.
- Scripts, both on the Linux box:
  - /tmp/m4_t20_t17_check.py (copy /workspace/m4-t20-audit/scripts/m4_t20_t17_check.py, output m4_t20_t17_check.out). Independent CoolProp 8.1.0 calculation of the PR fixtures, compared with solve_power_conversion.
  - /workspace/m4-t20-audit/scripts/m4_t20_t17_probes.py (output m4_t20_t17_probes.out). Closure, sink, moisture, combined-indirect, citation and reheat probes.
- The fixture efficiencies, pinch values and pressure drops are the PR test inputs, labeled in the tests as explicit fixture inputs. They are not treated as cited design data, and the fixture is not an AP1000 design. It is the PR Rankine steam fixture: 50 kg/s, condenser 10 kPa, pump outlet 6.0 MPa, 150 MWt.

### B. Independent spot-checks

Rankine steam fixture, 150 MWt. Independent IF97 calculation:

| Quantity | Independent | Repo |
| --- | --- | --- |
| Pump shaft work | 367706.496 W | 367706.496 W |
| Turbine shaft work | 48466225.139 W | matches W_out 4.84662e7 W |
| Heat rejected | 101901481.357 W | Q_out 1.01901e8 W |
| Gross MWe | 47.739232 | 47.739232 |
| Net MWe | 47.106204 | 47.106204 |
| Net thermal efficiency | 0.314041 | 0.314041 |
| Turbine isentropic outlet enthalpy | 2085000.3299571283 J/kg | 2085000.3299571283 J/kg |
| Turbine exhaust quality | 0.85199 | 0.851992488598604 |

Difference in net MWe: 0. First-law residual of the independent calculation: 0 W. Repo energy residual relative: 0. Turbine inlet 680.3274 K. Carnot bound using that temperature and the 300 K sink is 0.559036. Net efficiency 0.314041 is below it.

Helium Brayton fixture, 200 MWt, 80 kg/s:

| Quantity | Independent | Repo |
| --- | --- | --- |
| Compressor shaft work | 75272529.714 W | 75272529.714 W |
| Gross MWe | 118.631884 | 118.631884 |
| Net MWe | 40.122998 | 40.122998 |
| Net thermal efficiency | 0.200615 | 0.200615 |

Difference in net MWe: 0. Turbine inlet 968.3547 K. Carnot bound using the 298.15 K sink is 0.692107. Net efficiency is below it.

Recuperated sCO2 fixture, 80 MWt, 400 kg/s:

| Quantity | Independent | Repo |
| --- | --- | --- |
| Recuperator heat | 16048032.559 W | 16047983.329 W |
| Gross MWe | 20.332359 | 20.332348 |
| Net MWe | 11.582257 | 11.582246 |
| Net thermal efficiency | 0.144778 | 0.144778 |

Net MWe difference repo minus independent: -1.102e-5 MWe. Recuperator heat difference: -49.23 W. The repo energy residual relative is 1.754e-7, inside 1e-6. The small difference is consistent with the recuperator fixed-point tolerance of 1.0e-6 relative enthalpy, and is not a model error. Cooler outlet pressure 7700000 Pa and enthalpy 306234.235 J/kg match the compressor inlet, so this fixture closes.

Net MWe in all three cases equals generator output minus pump or compressor electrical work minus auxiliary power. Generator loss, motor loss and auxiliary power are reported separately. Gross is generator electrical output, before pump or compressor electrical work.

### C. Thermodynamic checks

- First law. The balance is Q_in + W_in = Q_out + W_out + losses, with pipe heat loss already included in Q_out and losses_W passed as 0. Tolerance 1.0e-6. The fixtures close. Generator and motor losses are outside the fluid balance, which is correct because they are not cycle-fluid energy.
- Mass balance. The mass residual tolerance is applied as an absolute kg/s value of 1.0e-6, while the doc calls the tolerance relative. For the single-loop paths the stored mass residual is 0.0, so closure of the returning state is not checked by the mass residual. See cycle closure below.
- Cycle closure. A condenser outlet that does not match the declared cycle inlet is rejected, but only because the energy residual then exceeds 1e-6. Probe: condenser outlet set to 310 K while the inlet is saturated liquid raised CycleBalanceError with energy_residual_relative 0.0124469. Turbine exhaust at 20 kPa with a 10 kPa inlet raised CycleBalanceError with energy_residual_relative 0.0198139. The rejection is real, but the message reports a balance failure rather than a cycle-closure mismatch, and there is no explicit state-closure check.
- Second law. No Carnot comparison is computed or reported. The three fixtures are below the Carnot bound, but the code does not check it. Condenser and cooler approach is checked against the declared pinch, and a sink at 318 K against a condenser outlet of 318.96 K raised SecondLawViolationError. Recuperator temperature cross raises. Recuperator pinch shortfall is flagged and sets usable_for_final_margins False rather than raising.
- Isentropic relations. Turbine h_out = h_in - eta_t (h_in - h_out,s) and pump/compressor h_out = h_in + (h_out,s - h_in) / eta_p match approval item 20. The Rankine isentropic outlet enthalpy matched the independent IF97 value exactly.
- Turbine exhaust moisture. Quality is computed and stored for two-phase H2O. The Rankine fixture exhaust quality is 0.85199, moisture 0.14801. No moisture or quality limit is applied or flagged. A wet exhaust is reported but not judged.
- Gross vs net. Clean on the fixtures: net subtracts pump or compressor electrical work, including motor efficiency, and auxiliary power.

### D. Defect: each heater receives the full calculated MWt

In the generic Rankine path, solver.py gives every heater, steam_generator or boiler component heat = thermal_power_W. A second heat-input component therefore adds the reactor power again.

Probe, Rankine fixture plus a reheater between an HP turbine exhausting at 1.0 MPa and an LP turbine:

- Reported thermal_power_W: 150000000.
- Balance Q_in: 300000000 W.
- Balance closed: True.
- Net MWe: 123.708113.
- Net thermal efficiency: 0.824721.
- Reheater outlet temperature: 1729.0079 K.

The energy balance closes because Q_in is the doubled sum, so the balance check does not catch it. The reported efficiency is computed against the single 150 MWt. This is a first-law error relative to the reactor power. Rev 5 Section 2.7 requires every heat-exchanging component to be modelled and allows practical cycle designs, so a reheat stage must split or allocate the calculated MWt, or be refused until that allocation is an explicit input. Priority P0 for M4-T21.

### E. Other findings

- Combined/indirect IHX. The fixture transferred the full 120 MW, pinch satisfied, minimum end difference 392.83 K. Q is min(reactor thermal power, effectiveness times secondary-side Q_max). The primary-side capacity is not part of Q_max. With primary helium flow reduced to 5 kg/s, the solve raised a CoolProp flash error because the primary outlet enthalpy fell below the helium minimum, instead of a clear heat-exchanger capacity error. Also, if the IHX delivers less than the reactor MWt, the undelivered heat is not reported, and thermal efficiency is still divided by the reactor MWt. IHX pinch is checked only at the two ends, so an internal pinch in a boiling steam generator is not checked.
- Recuperated path applies every declared pipe between the recuperator hot outlet and the cooler, regardless of where the pipe was declared. Pipe placement is not honored on that path.
- Multiple heat sinks without a splitter: two sinks and no splitter raised CycleBalanceError, energy_residual_relative 0.67768. It fails, but because the split path skips condensers when no splitter is declared. It should say a splitter is required.
- Saturated-liquid boundary states. state_from_hP treats enthalpy equal to saturated-liquid enthalpy as two-phase quality 0, labels the phase two_phase, and T_from_h adds out_of_validity_range. The Rankine fixture condenser outlet is saturated liquid and the result is usable_for_final_margins False with four such flags. Slightly subcooled liquid 1 J/kg below hf was also labeled two_phase; 10000 J/kg below hf was labeled liquid with no flag. This is conservative, not a wrong energy result, but it marks normal Rankine condenser outlets unusable.
- Recuperator Q_max is limited by the declared pinch temperatures, so effectiveness is relative to a pinch-limited maximum rather than the usual thermodynamic maximum. The result records Q_max, so this is traceable, but the definition should be stated.
- Zero default efficiencies. Missing efficiency blocks. A bare numeric efficiency without citation or Unverified/Extrapolated tag blocks. An Unverified/Extrapolated efficiency is accepted and the result is not usable for final margins. Balje, ASME PTC 6 and Dostal source IDs raise EfficiencySourceUnavailableError. data/power_conversion/efficiency_sources.json marks all three source_coefficients_unavailable. This matches Rev 5 Section 2.7 and approval item 20.
- Selection order is cycle first, then working fluid. Incompatible pairs are rejected.
- Schema. docs/schemas/power_conversion_result.schema.json requires the cycle, gross and net MWe, components, state table, balances, heat sinks and losses, and sets additionalProperties false. The Rankine test validates the result against it and passed locally.
- SOURCES.md at 1a7c378 still has no M4-T17 section. The ticket doc says SOURCES.md was outside the allowed-file list. Fold this into the M4-T21 consolidated SOURCES.md pass, including the unavailable status of Balje, ASME PTC 6 and Dostal 2004.

### F. M4-T17 verdict and M4-T21 items

Not clean. The single-heater Rankine, helium Brayton and recuperated sCO2 fixtures match an independent CoolProp 8.1.0 calculation, and default efficiencies are correctly banned. The multiple-heater defect can report a closed balance while adding more heat than the calculated MWt.

P0:
1. M4-T17, physics/power_conversion/solver.py. Every heater, steam_generator or boiler receives the full thermal_power_W. A reheat stage doubled Q_in to 300 MW on a 150 MWt case while the balance stayed closed and net efficiency was reported as 0.824721. Fix: require an explicit cited heat split among heat-input components that sums to the calculated MWt, or refuse more than one heat-input component until that split exists. Add a check that Q_in equals the calculated MWt within the balance tolerance, except where an IHX effectiveness reduction is explicitly reported.

P1:
2. M4-T17. Add an explicit cycle-closure check on the returning pressure, enthalpy and mass flow, and report a closure mismatch as such.
3. M4-T17. Report the Carnot bound from the heat-source and sink temperatures, and flag eta_th at or above it.
4. M4-T17. Report turbine exhaust quality and flag it against an explicit cited moisture limit when one is supplied. Do not invent a default moisture limit.
5. M4-T17. Combined/indirect IHX: include primary-side capacity in the transferable-heat limit, replace the CoolProp flash failure at low primary flow with a capacity error, report undelivered reactor heat, and check internal pinch for boiling steam generators.
6. M4-T17. Saturated-liquid and near-saturated liquid states are labeled two_phase and flagged out_of_validity_range, which makes the Rankine fixture unusable for final margins. Classify the saturated-liquid boundary as liquid unless the state is inside the dome.
7. M4-T17. Recuperated path should place pipes where they are declared.
8. M4-T17. Multiple sinks without a splitter should raise a missing-splitter error.
9. Cross-cutting. Add M4-T17 sources and the unavailable Balje, ASME PTC 6 and Dostal status to the M4-T21 SOURCES.md pass.

P2:
10. M4-T17. Document that the mass residual tolerance is absolute, 1.0e-6 kg/s, or make it relative as the doc says.
11. M4-T17. State that recuperator Q_max uses the pinch-limited terminal temperatures.
12. M4-T17. IHX end-only pinch check should be documented if internal pinch is deferred.

Clean within M4-T17:
- Isentropic turbine, pump and compressor equations.
- Gross and net MWe accounting on the single-heater fixtures.
- Missing, uncited and unavailable efficiency sources are blocked.
- Cycle-then-fluid selection.
- Result schema validation in the Rankine test.

Signed: Nuclear engineer
