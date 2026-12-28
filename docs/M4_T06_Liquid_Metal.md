# M4-T06 Liquid Metal Regime Heat Transfer and Flow (Na, Pb, LBE, NaK-78)

Ticket: M4-T06 (Liquid metal regime heat transfer and flow)
Branch: ticket/M4-T06, from ticket/M4-T05
Correlation basis: docs/M4_Correlation_Approval_Record.md and data/thermal_hydraulics/approved_correlations.json (M4-T01), M4_TH_Correlations_Proposal.md Section 5.2 (L1-L3), Nuclear engineer item 5 (wire-wrapped friction) and item 12 (boiling flag).

## 1. Scope

M4-T06 adds the liquid-metal regime for Na, Pb, LBE and NaK-78:

- physics/thermal_hydraulics/liquid_metal.py: Mikityuk (2009) rod-bundle Nusselt, Skupinski et al. (1965) tube Nusselt with Seban-Shimazaki (1951) cross-check, upgraded Cheng-Todreas (2018) wire-wrapped bundle friction with Rehme (1973) cross-check, cited freezing and boiling limit checks, and the axial liquid-metal channel solver.
- physics/thermal_hydraulics/__init__.py: re-exports the public classes and functions.
- physics/tests/test_m4_t06_liquid_metal.py: handbook Nusselt, Peclet and P/D flags, freezing and boiling flags, wire-wrap friction, and axial channel tests.
- data/thermal_hydraulics/approved_correlations.json: L1, L2, L3 and LM-FREEZING-FLAG records, and transcribed F6 validity ranges.

Bare-rod bundle and pipe friction reuse M4-T05 (Churchill, Subbotin, Cheng-Todreas bare rod). Coolant properties reuse M4-T04.

## 2. Heat transfer correlations

| Record | Correlation | Validity | Citation |
| --- | --- | --- | --- |
| L1-MIKITYUK-2009-BUNDLE | Nu = 0.047 [1 - exp(-3.8 (P/D - 1))] (Pe^0.77 + 250) | 30 <= Pe <= 5000, 1.1 <= P/D <= 1.95; triangular and square arrays | Mikityuk, K. (2009), Nucl. Eng. Des. 239(4):680-687, as given in IAEA (2024) Sodium Coolant Handbook IAEAL 24-01660, Sections 3.2.8.18 Eq. (203) and 3.2.9.5 Eq. (210) |
| L2-SKUPINSKI-1965-TUBE | Nu = 4.82 + 0.0185 Pe^0.827 | 58 <= Pe <= 1.31e4, 0 <= Pr <= 0.1, 1e4 <= Re <= 5e6, uniform heat flux | Skupinski, Tortel and Vautrey (1965), Int. J. Heat Mass Transfer 8:937-951, as given in IAEA (2024) Section 3.2.1.22 Eq. (83); OECD-NEA (2015) Table 10.7.5 |
| L3-SEBAN-SHIMAZAKI-1951-TUBE | Nu = 5 + 0.025 Pe^0.8 (cross-check) | 100 <= Pe <= 2e4, 0 <= Pr <= 0.1, 1e4 <= Re <= 5e6, uniform wall temperature | Seban and Shimazaki (1951), Trans. ASME 73:803-809, as given in IAEA (2024) Section 3.2.1.3 Eq. (51) |

Pe < 30 is below the Mikityuk range. No laminar liquid-metal bundle limit is approved, so the Mikityuk expression is evaluated and flagged; usable_for_final_margins is False.

IAEA (2024) Fig. 36 compares triangular-bundle correlations at P/D = 1.17. IAEA Section 6 states that the Skupinski minimum Nusselt number is 4.82.

## 3. Handbook comparison

Computed values use the cited formulae. Handbook values are those formulae evaluated at the cited Peclet numbers (the handbooks publish the correlations, not a separate Nusselt table).

| Case | Computed Nu | Handbook Nu | Difference |
| --- | --- | --- | --- |
| Mikityuk, P/D 1.17, Pe 30 | 5.898252 | 5.898252 | 0 |
| Mikityuk, P/D 1.17, Pe 100 | 6.366871 | 6.366871 | 0 |
| Mikityuk, P/D 1.17, Pe 400 | 7.846472 | 7.846472 | 0 |
| Mikityuk, P/D 1.17, Pe 1000 | 10.157827 | 10.157827 | 0 |
| Mikityuk, P/D 1.17, Pe 2000 | 13.378407 | 13.378407 | 0 |
| Mikityuk, P/D 1.17, Pe 5000 | 21.359705 | 21.359705 | 0 |
| Skupinski, Pe 58 | 5.351529 | 5.351529 | 0 |
| Skupinski, Pe 100 | 5.654011 | 5.654011 | 0 |
| Skupinski, Pe 400 | 7.444674 | 7.444674 | 0 |
| Skupinski, Pe 1000 | 10.419790 | 10.419790 | 0 |
| Skupinski, Pe 5000 | 26.014341 | 26.014341 | 0 |
| Skupinski, Pe 13100 | 51.826194 | 51.826194 | 0 |
| Skupinski intercept (Pe -> 0) | 4.82 | IAEA Section 6 minimum 4.82 | 0 |
| Seban-Shimazaki, Pe 100 | 5.995268 | 5.995268 | 0 |
| Seban-Shimazaki, Pe 400 | 8.017088 | 8.017088 | 0 |
| Seban-Shimazaki, Pe 1000 | 11.279716 | 11.279716 | 0 |
| Seban-Shimazaki, Pe 5000 | 27.757053 | 27.757053 | 0 |
| Seban-Shimazaki, Pe 20000 | 73.986483 | 73.986483 | 0 |

