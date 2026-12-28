# M4-T07 Gas and Molten-Salt Regimes

Ticket: M4-T07 (gas regime He and CO2/sCO2, molten-salt regime FLiBe, FLiNaK and FLiBe-UF4, pebble-bed geometries)
Branch: cursor/m4-t07-gas-molten-salt-014a, from main at 123abf7
Correlation basis: data/thermal_hydraulics/approved_correlations.json and docs/M4_Correlation_Approval_Record.md (M4-T01)

## 1. Scope

M4-T07 adds:

- physics/thermal_hydraulics/gas_regime.py: H1/H2/H4 with CoolProp Helium and CarbonDioxide, the approved variable-property correction, and the near-critical CO2 flag.
- physics/thermal_hydraulics/molten_salt.py: H1/H2 with ORNL FLiBe and FLiNaK properties, Sieder-Tate correction, freezing flags, and fuel-salt internal heat generation.
- physics/thermal_hydraulics/pebble_bed_th.py: Wakao, KTA 3102.2, Gnielinski packed-bed and KTA 3102.3, using the M2 design packing fraction.
- physics/tests/test_m4_t07_gas_regime.py, test_m4_t07_molten_salt.py, test_m4_t07_pebble_bed_th.py.

data/thermal_hydraulics/ was not modified. FLiBe-UF4 properties remain blocked.

## 2. Correlations

| Record | Correlation | Range / rule | Citation |
| --- | --- | --- | --- |
| GAS-VARIABLE-PROPERTY-CORRECTION | H1/H2/H4; Nu multiplied by (T_b/T_w)^0.5 when T_w/T_b > 1.2 | correction trigger T_w/T_b > 1.2 | Gnielinski (1976); Weisman (1959); CoolProp 8.1.0; Nuclear engineer item 6 |
| CO2-NEAR-CRITICAL-FLAG-BAND | constant-property Gnielinski flagged | 0.95 P_c <= P <= 1.5 P_c (7.01-11.07 MPa) and abs(T - T_pc) <= 30 K | Nuclear engineer item 6; M4-T04 T_pc from CoolProp cp maximum |
| MOLTEN-SALT-SIEDER-TATE | H1/H2 times (mu_b/mu_w)^0.14 or (Pr_b/Pr_w)^0.11 | Gnielinski Pr 0.5-2000 | Sieder and Tate (1936); ORNL/TM-2006/12 |
| MOLTEN-SALT-INTERNAL-HEAT-GENERATION | Poppendiek superposition | laminar circular channel | Poppendiek ORNL-1395 Eq. (15); Poppendiek (1954); Sparrow and Siegel (1958) |
| P1-WAKAO-PEBBLE-BED | Nu = 2 + 1.1 Re^0.6 Pr^(1/3) | 15 <= Re <= 8500 | Wakao, as given in Yuan et al., ANL/OSTI 2997217 Eq. (9) |
| P3-KTA-3102-2-PEBBLE-BED | KTA 3102.2 | 100 < Re_m < 1e5, 0.36 <= eps <= 0.42 | Yuan et al. Eq. (11) |
| P2-GNIELINSKI-PACKED-BED | Yuan Eq. (8) | Re <= 7.7e5, 0.7 <= Pr <= 1e4, 0.26 <= eps <= 0.935 | Yuan et al. Eq. (8) and Table IV |
| F7-KTA-3102-3-PEBBLE-BED-PRESSURE-DROP | KTA 3102.3 with u_s^2 | 1 <= Re_m <= 1e5, 0.36 <= eps <= 0.42 | Yuan et al. Eqs. (12)-(14); OCR mu_s^2 corrected to u_s^2 |

Pebble-bed Re uses superficial velocity u_s = m_dot / (rho A_bed). Re_m = Re / (1 - eps). Packing fraction is the M2 target_packing_fraction; eps = 1 - packing.

Primary pebble-bed Nu: Wakao inside 15 <= Re <= 8500. Above Re = 8500, KTA 3102.2 is promoted when inside its range; otherwise Gnielinski packed-bed P2 is promoted when inside its range.

## 3. Internal heat generation

Poppendiek ORNL-1395 (laboratory report of the 1954 symposium paper) Eq. (15):

T_w - T_b = (q''' R^2 / k) (11 F - 8) / 48

F = 1 - 2 q''_wall / (q''' R), with q''_wall > 0 when heat leaves the fluid.

Adiabatic wall: F = 1, T_w - T_b = q''' R^2 / (16 k).

The M4-T01 example text gives T_w - T_b = 11 q''' R^2 / (48 k) for a laminar circular channel with an adiabatic wall. That coefficient is the no-generation laminar uniform-wall-flux factor Nu = 48/11. It does not match Poppendiek Eq. (15) at F = 1. Physics accuracy is ranked above the example wording, so the cited analytic solution is implemented and the discrepancy is reported.

Turbulent generation wall-to-bulk differences in ORNL-1395 are graphical (Fig. 6). No closed cited formula is staged, so turbulent generation evaluation is refused. Annular generation is refused because no approved annular analytic solution is staged.

## 4. Unavailable items

- Jackson (2002): named as required inside the near-critical CO2 band, but M4-T01 did not stage the formula, coefficients or validity ranges. Evaluation is refused. Near-critical CO2 states are flagged and usable_for_final_margins is False.
- FLiBe-UF4 properties: flibe_uf4_ornl_cp/k/mu remain source_coefficients_unavailable. Pure FLiBe values are not substituted. Channel evaluation of FLiBe-UF4 is refused.
- Turbulent and annular fuel-salt generation temperature differences: refused as above.
- Annular molten-salt channels: H1/H2 are circular-tube correlations. Annular rings are evaluated with the mesh hydraulic diameter and flagged.

## 5. Flags

- Out-of-range correlation points keep the cited-expression value, carry ValidityFlag (correlation, variable, value, valid_range) and set usable_for_final_margins False.
- Molten salt below the cited melting point (FLiBe 732.0 K, FLiNaK 727.0 K, FLiBe-UF4 liquidus 732.0 K) is flagged.
- Near-critical CO2 flags constant-property Gnielinski.
- KTA pebble-bed correlations flag eps outside 0.36-0.42. A design packing of 0.20 (eps = 0.80) is therefore not usable for final margins.

## 6. Handbook comparisons

Unit tests reproduce the cited formulas:

- Wakao at Re = 100, Pr = 0.70
- KTA 3102.2 and KTA 3102.3 at eps = 0.39
- Gnielinski packed-bed Yuan Eq. (8)
- Ergun Yuan Eq. (14) as comparison
- Helium Gnielinski identical to M4-T05
- Variable-property factor (800/1000)^0.5
- Sieder-Tate (mu_b/mu_w)^0.14 from ORNL FLiBe viscosity
- Poppendiek adiabatic coefficient 1/16
- CO2 P_c band 0.95 P_c and 1.5 P_c versus 7.01-11.07 MPa
- M4-T04 near-critical state CO2 308 K, 8 MPa

## 7. Verification

Ticket tests: `pytest physics/tests -k "gas_regime or molten_salt or pebble_bed_th"` — 25 passed.

`ruff check physics tests data` — passed.

`python data/schema_validator.py` — passed.

`python data/nuclear_data/verify_manifest.py` — failed because ENDF/B-VIII.0 and ENDF/B-VII.1 cross_sections.xml are not present on this VM (environmental).

`pytest tests physics/tests` — 733 passed; remaining failures and errors are missing ENDF/B libraries, Cargo 1.83 lacking edition2024, and a worker-launch check that expects `reactor_sim_v2` in the interpreter path.
