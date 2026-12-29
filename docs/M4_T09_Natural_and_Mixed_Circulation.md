# M4-T09 Natural and Mixed Circulation

Ticket: M4-T09 (Natural and mixed circulation with the explicit loop buoyancy/momentum balance and mixed-convection heat transfer)
Branch: cursor/m4-t09-natural-mixed-circulation-cf7b, from main at 81f8b3d
Correlation basis: data/thermal_hydraulics/approved_correlations.json and docs/M4_Correlation_Approval_Record.md (M4-T01)
Related rules: Rev 5 Section 2.6, NN-30, Section 4.2 M4

## 1. Scope

M4-T09 adds:

- physics/thermal_hydraulics/natural_circulation.py: closed-loop buoyancy/momentum balance, parallel-channel equal-dP distribution, Churchill and Chu natural convection, and the approved Richardson-number mixed-convection rule.
- physics/thermal_hydraulics/__init__.py: re-exports the public classes and functions.
- physics/tests/test_m4_t09_natural_circulation.py.

Friction, form losses and the parallel-channel solver are reused from M4-T05. Forced-convection Nu_F is reused from M4-T05 for H2O and D2O, from M4-T06 for Na, Pb, LBE and NaK-78, and from M4-T07 for He, CO2/sCO2, FLiBe and FLiNaK. FLiBe-UF4 keeps the M4-T07 property refusal. Two-phase friction, void fraction and elevation density are reused from M4-T08.

Loop mass-flow results carry the explicit flag `unvalidated loop solver` and `usable_for_final_margins = False`. The Nuclear engineer has not approved an acceptance criterion for the BARC/2001/E/034 comparison, so the loop solver stays unvalidated.

## 2. Loop model

Approved record NC-LOOP-MOMENTUM-BALANCE requires the steady closed-loop integral of rho g dz balanced by friction and local form losses, with local densities. Parallel channels share equal pressure drop.

Each loop segment carries length, hydraulic diameter, flow area, signed elevation change, pressure, and either a single-phase temperature or a two-phase quality. Relative roughness is explicit for pipe segments. Form-loss K values carry a citation or label (F8, reused from M4-T05). Missing loop geometry, segment thermal state, roughness or form-loss coefficients raise MissingTHInputError and list the missing fields. Nothing is defaulted.

The closed-loop residual at a trial mass flow is

    R = -sum_i (rho_i g dz_i) + dP_pump - sum_i dP_friction,i - sum_i dP_form,i - dP_acceleration

with g = 9.80665 m/s^2. Single-phase pipe friction uses F3 Churchill (1977) with coefficient 2.457. Bare-rod bundle segments use the M4-T05 bundle friction path. Local losses use dP = K rho v^2 / 2. Two-phase H2O segments use Friedel (1979) friction and void-weighted elevation density alpha rho_g + (1 - alpha) rho_f. HEM density is not used for buoyancy.

The loop is required to be closed: the sum of signed elevation changes must be within 1e-9 m of zero.

## 3. Solution method

Loop mass flow is found by bisection on R. The lower bracket starts at 1e-8 kg/s and the upper bracket starts at 1 kg/s and is doubled until R changes sign, up to 40 expansions. Convergence requires |R| <= 1e-10 times the larger of |buoyancy|, |friction| and 1e-12 Pa, or a mass-flow bracket smaller than the same relative tolerance. Failure to bracket or converge raises or sets usable_for_final_margins False.

After the loop flow is solved, parallel core channels are distributed with the M4-T05 equal-pressure-drop solver.

## 4. Mixed convection

Approved record MC-CHURCHILL-1977-COMBINATION:

- Ri = Gr / Re^2
- Ri < 0.1: Nu = Nu_F
- 0.1 <= Ri <= 10.0: assisting Nu = (Nu_F^3 + Nu_N^3)^(1/3); opposing Nu = (|Nu_F^3 - Nu_N^3|)^(1/3) floored at max(Nu_laminar, 0.5 Nu_N) with an opposing-buoyancy degradation warning
- Ri > 10.0: Nu = Nu_N

