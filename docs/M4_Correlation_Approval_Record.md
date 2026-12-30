# M4 Correlation Approval Record

Ticket: M4-T01 (Record correlation sign-off and stage approved correlation records)
Date: December 21, 2026
Base: main at 9371728
Proposal: M4_TH_Correlations_Proposal.md, SHA-256 df3648b0fb2141e9a1c0aaed50bb183c2a0492cc57097788c4fffaa6edc1eab2
Reviewer: Nuclear engineer (read-only pre-M4 thermal-hydraulics correlations sign-off, December 21, 2026)
Approver: Astra, approvals relayed by Nova on December 21, 2026

## 1. Summary

Nuclear engineer reviewed the pre-M4 thermal-hydraulics correlations proposal read-only on main at 9371728 and verified the proposal SHA-256 df3648b0fb2141e9a1c0aaed50bb183c2a0492cc57097788c4fffaa6edc1eab2. Overall result: 4 items approved, 17 items approved with changes, 0 items rejected. Approved items: 2, 12, 14, 15. Approved with changes: 1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 16, 17, 18, 19, 20, 21.

Astra approved the proposal incorporating all 17 required changes, the download and cross-verification of the 24-pressure 2006 Groeneveld CHF look-up table, the ANSI/ANS-5.1-2014 decay heat data route for M4-T15, and the WMP / temperature handling recommendation. These approvals are recorded in Section 3.

The approved correlations are staged as records in data/thermal_hydraulics/approved_correlations.json, and the verified 2006 Groeneveld CHF look-up table is staged in data/thermal_hydraulics/groeneveld_2006_chf_lut.json with its raw source file alongside. Implementation of the correlations happens in the later M4 tickets named on each record.

## 2. Nuclear engineer verdicts (Section 11 checklist, 21 items)

The verdict text below is the Nuclear engineer sign-off of December 21, 2026 as relayed. Items 8, 9 and 19 were truncated in the relayed message; their approved requirements are recorded from the same sign-off as carried in the M4-T01 ticket instructions, and item 19 additionally records Astra's approved temperature setting.

1. **Coolant properties and water backend** - approved with changes. Use IF97::Water (IAPWS-IF97) as primary for H2O (matches Rev 5 Sections 2.4 and 2.7), with CoolProp Water (IAPWS-95) as cross-check and fallback for any property IF97::Water lacks (e.g. surface tension sigma), logging backend per property. Fix the two missing cp(T) integral terms in physics/materials/thermophysical.py:lbe_oecd_nea_2015_state (+ (1.25e-5/3.0)*(T^3 - 398.0^3) + 4.56e5*(1.0/T - 1.0/398.0)), and wire all remaining catalog thermophysical model IDs.

2. **Out-of-range rule** - approved. Explicit out_of_validity_range flag naming correlation, variable, value, and cited range; zero silent extrapolation; dependent margins set usable_for_final_margins = false.

3. **Single-phase ordinary fluids (H1-H4)** - approved with changes. Approve H1 laminar (4.364 / 3.658) and H2 Gnielinski (1976) primary (3000 <= Re <= 5e6, 0.5 <= Pr <= 2000), adding linear blending across 2300 < Re < 3000. Fix H3 Dittus-Boelter lower bound from IAEA's misprinted 10^5 to Re >= 10^4 (0.6 <= Pr <= 160, L/D >= 10). For H4 rod-bundle correction, use Weisman (1959) (Nucl. Sci. Eng. 6(1):78-79) multiplier C / 0.023 (C = 0.042(P/D) - 0.024 square 1.1 <= P/D <= 1.3; C = 0.026(P/D) - 0.006 triangular 1.1 <= P/D <= 1.5), flagging outside those P/D bounds.

