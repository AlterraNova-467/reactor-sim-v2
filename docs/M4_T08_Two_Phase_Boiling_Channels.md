# M4-T08 Two-Phase Boiling Channels

Ticket: M4-T08 (Two-phase boiling channels with onset of nucleate boiling, subcooled and saturated boiling, and two-phase flow relations)
Branch: cursor/m4-t08-boiling-channels-2eeb, from main at 123abf7
Correlation basis: data/thermal_hydraulics/approved_correlations.json and docs/M4_Correlation_Approval_Record.md (M4-T01)
Related rules: Rev 5 Section 2.6, NN-30

## 1. Scope

M4-T08 adds boiling-channel evaluation for H2O:

- physics/thermal_hydraulics/boiling.py: Bergles-Rohsenow ONB, Thom subcooled boiling, Chen saturated boiling, and the axial regime map.
- physics/thermal_hydraulics/two_phase.py: equilibrium quality, Saha-Zuber onset of significant void, Chexal-Lellouche void fraction, Friedel two-phase friction, void-weighted elevation density, and the boiling channel solver.
- physics/thermal_hydraulics/__init__.py: re-exports the public classes and functions.
- physics/tests/test_m4_t08_boiling_two_phase.py.

CHF evaluation is M4-T11 and is not implemented. Post-CHF is identified only when the caller supplies a CHF value or a post_chf flag. No post-CHF heat-transfer correlation is evaluated.

## 2. Regime map

Each axial zone is assigned one of:

| Regime | Condition |
| --- | --- |
| single_phase_liquid | Equilibrium quality below zero and the single-phase wall superheat is below the Bergles-Rohsenow ONB superheat |
| subcooled_boiling | Equilibrium quality below zero and ONB has been reached |
| saturated_boiling | Equilibrium quality at or above zero, and the zone is not identified as post-CHF |
| post_CHF | Explicit post_chf flag, or imposed heat flux at or above a supplied CHF value |

If neither a CHF value nor a post_chf flag is supplied, the zone note states that CHF is M4-T11 and post-CHF is not identified.

## 3. Boiling correlations

| Record | Correlation | Range | Citation |
| --- | --- | --- | --- |
| B1-BERGLES-ROHSENOW-1964-ONB | q''_ONB = 1082 P[bar]^1.156 (1.8 dT_sat)^(2.16/P[bar]^0.0234), q'' in W/m^2 | 0.1 <= P <= 13.8 MPa | Bergles and Rohsenow (1964), J. Heat Transfer 86(3):365-372; SI units as stated in Liu, Lee and Garimella (2005), Int. J. Heat Mass Transfer 48:5134-5149, Eq. (3) |
| B2-THOM-1965-SUBCOOLED | q'' = 1.0e6 (dT_sat/22.65)^2 exp(2 P[MPa]/8.7); wall superheat by inversion | 5.2 <= P <= 13.8 MPa | Thom et al. (1965); approved SI form, Nuclear engineer item 9 |
| B3-CHEN-1966-SATURATED | h = h_fc + h_nb; F and S from the CTF curve fits | original 0.055 <= P <= 3.48 MPa; pressures above 7.0 MPa are `unverified_range_extension` | Chen (1966); Salko et al. (2023), ORNL/SPR-2023/3125, Sections 12.7.3 and 12.8.1, Eqs. (505)-(508), (525), (527) |

Chen implementation notes:

