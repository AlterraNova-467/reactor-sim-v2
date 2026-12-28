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

Loop mass-flow results carry the explicit flag `unvalidated loop solver` and `usable_for_final_margins = False`. No retrieved cited loop case was reproduced from published inputs within a source-stated uncertainty.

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

Source: Vijayan et al., BARC/2001/E/034, retrieved from the INIS PDF. Geometry and losses used:

- inside diameter 26.9 mm (Section 3.1)
- H = 2.2 m and Lt = 7.23 m (Table 12)
- VHVC centre-line elevation difference 0.9025 m (Table 1)
- K_total = 4.8 from four elbows K = 0.9 and three tees K = 0.4 (Section 4.1, citing Streeter and Wylie 1983)
- loop open to atmosphere, near atmospheric (Section 3.1)

Table A-3.4 OCR rows used in the tests:

| Qh (W) | T (C) | dTh (C) | W (kg/s) | Re |
| --- | --- | --- | --- | --- |
| 105 | 29.400 | 2.000 | 0.012561 | 736.46 |
| 150 | 40.430 | 1.750 | 0.020527 | 1504.2 |
| 305 | 38.820 | 4.000 | 0.018260 | 1297.5 |

Table A-3.4 is titled for the VHVC orientation only. The tabulated mass flow is consistent with W = Q / (cp dTh) at the tabulated loop temperature, and the tabulated Re is consistent with that mass flow, within 0.5 percent using M4-T04 properties at 101325 Pa.

The 150 W row has higher tabulated flow than the 305 W row. That ordering follows the tabulated heater temperature rise: dTh = 1.750 C at 150 W and dTh = 4.000 C at 305 W, with W = Q / (cp dTh). Section 3.3.1 states that steady-state power was raised in steps of 100 W to 1000 W and then lowered from 950 W in steps of 100 W. The source does not tag each Table A-3.4 row as a raising or lowering point, so no row is assigned a power path.

The loop solver was run on a closed two-leg representation: hot upflow and cold downflow legs of height 0.9025 m, horizontal connectors that close the 7.23 m length, hot and cold temperatures T +/- dTh/2, explicit smooth-wall eps/D = 0, and K = 4.8. The closed-loop residual converges. The solved mass flow does not reproduce the tabulated VHVC flows:

| Qh (W) | W_table (kg/s) | W_solved (kg/s) | relative difference | buoyancy at W_table (Pa) | friction at W_table (Pa) | form loss at W_table (Pa) | residual at W_table (Pa) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 105 | 0.012561 | 0.009892 | -21.2% | 5.245 | 5.732 | 1.178 | -1.665 |
| 150 | 0.020527 | 0.012866 | -37.3% | 5.965 | 7.539 | 3.157 | -4.730 |
| 305 | 0.018260 | 0.023733 | +30.0% | 13.205 | 6.916 | 2.498 | +3.793 |

The friction-model difference is not the cause of this gap at these laminar points. BARC Section 4 uses f = 64/Re for a fully laminar loop. At the tabulated Reynolds numbers 736.46, 1504.2 and 1297.5, Churchill (1977) with eps/D = 0 returns the same Darcy factor as 64/Re to five decimals: 0.08690, 0.04255 and 0.04933.

The remaining gap is the representation. Table A-3.4 publishes loop-average temperature and heater dTh, not the segment temperatures required by the closed-loop density integral. T +/- dTh/2 is not a source temperature field. Table 12 length-scale headers in the retrieved OCR are incomplete, so those columns were not mapped onto heater, cooler and connecting-pipe segments. The VHVC integral expression in Appendix-1 is likewise incomplete in the retrieved OCR. A multi-segment thermal-centre model was therefore not built, and no constant was adjusted to fit the table.

MIT 22.312 Problem 9-8N was retrieved. It states loop inputs, but the retrieved problem sheet does not publish a numerical mass-flow answer, so it was not used as a match case.

Because the solver was not reproduced against a cited loop case from published inputs, every loop mass-flow result is marked `unvalidated loop solver` and is not usable for final margins.

## 6. Deviations and unavailable items

- Churchill and Chu (1975) original paper was not retrieved. Nu_N uses the retrieved Chapter 9 transcription.
- Churchill (1977) AIChE J. 23(1):10-16 original paper was not retrieved. The n = 3 combination and Ri boundaries are taken from the approved record.
- BARC loop pressure is stated only as near atmospheric. The comparison uses standard atmosphere 101325 Pa.
- BARC glass-tube roughness is not tabulated. The comparison uses explicit eps/D = 0 and records the smooth-wall assumption.
- The two-leg BARC representation does not reproduce Table A-3.4 mass flows. Loop mass-flow results are flagged `unvalidated loop solver` and are not usable for final margins.
- MIT 22.312 Problem 9-8N was retrieved without a published numerical mass-flow answer.
- FLiBe-UF4 mixed-convection Nu_F keeps the M4-T07 / M4-T04 property refusal.
- Two-phase natural circulation is implemented for H2O only. D2O two-phase friction remains refused by M4-T08.
- SOURCES.md is outside the ticket Allowed Files and was not updated. Citations are recorded in this document and in the module docstring.