4. **Friction factors (F3, F4/F5, F8)** - approved with changes. Approve F3 Churchill (1977) with 2.457 (Darcy form), F4 Subbotin et al. (1972) laminar bare-rod bundles, and F8 Idelchik (1994) K-losses (logging any smooth-wall assumption). Replace F5 Presser (1967): IAEA (2024) Eqs. (406)-(411) reuse A1 across Re^-0.25 and Re^-0.2, causing a 1.72x upward jump at Re = 50,000 (and triangular is limited to P/D <= 1.2). Use Cheng-Todreas (1986) bare-rod bundle friction (Todreas and Kazimi Nuclear Systems Vol. I, Ch. 9, 1.0 <= P/D <= 1.42) or Rehme (1973) + Churchill.

5. **Wire-wrapped bundles** - approved with changes. Select Cheng-Todreas (1986) (Nucl. Eng. Des. 92(2):227-251; updated 2018) as primary (matches Rev 5 Section 2.6), with Rehme (1973) (Nucl. Technol. 17(1):15-23) as optional cross-check.

6. **Gas regime and near-critical CO2 flag band** - approved with changes. Approve H1/H2/H4 with CoolProp gas properties; add variable-property correction (T_b / T_w)^0.5 when T_w / T_b > 1.2. Flag constant-property Gnielinski as out_of_validity_range for CO2 when 0.95*P_c <= P <= 1.5*P_c (7.01-11.07 MPa) AND |T - T_pc(P)| <= 30 K (require Jackson 2002 supercritical correlation if sCO2 core cooling is exercised inside that band).