Nu_N uses the Churchill and Chu (1975) all-Rayleigh form. The original 1975 paper was not retrieved. The implemented expression is the transcription in the retrieved Chapter 9 free-convection notes, Eq. (9.6):

    Nu = {0.825 + 0.387 Ra^(1/6) / [1 + (0.492/Pr)^(9/16)]^(8/27)}^2

Those notes state that the relation is most accurate for 1e-1 < Ra_L < 1e9. Points outside that range are evaluated with the cited expression and flagged out_of_validity_range. Gr uses beta = -(1/rho) d rho / dT from M4-T04 densities.

## 5. Benchmark comparison

### 5.1 Churchill and Chu handbook case

Retrieved Chapter 9 free-convection notes, Example 9.1: vertical plate, Ra_L = 7.656e8, Pr = 0.7202, Nu = 113.4. The implemented expression returns Nu = 113.376, relative difference 2.1e-4 from the tabulated 113.4.

### 5.2 BARC/2001/E/034 rectangular loop, VHVC orientation

Source: Vijayan et al., BARC/2001/E/034, retrieved from the INIS transcription. Geometry and losses used:

- inside diameter 26.9 mm (Section 3.1)
- H = 2.2 m and Lt = 7.23 m (Table 12)
- VHVC centre-line elevation difference 0.9025 m (Table 1)
- heater length 0.735 m and cooler length 0.800 m (Section 3.1)
- K_total = 4.8 from four elbows K = 0.9 and three tees K = 0.4 (Section 4.1, citing Streeter and Wylie 1983)
- loop open to atmosphere, near atmospheric (Section 3.1)

All 18 Table A-3.4 VHVC rows decoded from the retrieved transcription are used. Each tabulated mass flow is consistent with W = Q / (cp dTh) at the tabulated loop-average temperature within 0.2 percent using M4-T04 properties at 101325 Pa. Table Re is an OCR transcription of a derived column; row integrity is the energy-balance check.

The earlier benchmark held the measured heater Delta T fixed. That is not the steady-state loop problem. The M4-T21a comparison solves the coupled power-imposed steady state: Delta T = Q / (m_dot cp), with cp from M4-T04 at the tabulated loop-average temperature and 101325 Pa, iterated with the closed-loop momentum residual. Measured heater Delta T is not held fixed. K and the published driving height are not adjusted.

The closed loop uses the published VHVC rectangle: vertical limbs of height H = 2.2 m, horizontal connectors that close Lt = 7.23 m, heater and cooler lengths from Section 3.1, and thermal-centre elevation difference Delta zc = 0.9025 m from Table 1. Fig. A-1.4 coordinates were not readable, so the heater and cooler are centred on H/2 - Delta zc/2 and H/2 + Delta zc/2. That placement is logged. Pressure is logged as standard atmosphere 101325 Pa because the source states only near-atmospheric. Relative roughness is logged as eps/D = 0 because glass-tube roughness is not tabulated.

| Qh (W) | T (C) | dTh_table (C) | W_table (kg/s) | W_coupled (kg/s) | relative difference | dTh_coupled (C) |
| --- | --- | --- | --- | --- | --- | --- |
| 105 | 29.400 | 2.000 | 0.012561 | 0.011058 | -12.0% | 2.271 |
| 150 | 40.430 | 1.750 | 0.020527 | 0.015868 | -22.7% | 2.262 |
| 206 | 34.350 | 3.500 | 0.014091 | 0.016584 | +17.7% | 2.972 |
| 255 | 44.820 | 2.740 | 0.022286 | 0.021242 | -4.7% | 2.873 |
| 305 | 38.820 | 4.000 | 0.018260 | 0.021187 | +16.0% | 3.445 |
| 345 | 49.210 | 4.370 | 0.018901 | 0.025238 | +33.5% | 3.271 |
| 405 | 43.540 | 4.160 | 0.023314 | 0.025479 | +9.3% | 3.804 |
| 448 | 53.320 | 4.750 | 0.022572 | 0.027224 | +20.6% | 3.936 |
| 512 | 47.770 | 5.065 | 0.024203 | 0.028259 | +16.8% | 4.335 |
| 552 | 57.180 | 4.953 | 0.026661 | 0.028621 | +7.4% | 4.612 |
| 605 | 53.730 | 4.250 | 0.034067 | 0.029332 | -13.9% | 4.934 |
| 640 | 60.230 | 4.640 | 0.032986 | 0.030056 | -8.9% | 5.091 |
| 740 | 63.130 | 5.470 | 0.032340 | 0.031937 | -1.2% | 5.538 |
| 805 | 62.400 | 5.220 | 0.036867 | 0.032795 | -11.0% | 5.867 |
| 845 | 66.870 | 5.490 | 0.036769 | 0.034055 | -7.4% | 5.927 |
| 922 | 65.840 | 6.230 | 0.035367 | 0.034976 | -1.1% | 6.298 |
| 925 | 69.030 | 5.680 | 0.038895 | 0.035513 | -8.7% | 6.220 |
| 1015 | 72.380 | 6.470 | 0.037449 | 0.037232 | -0.6% | 6.507 |