- F = 1 when 1/X_tt < 0.1, otherwise F = 2.34 (1/X_tt + 0.213)^0.736 (CTF Eq. 525). RELAP5/MOD3 Eq. (4.2-12) prints 2.35. The CTF coefficient is used because the approved record names CTF for the pressure extension. 1/X_tt is not capped at 100.
- S follows CTF Eq. (507). The manual leaves the equalities at 32.5 and 50.9 open; the coded boundaries are Re_2phi <= 32.5, 32.5 < Re_2phi <= 50.9, and Re_2phi > 50.9 with S = 0.1.
- The microscopic term uses the Forster-Zuber coefficient 0.00122. Delta-P is P_sat(T_w) - P from the M4-T04 saturation backend, not the English-unit approximation in CTF Eq. (509).
- The liquid Reynolds number uses G(1-x) and saturated-liquid properties (CTF Eq. 524). Wall temperature solves q'' = h_fc (T_w - T_sat) + h_nb(T_w) (T_w - T_sat).
- Pressures between 3.48 MPa and 7.0 MPa are evaluated and flagged out_of_validity_range against the original Chen range.
- The approval-record 7-15.5 MPa extension printed page was not verified in the retrieved CTF 4.4 text. RELAP5 notes give a saturated-water database maximum of 7.0 MPa. Pressures above 7.0 MPa carry `unverified_range_extension` and `usable_for_final_margins = False`.

Thom is the approved subcooled-boiling wall-temperature correlation. It relates heat flux to wall superheat and does not add a separate forced-convection term.

## 4. Quality, void fraction and pressure drop

Equilibrium quality is x_e = (h - h_f) / h_fg.

Saha-Zuber OSV uses the RELAP5/MOD3 Volume 4 and CTF form: Pe = G D_h cp_f / k_f; Nu' = 455 for Pe <= 70000; St' = 0.0065 for Pe > 70000. The original Saha and Zuber (1974) paper and its numeric validity ranges were not retrieved in M4-T21a either, so those ranges stay explicitly missing. Every OSV evaluation carries that unavailability and is not usable for final margins.

Before OSV, flow quality and void fraction are zero. After OSV, while the bulk is still subcooled, no approved relation gives flow quality. Void fraction and Friedel pressure drop are refused in that region.

For 0 <= x_e <= 1, flow quality is the saturated equilibrium quality. Void fraction is the Chexal-Lellouche drift-flux solution of alpha (C0 j + V_gj) = j_g. The 1992 journal paper cited on the approved record, Nucl. Technol. 98:116-130, was not retrieved, so equation identity with that 1992 paper is not claimed. The implemented equations and Appendix A sample problems are from Chexal and Lellouche, EPRI NP-3989-SR Revision 1 (September 1986). Every Chexal-Lellouche evaluation carries `approval_record_citation_mismatch_pending_signoff`. The 1986 report comparison range includes pipes up to 18 in (0.4572 m). RELAP5/MOD3 documents later modifications; those modifications are not used because the modified equation pages were not verified against a retrieved source. HEM is not used. Elevation pressure drop uses the void-weighted density alpha rho_g + (1 - alpha) rho_f.

Astra formally approved EPRI NP-3989-SR Revision 1 (1986) on 29 December 2026 for vertical LWR steam-water boiling channels. After that sign-off, `approval_record_citation_mismatch_pending_signoff` is lifted. Every Chexal-Lellouche evaluation still cites EPRI NP-3989-SR Revision 1 (1986). D2O boiling remains refused. Saha-Zuber range unavailability and Chen pressures above 7.0 MPa remain fenced.

Friedel phi_lo^2 uses IAEA (2024) Sodium Coolant Handbook, Section 4.2.1.11, Eqs. (571)-(575), with M4-T05 Churchill or bare-rod bundle friction factors for the liquid-only and vapor-only Reynolds numbers. The approved limit mu_l/mu_g < 1000 is checked. The handbook states the correlation for horizontal and vertical upward flow.

## 5. D2O treatment

B1, B2 and B3 apply to H2O only. D2O boiling heat transfer is refused. The retrieved Chexal-Lellouche equations are steam-water equations; D2O void fraction and two-phase pressure drop are refused. D2O saturation properties remain available from CoolProp HeavyWater (M4-T04). The approved D2O CHF fluid-to-fluid scaling is M4-T11 and is not applied here.

## 6. Handbook comparisons

Bergles-Rohsenow and Thom unit tests reproduce the approved formulas to relative tolerance 1e-12, including inversion round trips.