7. **Molten salt regime and internal heat generation** - approved with changes. Approve H1/H2 with ORNL salt properties plus Sieder-Tate (mu_b / mu_w)^0.14 (or (Pr_b / Pr_w)^0.11). For internal heat generation in fuel salt, cite and implement analytic superposition (Poppendiek 1954 Chem. Eng. Prog. Symp. Ser. 50(11):93-104; Sparrow and Siegel 1958; e.g., laminar circular channel with adiabatic wall and uniform internal generation, T_w - T_b = q''' R^2 / (16 k)). The earlier 11/48 example was the no-generation uniform-wall-flux factor and is not the adiabatic internal-generation result.

8. **Natural and mixed circulation (explicit Richardson boundaries)** - approved with changes. Approve closed-loop buoyancy momentum balance (blocking if loop geometry undeclared), parallel-channel equal-dP distribution, Churchill and Chu (1975); explicit Ri = Gr/Re^2 boundaries: forced Ri < 0.1 -> Nu_F; mixed 0.1 <= Ri <= 10.0 -> Churchill (1977) AIChE J. 23(1):10-16 n = 3 (assisting (Nu_F^3 + Nu_N^3)^(1/3), opposing (|Nu_F^3 - Nu_N^3|)^(1/3) floored at max(Nu_laminar, 0.5*Nu_N) with opposing-buoyancy degradation warning); natural Ri > 10.0 -> Nu_N (Churchill and Chu 1975).

9. **Boiling (B1, B2, B3 and validity ranges)** - approved with changes. MANDATORY FIX on B2 Thom (1965) (722^2 OCR typo -> 72^2, 100.56x error; exact SI q'' [W/m^2] = 1.0e6 * (dT_sat[K] / 22.65)^2 * exp(2 * P[MPa] / 8.7), 5.2 <= P <= 13.8 MPa); B1 Bergles-Rohsenow (1964) (0.1 <= P <= 13.8 MPa, q''_ONB = 1082 * P[bar]^1.156 * (1.8*dT_sat)^(2.16/P[bar]^0.0234)); B3 Chen (1966) (original 0.055 <= P <= 3.48 MPa; cite CTF/RELAP5 ORNL/SPR-2023/3125 Sec. 12.7.3 when extended to 7-15.5 MPa).

10. **CHF (2006 Groeneveld LUT, W-3, DNBR/MCPR, D2O and RBMK)** - approved with changes. Approve 2006 Groeneveld LUT + K1-K8 + W-3 cross-check + DNBR/iterative MCPR. Prefer the 24-pressure 2006 LUT (NUREG/KM-0011; 11,592 points) so 15.5 MPa interpolates between 15 and 16 MPa (if 15-pressure table is used, document nodes and checksum). For D2O, apply Groeneveld/Ahmad fluid-to-fluid scaling (P/P_c, X_e, G*(D/(rho_l*sigma))^0.5 with CoolProp HeavyWater) and log fluid_scaling_applied (or flag out_of_validity_range). For RBMK-1000 (~7 MPa boiling channels), report MCPR as primary dryout metric and local DNBR as secondary (with bundle K2 and spacer K3).

11. **DNBR/MCPR default limits and warnings** - approved with changes. Approve Rev 5 read-only defaults (DNBR >= 1.30, warn < 1.50; MCPR >= 1.20, warn < 1.30). Record exact citations: Tong (1967) W-3 95/95 limit + NRC NUREG-0800 SRP Sec. 4.4 for DNBR 1.30, NUREG-0800 SRP Sec. 4.4 / GE BWR Tech Specs OLMCPR for MCPR 1.20, and tag 1.50/1.30 explicitly as Rev 5 engineering warning levels.

12. **Liquid-metal and molten-salt boiling as a flag** - approved.

13. **Two-phase pressure drop and void fraction** - approved with changes. Select Friedel (1979) for two-phase friction multiplier phi_lo^2 (mu_l/mu_g < 1000, matches Rev 5 Sec. 2.6) and Chexal-Lellouche (1992) (Nucl. Technol. 98:116-130) or Dix (1971) drift-flux void fraction + Saha-Zuber (1974) OSV. Do not use HEM for BWR/RBMK buoyancy.

14. **Gap conductance model and required inputs** - approved (convert CTF US units cleanly to SI and unit-test against CTF handbook values; zero defaults).

15. **Bonded metallic fuel and TRISO/pebble multilayer conduction** - approved.

16. **Picard convergence criteria (explicit values)** - approved with changes:
    - epsilon_P (max relative pin-zone power change): max(0.01, 2.0 * median_sigma_P_rel) (1.0% floor, hard ceiling 0.05 above which flag insufficient tally precision).
    - epsilon_T_fuel: 5.0 K.
    - epsilon_T_coolant_clad: 1.0 K.
    - k_eff guard: |k^(n) - k^(n-1)| <= max(2.0 * sqrt(s_n^2 + s_(n-1)^2), 2.0e-4) (combined 2-sigma, 2 consecutive iterations).
    - Iteration cap: 15 iterations (hitting cap sets Unverified with reason).
    - Under-relaxation: omega = 0.5 automatically for boiling/high-void-feedback cores (BWR, RBMK) or on sign-flip oscillation, omega = 1.0 (or 0.7) for single-phase cores, logged in provenance.

17. **3-tier thermal limits mapping and normal-operation sources** - approved with changes. Approve 3-tier schema and 10 CFR 50.46(b)(1) (1477.59 K) for LWR DBA clad. Cite Normal Operating sources: IAEA-TECDOC-1496 (UO2 burnup-adjusted melt and Zircaloy/ZIRLO waterside corrosion ~620-650 K outer / ~700 K peak), ASME BPVC Sec. III Div. 5 (SS316H/Alloy 800H/HT-9/Hastelloy-N), OECD-NEA 2015 NEA No. 7268 (LBE steel corrosion ~773-823 K), and IAEA-TECDOC-1645 / NUREG/CR-6844 (TRISO 1523 K normal / 1873 K DBA). Compute % margin = (T_limit - T_val) / T_limit in Kelvin.

18. **ANSI/ANS-5.1-2014 decay heat** - approved with changes. Do not approximate or fabricate the 23-group constants. Wait for Nova/Astra to provide either official ANSI/ANS-5.1-2014 (R2023) tables or approval to transcribe publicly documented DOE/NRC code tables (TRACE / RELAP5 / ORNL SCALE-ORIGEN) with exact version provenance. Always compute fission fractions directly from OpenMC nuclide fission tallies (U-235, U-238, Pu-239, Pu-241, never default to 100% U-235), apply the erratum t <= 10^4 s cutoff in Eq. 28, and emit an explicit out_of_validity_range / LWR-only applicability warning for fast reactors, thorium/U-233 cores, or circulating-fuel MSRs until v2.1 OpenMC nuclide-inventory decay heat is implemented.

19. **WMP temperature treatment** - approved with changes. Do not use nearest-temperature lookup. Direct verification of https://openmc.org/data/ confirms OpenMC's official pregenerated ENDF/B-VIII.0 library distributes 6-temperature pointwise HDF5 (250, 293.6, 600, 900, 1200, 2500 K) with no official WMP sublibrary, whereas ENDF/B-VII.1 includes 423 WMP nuclides (mit-crpg/WMP_Library v1.1). Configure OpenMC with settings.temperature = {'method': 'interpolation', 'multipole': True, 'range': (250.0, 2500.0)}: this automatically uses full WMP on-the-fly Doppler broadening on ENDF/B-VII.1 and continuous linear temperature interpolation (NOT nearest-temperature) on ENDF/B-VIII.0 (logging wmp_active: false, temperature_method: 'interpolation' in provenance, with Nova/Astra sign-off for ENDF/B-VIII.0 until an official WMP sublibrary is published).

20. **MWt bounds and power conversion** - approved with changes. Lock exact isentropic turbine (h_out = h_in - eta_t * (h_in - h_out,s)) and pump/compressor (h_out = h_in + (h_out,s - h_in) / eta_p) enthalpy equations, recuperator effectiveness with pinch-point check (T_hot(x) >= T_cold(x) + dT_pinch), condenser/cooler energy balance, piping Darcy-Weisbach pressure drop (F3 + F8) + heat loss (U * A * dT_lm), and cited component efficiency scaling (Balje n_s-d_s, ASME PTC 6, Dostal 2004 MIT sCO2 report) or explicit cited design inputs (zero default efficiencies).

21. **Pebble-bed correlations (P1, P3, F7)** - approved with changes. Define Re = rho * u_s * D_p / mu using superficial velocity u_s = m_dot / (rho * A_bed) (not interstitial velocity) and Re_m = Re / (1 - eps); fix Yuan et al. Eq. (12) OCR typo u_s^2 (not mu_s^2) in KTA 3102.3 (dP/L = [320/Re_m + 6/Re_m^0.1] * ((1 - eps) / eps^3) * (rho * u_s^2 / (2 * D_p)), valid 1 <= Re_m <= 1e5, 0.36 <= eps <= 0.42); promote KTA 3102.2 (up to Re_m = 1e5) or Gnielinski packed-bed P2 (up to Re = 7.7e5) when high-flow helium HTGRs exceed Wakao's Re = 8500 ceiling.

### Nuclear engineer recommendations on the three flagged gaps

- **Gap 1 (2006 Groeneveld CHF LUT):** Use the authoritative 24-pressure 2006 LUT (0.1, 0.3, 0.5, 1..21 MPa, 21 mass fluxes, 23 qualities; 11,592 points) from NRC NUREG/KM-0011 (Groeneveld 2019) or cross-verify the MIT-licensed 24-pressure 2006LUTdata.txt against both Groeneveld et al. (2007) Nucl. Eng. Des. 237:1909-1922 Table 1 (15 pressures) and Feldman (2014) ANL/GTRI/TM-14/1 (including its 4 published verification triads: (1.7 bar, 8000, 0), (5 bar, 5750, -0.15), (1 bar, 0, -0.5), (210 bar, 8000, 1)). Record the SHA-256 checksum and provenance in SOURCES.md, pending Nova's approval to ingest into data/.
- **Gap 2 (ANSI/ANS-5.1-2014 decay heat and applicability beyond LWRs):** Do not approximate or fabricate the 23-group constants. Wait for Nova/Astra to provide either official tables or approval to transcribe publicly documented DOE/NRC code tables with exact version provenance. Compute fission fractions from OpenMC nuclide fission tallies, apply the erratum t <= 10^4 s cutoff in Eq. 28, and emit an LWR-only applicability warning for non-LWRs.
- **Gap 3 (WMP temperature treatment):** Configure settings.temperature = {'method': 'interpolation', 'multipole': True, 'range': (250.0, 2500.0)}, logging wmp_active and temperature_method in provenance.

## 3. Astra approvals relayed by Nova (December 21, 2026)

1. **Correlations approval (Rev 5 Section 4.2 M4):** Astra approves M4_TH_Correlations_Proposal.md (SHA-256 df3648b0...) incorporating all 17 of Nuclear engineer's required changes (4 approved + 17 approved with changes, 0 rejected).
2. **2006 Groeneveld CHF LUT:** Approved free public download of the 24-pressure 2006 LUT (NRC NUREG/KM-0011, 11,592 points) cross-verified against Groeneveld et al. (2007) Table 1 and Feldman (2014) ANL/GTRI/TM-14/1 (with SHA-256 in SOURCES.md).
3. **ANSI/ANS-5.1-2014 decay heat (M4-T15):** Approved checking and transcribing publicly documented DOE/NRC code tables (TRACE / RELAP5 / ORNL SCALE-ORIGEN) with exact version provenance, OpenMC nuclide fission fractions, erratum t <= 10^4 s cutoff, and non-LWR warning. Do not approximate or fabricate any constants; if no authoritative public 2014 table is available when M4-T15 is reached, pause that ticket and report to Nova so Astra can check NC State Libraries or defer it.
4. **WMP / temperature handling:** Astra approves Nuclear engineer's recommendation: settings.temperature = {'method': 'interpolation', 'multipole': True, 'range': (250.0, 2500.0)} - full WMP automatically on ENDF/B-VII.1 and continuous linear temperature interpolation (never nearest-temperature) on ENDF/B-VIII.0, logged explicitly in provenance (wmp_active, temperature_method).
5. **Housekeeping:** Clean up the cosmetic proposed_for_m3_t22_review label in data/calibration/preset_budgets.json inside M4-T02. M4 may close with M3-T25 still blocked_on_gate_4. Keep Astra's $1.00 additional-credits stop rule active.

## 4. Staged records

| File | Content |
| --- | --- |
| data/thermal_hydraulics/approved_correlations.json | 60 approved correlation, rule, limit and coupling records covering all 21 checklist items, each with formula reference, validity ranges, outside-range behavior, citation, page/table/equation, approval date 2026-12-21 and review verdict. Presser (1967) is recorded with status replaced. |
| data/thermal_hydraulics/groeneveld_2006_chf_lut.json | 24-pressure 2006 Groeneveld CHF look-up table, 11592 entries, with raw source SHA-256 and cross-verification results. |
| data/thermal_hydraulics/groeneveld_2006_chf_lut_source_2006LUTdata.txt | Unmodified raw source transcription (MIT license). |
| docs/schemas/th_correlation_record.schema.json | Schema for the correlation records. |
| docs/schemas/groeneveld_2006_chf_lut.schema.json | Schema for the look-up table record. |

## 5. 2006 Groeneveld CHF look-up table acquisition and cross-verification

- Source: MIT-licensed 2006LUTdata.txt from https://github.com/greenwoodms06/2006_Groeneveld_CriticalHeatFlux_LUT at commit d1748d83e0f0e284265804612eb6c9ed50f7543f (repository note: complete 2006 CHF lookup table from D.C. Groeneveld, NUREG/KM-0011, Appendix C). Raw file SHA-256 bd113fe78e43697200b7af69151dde4ce159e9b2b8be1f615f7e54778aa0e92c, 54218 bytes.
- Grid: 24 pressures (0.1, 0.3, 0.5, 1 ... 21 MPa) x 21 mass fluxes (0 ... 8000 kg/(m^2 s)) x 23 qualities (-0.50 ... 1.00) = 11592 integer entries in kW/m^2, 504 rows by 23 columns.
- Groeneveld et al. (2007) Appendix B (pages 1917-1920) prints 15 pressure blocks (100, 300, 500, 1000, 2000, 3000, 5000, 7000, 10000, 12000, 14000, 16000, 18000, 20000, 21000 kPa) and states that intermediate pressures are not shown. All 7245 cells of these 15 blocks match the downloaded table, including the cells corrected in repository commit 36ef80138d (for example 1000 kPa, G = 500, X = -0.30 reads 8703 and 300 kPa, G = 750, X = 0.60 reads 656 on the page images). Note: the review text names Groeneveld et al. (2007) Table 1; in the paper Table 1 lists data selection criteria, and the printed look-up table is Appendix B, which is the 15-pressure subset used here.
- NUREG/KM-0011 Appendix C (complete table, PDF pages 108-121): the direct NRC download returned HTTP 403, so the document was retrieved from the Internet Archive (SHA-256 de22ad2cde0e4162a6f40d0de5fdafabec46947548bd77b6fc8b61d0dc2ae5e8). All 11592 cells across all 24 pressures match, including the 9 pressures not printed in the 2007 Appendix B (4, 6, 8, 9, 11, 13, 15, 17, 19 MPa). 11518 cells matched directly by OCR of the page images; the remaining 74 cells (66 left blank by OCR and 8 OCR misreads, mostly dark-shaded cells) were confirmed by visual inspection.
- Feldman (2014) ANL/GTRI/TM-14/1 Figure 1 (page 4), trilinear interpolation:

| P (bar) | G (kg/(m^2 s)) | X | Feldman published CHF (kW/m^2) | Table interpolated CHF (kW/m^2) | Result |
| --- | --- | --- | --- | --- | --- |
| 1.7 | 8000 | 0 | 5795.2 | 5795.2 | match |
| 5 | 5750 | -0.15 | 10847.5 | 10847.5 | match |
| 1 | 0 | -0.5 | 8111 | 8111 | match |
| 210 | 8000 | 1 | 0 | 0 | match |

The Figure 1 interpolation corner values (5392, 6544, 10581, 11114, 8111, 0) are also reproduced exactly.

## 6. Open items carried forward

- ANSI/ANS-5.1-2014 23-group constants are not staged in M4-T01; they are transcribed in M4-T15 under Astra's approval, or M4-T15 pauses and reports to Nova.
- Validity ranges for Cheng-Todreas and Rehme wire-wrapped friction, Chexal-Lellouche void fraction and Saha-Zuber OSV are transcribed from the cited sources at implementation (M4-T06, M4-T08); the records state this.
- The H1 Kays, Crawford and Weigand edition and table are confirmed at implementation in M4-T05.
- The cosmetic proposed_for_m3_t22_review label in data/calibration/preset_budgets.json is cleaned up in M4-T02.
- M3-T25 remains blocked_on_gate_4.

## 7. M4-T15 owner decision, 28 December 2026

Astra, relayed by Nova, directed M4-T15 to use the public ANSI/ANS-5.1-2005 23-group tables reproduced in NRC DG-3050 (ADAMS ML16139A215, December 2016, Table 1 and the other tables that guide contains). The later edition named in the 21 December 2026 approval is not available from NC State Libraries.

This entry appends the deviation. Earlier sections are unchanged.

- Model ID: `ans_5_1_2005`.
- Correlation record updated to `DECAY-HEAT-ANS-5-1-2005`.
- Coefficients staged in `data/thermal_hydraulics/ans_5_1_2005_decay_heat.json`, cited to DG-3050 Table 1, page 9.
- G(t) for cooling time below 1e4 s is taken from RELAP-7 Theory Manual INL/EXT-14-31366 Revision 3, Section 10.2, Equation (931), which states that the 2005 standard uses that factor.
- U-239/Np-239 constants, Gmax(t) at or above 1e4 s, and the 2005 uncertainty tables were not found as printed values in a public NRC/DOE source. Those items are `source_coefficients_unavailable` and evaluation refuses.
- ANSI/ANS-5.1-2014 additions that are not part of this 2005 implementation (explicit Cs-134 for cooling time above 1e4 s, and other-actinide terms for long spent-fuel cooling) are not included. Results in that regime are flagged and are not usable for final margins.

## 8. M4-T21a citation and range notes, 29 December 2026

These notes append the M4-T20 audit corrections. Earlier approval text is unchanged.

- Chexal-Lellouche: the 1992 journal paper Nucl. Technol. 98:116-130 was not retrieved. The implemented source is EPRI NP-3989-SR Revision 1 (1986). Evaluations carry `approval_record_citation_mismatch_pending_signoff`. The 1992 citation is not claimed for the implemented equations.
- Chen (1966): the 7-15.5 MPa extension printed page was not verified in retrieved CTF 4.4 text. Pressures above 7.0 MPa are `unverified_range_extension` and are not usable for final margins.
- Saha-Zuber (1974) numeric validity ranges were not retrieved and remain explicitly missing.
- Poppendiek adiabatic laminar internal generation uses `T_w - T_b = q''' R^2 / (16 k)`. The earlier 11/48 example was the no-generation uniform-wall-flux factor.
- FLiBe-UF4 properties and unstaged Jackson (2002) near-critical CO2 evaluation remain refused.

## 9. Astra formal sign-offs, 29 December 2026

These entries append Astra's formal approvals. Earlier approval text is unchanged.

### 9.1 M4-T08 Chexal-Lellouche source

Astra formally approved EPRI NP-3989-SR Revision 1 (1986) on 29 December 2026 as the Chexal-Lellouche source for vertical LWR steam-water boiling channels.

- Implemented equations and Appendix A sample problems remain those of EPRI NP-3989-SR Revision 1 (September 1986).
- The 1992 journal paper Nucl. Technol. 98:116-130 was not retrieved and is not claimed for the implemented equations.
- `approval_record_citation_mismatch_pending_signoff` is lifted for vertical LWR steam-water evaluations.
- D2O boiling, void and two-phase pressure drop remain refused.
- Saha-Zuber (1974) numeric validity ranges remain missing; OSV evaluations remain not usable for final margins.
- Chen pressures above 7.0 MPa remain `unverified_range_extension` and not usable for final margins.
- Record `TP-CHEXAL-LELLOUCHE-1992-VOID` keeps its identifier, date_added and approval_date 2026-12-21. The source citation, page reference and notes now name the approved 1986 EPRI report.

### 9.2 M4-T09 natural-circulation scoped acceptance criterion

Astra formally approved the Nuclear engineer scoped criterion on 29 December 2026.

For single-phase uniform-diameter loops inside the IAEA-TECDOC-1474 Annex 13 uniform-diameter database (`D = 6-40 mm`, `H = 0.38-2.3 m`), with every segment fully laminar (`Re <= 2300`) or the loop wholly turbulent (every segment `Re >= 4000`), the coupled solver Reynolds number must agree with Annex 13 Eq. (20) or Eq. (21) within 2 percent. `N_G` is from Eq. (23). The friction factor is evaluated at the correlation Reynolds number.

- Inside that verified scope, and when the solver satisfies the criterion, `unvalidated_loop_solver` is lifted and the approved scope and criterion are recorded in provenance.
- Outside that scope (transition regime, two-phase natural circulation, non-uniform-diameter loops, or outside `D = 6-40 mm` / `H = 0.38-2.3 m`), `unvalidated_loop_solver` remains True and the result is not usable for final margins.
- The 2 percent bound is the approved criterion. It is not a published Annex 13 or BARC tolerance.
- BARC/2001/E/034 Table A-3.4 scatter remains reported separately and is not the pass/fail set.
- Correlation consistency with Annex 13 is the approved acceptance check. It is not an experimental BARC match.