Across the 18 rows the mean absolute relative difference is 11.9 percent, with extremes -22.7 percent and +33.5 percent. The M4-T20 Nuclear engineer diagnosis attributed remaining scatter of this size to thermocouple uncertainty of about +/- 1.1 C against tabulated heater rises of 1.75-4 C. That attribution is recorded here. It is not an approved acceptance criterion. Every loop mass-flow result remains `unvalidated loop solver` and `usable_for_final_margins = False`.

### 5.3 IAEA-TECDOC-1474 Annex 13 Eqs. (20) and (21)

IAEA-TECDOC-1474 Annex 13 was retrieved and Eqs. (20) and (21) were verified from the PDF:

- Eq. (20), fully laminar loop: Re = 0.1768 [(Gr_m)_Delta zc / N_G]^0.5
- Eq. (21), fully turbulent loop: Re = 1.96 [(Gr_m)_Delta zc / N_G]^(1/2.75)

Nomenclature: Gr_m = D^3 rho^2 beta g Delta T_r / mu^2, Delta T_r = Q_h H / (A mu Cp), (Gr_m)_Delta zc = Gr_m * Delta zc / H. Eq. (23) gives N_G = (L_eff)_t / D, with L_e = K D / f from Eq. (10). These equations apply only when the whole loop is laminar or wholly turbulent.

The independent check uses the tabulated mass flow only to choose the laminar or turbulent equation and the friction factor in N_G. It is not an acceptance gate. Computed Gr_m is not replaced by any BARC tabulated Gr_m. At 105 W the laminar Eq. (20) Reynolds number is 641.6 against the energy-balance Reynolds number 736.3. At 1015 W the turbulent Eq. (21) Reynolds number is 4540.1 against 4536.3. Rows with 2300 <= Re < about 4000 are evaluated with Eq. (21) only as a recorded comparison; mixed-regime loops are outside the stated applicability of Eqs. (20) and (21).

MIT 22.312 Problem 9-8N was retrieved. It states loop inputs, but the retrieved problem sheet does not publish a numerical mass-flow answer, so it was not used as a match case.

## 6. Deviations and unavailable items

- Churchill and Chu (1975) original paper was not retrieved. Nu_N uses the retrieved Chapter 9 transcription and is labeled a secondary transcription.
- Churchill (1977) AIChE J. 23(1):10-16 original paper was not retrieved. The n = 3 combination and Ri boundaries are taken from the approved record and labeled a secondary transcription.
- BARC loop pressure is stated only as near atmospheric. The comparison uses standard atmosphere 101325 Pa and logs that assumption.
- BARC glass-tube roughness is not tabulated. The comparison uses explicit eps/D = 0 and records the smooth-wall assumption.
- BARC Fig. A-1.4 coordinates were not readable. Heater and cooler axial placement uses the published Delta zc and is logged.
- The coupled BARC comparison is not an approved acceptance case. Loop mass-flow results stay flagged `unvalidated loop solver` and are not usable for final margins.
- IAEA-TECDOC-1474 Annex 13 Eqs. (20) and (21) are an independent check, not a loop-solver acceptance gate.
- MIT 22.312 Problem 9-8N was retrieved without a published numerical mass-flow answer.
- FLiBe-UF4 mixed-convection Nu_F keeps the M4-T07 / M4-T04 property refusal.
- Two-phase natural circulation is implemented for H2O only. D2O two-phase friction remains refused by M4-T08.
- M4-T21a records the citations in this document, in the module docstring, and in SOURCES.md.