## 4. Flow

Rod-bundle channels use M4-T05 bare-rod friction unless friction_geometry is wire_wrapped_bundle. Tube channels use Churchill pipe friction and require explicit relative_roughness.

| Record | Correlation | Validity | Citation |
| --- | --- | --- | --- |
| F6-CHENG-TODREAS-1986-WIRE-WRAP | Upgraded Cheng-Todreas detailed (2018): laminar, transition and turbulent Darcy f from interior, edge and corner subchannel constants | 50 <= Re <= 1e6, 1.0 <= P/D <= 1.42, 8.0 <= H/D <= 52.0, 7 <= n_rods <= 217 | Chen, Chen and Todreas (2018), Nucl. Eng. Des. 335:356-373; Atz, Smith and Heidet, DASSH Theory Manual ANL/NSE-21/33 (2021) Sections 4.1.4 and 4.1.6, Table 1 and Table 2 |
| F6-REHME-1973-WIRE-WRAP | Rehme (1973) Darcy f, cross-check | 1e3 <= Re <= 3e5, 1.1 <= P/D <= 1.42, 8 <= H/dm <= 50, 7 <= n_rods <= 217 | Rehme (1973), Nucl. Technol. 17(1):15-23, as given in IAEA (2024) Section 4.1.4.4 Eqs. (459)-(460) |

UCTD constants used: Re_bL = 320 * 10^(P/D - 1); Re_bT = 10000 * 10^(0.7 (P/D - 1)); W_dT = (19.56 - 98.71 (Dw/D) + 303.47 (Dw/D)^2) (H/D)^(-0.541); W_dL = 1.4 W_dT; W_sT = -11.0 log10(H/D) + 19.0; W_sL = W_sT; transition exponent 7. Bare-rod subchannel constants are DASSH Table 2.

IAEA (2024) Eq. (459) prints the Rehme exponent 0.9335. DASSH Eq. (4-1) prints 0.93335. The IAEA value is used.

Wire-wrap geometry (rod diameter, pitch, wire diameter, lead, duct-to-rod gap, rod count) is an explicit input. Missing fields raise MissingTHInputError.

## 5. Freezing and boiling limits

| Coolant | Melting point [K] | Source | Normal boiling point [K] | Source |
| --- | --- | --- | --- | --- |
| Na | 370.98 | Fink and Leibowitz (1995) ANL-RE-95/2 Table 1, catalog sodium.json | 1154.7 | Fink and Leibowitz (1995) Table 1, catalog sodium.json |
| Pb | 600.6 | OECD-NEA (2015) Eq. (2.1), catalog lead.json | 2021 +/- 3 | OECD-NEA (2015) Section 2.6.1 Eq. (2.7) |
| LBE | 398.0 | OECD-NEA (2015) Eq. (2.1), catalog lbe.json | 1927 +/- 16 | OECD-NEA (2015) Section 2.6.3 Eq. (2.9) |
| NaK-78 | 260.5 | Foust (1972) Chapter 1, catalog nak_78.json | 1058.15 (785 degC, estimate) | Foust (1972) Chapter 1 |

T < T_melt raises freezing_risk and below_melting_point. T > T_boil raises boiling_risk and above_boiling_point. Both set usable_for_final_margins False. Liquid metals remain single-phase below the cited boiling temperature (approved LM-MS-BOILING-FLAG). Equality with the limit is not a violation.

## 6. Axial channel solver

solve_channel_liquid_metal integrates h_out = h_in + Q_cell / m_dot from the M4-T03 mapped power, recovers T_b from T_from_h (M4-T04), evaluates Pe = Re Pr, Nu (L1 for rod_bundle, L2 for tube), h_conv = Nu k / D_h, T_co = T_b + q'' / h_conv, and T_ci from cylindrical clad conduction with k_clad(T). Freezing and boiling are checked on T_b and T_co. Out-of-range Peclet, P/D, Re, Pr, properties or limits carry explicit flags; values are the cited expression at the requested state, never clamped.

## 7. Notes for review

- OECD-NEA (2015) recommended boiling points are 2021 K (Pb) and 1927 K (LBE). Older handbook values 2016 K and 1943 K are source data, not the handbook recommendations.
- NaK-78 boiling 785 degC is recorded by Foust as an estimate.
- Cheng-Todreas bare-rod constants apply for 1.0 <= P/D (or W/D) <= 1.5; UCTD bundle P/D is flagged above 1.42.
- DASSH Table 1 lists UCTD n_rods 7-217. One later compilation lists 7-271; the DASSH range is used.