Chen F and S reproduce CTF Eqs. (525) and (507). At 7.0 MPa, G = 1500 kg/(m^2 s), D_h = 0.012 m, x = 0.10 and q'' = 400 kW/m^2, the solver returns T_w = 568.729 K with T_sat = 558.980 K, F = 1.884 and S = 0.120.

Friedel at 7.0 MPa, x = 0.10, G = 1000 kg/(m^2 s), D_h = 0.012 m, smooth pipe, CoolProp saturation properties: phi_lo^2 = 4.072, frictional gradient 3875 Pa/m, mu_l/mu_g = 4.83. The test recomputes IAEA Eqs. (571)-(575) from the returned friction factors and matches to relative tolerance 1e-12.

Chexal-Lellouche versus EPRI NP-3989-SR Revision 1, Appendix A, Table A-1. Properties are CoolProp saturation values at the stated pressure, so small differences from the 1986 EPRI property routines remain.

| Case | Co computed | Co Table A-1 | V_gj computed (ft/s) | V_gj Table A-1 | alpha computed | alpha Table A-1 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 1.2027 | 1.2037 | 0.5939 | 0.5979 | 0.5366 | 0.5361 |
| 2 | 1.1107 | 1.1116 | 0.1370 | 0.1410 | 0.5953 | 0.5947 |
| 3 | 1.1109 | 1.1119 | 0.2257 | 0.2234 | 0.5921 | 0.5914 |
| 4 | 1.1922 | 1.1922 | 0.9063 | 0.9054 | 0.5322 | 0.5323 |
| 5 | 1.0397 | 1.0400 | 5.1155 | 5.1172 | 0.9542 | 0.9538 |
| 6 | 1.0499 | 1.0498 | 4.8377 | 4.8444 | 0.9165 | 0.9171 |
| 7 | 1.2933 | 1.2948 | 1.8410 | 1.8775 | 0.5695 | 0.5700 |
| 8 | 1.3024 | 1.3036 | 4.6678 | 4.6590 | 0.6726 | 0.6714 |

All eight void fractions are within 0.0012 of Table A-1. The largest V_gj difference is case 7, 1.8410 versus 1.8775 ft/s.

A 10-zone hexagonal channel at 7.0 MPa, inlet 540 K, 0.25 kg/s and 180 kW with a cosine axial shape gives regime map subcooled, subcooled, then saturated boiling for the remaining eight zones. Zone 1 is subcooled after OSV, so void fraction is unavailable there.

## 7. Unavailable items

- Saha and Zuber (1974) original paper and its numeric validity ranges were not retrieved. OSV is evaluated with the RELAP5/CTF form and flagged unavailable for final margins.
- Chexal and Lellouche (1992), the citation on the approved record, was not retrieved. The 1986 EPRI Revision 1 equations are used, the source is labeled 1986, and `approval_record_citation_mismatch_pending_signoff` is set. Later RELAP5 modifications are not used.
- Astra formal approval, 29 December 2026: EPRI NP-3989-SR Revision 1 (1986) is the approved Chexal-Lellouche source for vertical LWR steam-water boiling channels. The mismatch flag is lifted. The 1986 citation remains explicit. Later RELAP5 modifications are not used.
- Chen pressures above 7.0 MPa are `unverified_range_extension` and are not usable for final margins.
- Subcooled flow quality after OSV has no approved relation. Void fraction and Friedel pressure drop are refused there.
- D2O boiling heat transfer, D2O void fraction and D2O two-phase pressure drop have no approved treatment in the M4-T08 records and are refused.
- CHF and post-CHF wall temperature are M4-T11. Post-CHF identification requires a supplied CHF value or flag.
- Countercurrent Chexal-Lellouche C3 requires the EPRI CCFL construction, which is not evaluated.
- Chen coefficient difference: CTF prints 2.34 and RELAP5 prints 2.35. CTF 2.34 is used, as recorded above.
