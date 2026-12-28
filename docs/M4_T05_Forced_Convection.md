# M4-T05 Single-Phase Forced Convection Flow and Heat Transfer (H2O, D2O)

Ticket: M4-T05 (Single-phase forced convection flow and heat transfer, H2O and D2O)
Branch: ticket/M4-T05, from main at c28e1e6
Correlation basis: data/thermal_hydraulics/approved_correlations.json and docs/M4_Correlation_Approval_Record.md (M4-T01)

## 1. Scope

M4-T05 adds single-phase forced-convection flow and heat transfer for water and heavy-water channels and bare-rod bundles:

- physics/thermal_hydraulics/friction.py: pipe and bare-rod bundle Darcy friction factors, friction, form-loss, elevation and acceleration pressure drops, total channel pressure drop, and the parallel-channel equal-pressure-drop flow distribution solver.
- physics/thermal_hydraulics/forced_convection.py: laminar, transition and turbulent Nusselt correlations, the Weisman rod-bundle multiplier, cylindrical clad conduction with temperature-dependent k_clad(T), and the axial single-phase channel solver.
- physics/thermal_hydraulics/__init__.py: re-exports the public classes and functions of both modules.
- physics/tests/test_m4_t05_forced_convection.py: 102 tests.

data/thermal_hydraulics/ was not modified.

## 2. Friction and pressure drop

| Record | Correlation | Use in M4-T05 | Citation |
| --- | --- | --- | --- |
| F3-CHURCHILL-1977 | f = 8 [(8/Re)^12 + 1/(A + B)^1.5]^(1/12), A = [2.457 ln(1/((7/Re)^0.9 + 0.27 eps/D))]^16, B = (37530/Re)^16, Darcy | Pipe friction in all regimes; eps/D explicit, outside 0 <= eps/D <= 0.05 flagged | Churchill (1977), Chem. Eng. 84(24):91-92, as given in IAEA (2024) Sodium Coolant Handbook IAEAL 24-01660, Section 4.1.1.17, Eq. (333) |
| F1-LAMINAR-PIPE | f = 64/Re | Handbook reference | IAEA (2024) Eqs. (307)-(308) |
| F2-COLEBROOK-WHITE-1939 | 1/sqrt(f) = -2 log10[eps/(3.7 D) + 2.51/(Re sqrt(f))] | Handbook reference | IAEA (2024) Eq. (319) |
| F4-SUBBOTIN-1972-LAMINAR-BUNDLE | f = (64/Re) K, K from Table 33 (linear interpolation between nodes) or approximate fits | Laminar bare-rod bundle friction (Re <= Re_bL), 1.0 <= P/D <= 2.0 | Subbotin et al. (1972), IAEA (2024) Section 4.1.3.2, Eqs. (412)-(414), Table 33 |
| F5-BARE-ROD-BUNDLE-TURBULENT | Cheng-Todreas (1986) bare-rod bundle friction, laminar, transition and turbulent | Transition and turbulent bare-rod bundle friction, 1.0 <= P/D <= 1.42 | Cheng and Todreas (1986), Nucl. Eng. Des. 92(2):227-251; bare-rod constants from Cheng and Todreas, DOE/ET/37240-109 (1984), Tables 4.1, 4.6, 4.7, 4.8; transition form from ANL/NSE-21/33 (2021) Eqs. (4-10)-(4-15) |
| F8-IDELCHIK-1994-FORM-LOSSES | dP_form = K G^2 / (2 rho) | Local losses from explicit cited form_loss_coefficients | Idelchik (1994), Handbook of Hydraulic Resistance, 3rd ed. |

Cheng-Todreas bare-rod interior-subchannel constants C_f = a0 + a1 (P/D - 1) + a2 (P/D - 1)^2:

| Array | Regime | 1.0 <= P/D <= 1.1 (a0, a1, a2) | 1.1 < P/D <= 1.5 (a0, a1, a2) |
| --- | --- | --- | --- |
| Triangular | Laminar C_fL | 26.00, 888.2, -3334 | 62.97, 216.9, -190.2 |
| Triangular | Turbulent C_fT | 0.09378, 1.398, -8.664 | 0.1458, 0.03632, -0.03333 |
| Square | Laminar C_fL | 26.37, 374.2, -493.9 | 35.55, 263.7, -190.9 |
| Square | Turbulent C_fT | 0.09423, 0.5806, -1.239 | 0.1339, 0.09059, -0.09926 |

Regimes: laminar f = C_fL/Re for Re <= Re_bL; turbulent f = C_fT/Re^0.18 for Re >= Re_bT; transition f = (C_fL/Re)(1 - Psi)^(1/3) + (C_fT/Re^0.18) Psi^(1/3), with Psi = (log10 Re - log10 Re_bL)/(log10 Re_bT - log10 Re_bL), log10(Re_bL/300) = 1.7 (P/D - 1) and log10(Re_bT/10000) = 0.7 (P/D - 1). The interior subchannel constants represent the infinite bare-rod array, which matches the pin-centered subchannel of the M4-T03 mesh; edge and corner subchannels and duct walls are not represented. The constants are Darcy values: at P/D = 1.0 the laminar constants (26.0 triangular, 26.37 square) equal 64 times the Subbotin Table 33 K values (0.407 and 0.405).

bare_rod_bundle_friction_factor selects Subbotin (F4) for Re <= Re_bL and Cheng-Todreas (F5) otherwise.

Pressure-drop components: dP_fric = f (L/D_h) G^2 / (2 rho) summed over axial cells with local rho and mu; dP_form = sum K G^2 / (2 rho); dP_grav = rho g dz with g = 9.80665 m/s^2; dP_acc = G^2 (1/rho_out - 1/rho_in); dP_total = dP_fric + dP_form + dP_grav + dP_acc. Form-loss K values come only from explicit inputs with a citation or label; a missing list raises MissingTHInputError. Pipe friction requires an explicit relative roughness or the design surface_roughness_m.

Parallel channels: solve_parallel_channel_flow finds the common pressure drop by bisection so that the channel flows, each found by bisection on its own pressure-drop curve, sum to the total core mass flow.

## 3. Heat transfer

| Record | Correlation | Range | Citation |
| --- | --- | --- | --- |
| H1-LAMINAR-TUBE | Nu = 4.364 (uniform heat flux), 3.658 (uniform wall temperature) | Re <= 2300 | Kays, Crawford and Weigand, Convective Heat and Mass Transfer |
| H2-GNIELINSKI-1976 | Nu = (f/8)(Re - 1000) Pr / [1 + 12.7 sqrt(f/8)(Pr^(2/3) - 1)], f = (0.790 ln Re - 1.64)^-2 | 3000 <= Re <= 5e6, 0.5 <= Pr <= 2000 | Gnielinski (1976), Int. Chem. Eng. 16(2):359-368 |
| H1-H2 transition | Linear blend of H1 at Re = 2300 and H2 at Re = 3000 | 2300 < Re < 3000 | Approved record H2 transition_blending |
| H3-DITTUS-BOELTER-1930 | Nu = 0.023 Re^0.8 Pr^n, n = 0.4 heating, 0.33 cooling (cross-check only) | Re >= 10^4, 0.6 <= Pr <= 160, L/D >= 10 | Dittus and Boelter (1930), IAEA (2024) Section 3.2.1.1, Eq. (49) |
| H4-WEISMAN-1959-BUNDLE | Nu_bundle = Nu_tube C / 0.023; square C = 0.042 (P/D) - 0.024; triangular C = 0.026 (P/D) - 0.006 | square 1.1 <= P/D <= 1.3; triangular 1.1 <= P/D <= 1.5 | Weisman (1959), Nucl. Sci. Eng. 6(1):78-79 |

The H1 record states that the exact Kays, Crawford and Weigand edition and table were to be confirmed at implementation. No copy of the book was available on this machine, so the edition and table remain unconfirmed; the approved values 4.364 and 3.658 are used unchanged.

The Weisman multiplier was correlated for turbulent bundle flow. It is applied to the tube Nusselt number in every regime; in laminar or transition flow this is recorded as a note.

## 4. Axial channel solver

solve_channel_single_phase integrates the coolant enthalpy per axial cell of the M4-T03 mesh from the mapped cell power: h_out = h_in + Q_cell / m_dot. Bulk temperatures at the cell inlet, midpoint and outlet come from T_from_h (M4-T04) for H2O (IF97::Water primary) and D2O (CoolProp HeavyWater). At the cell midpoint, properties give Re = G D_h / mu and Pr, the Nusselt number gives h_conv = Nu k / D_h, and T_co = T_b + q'' / h_conv with q'' = Q_cell / heated area.

Clad inner surface: q'' r_co ln(r_co / r_ci) = integral from T_co to T_ci of k_clad(T) dT, iterated on T_ci with k_clad(T) from the M4-T02 registry (for example zircaloy_iaea_1496_k). Constant conductivity is never used (NN-46). The clad conductivity model ID and both clad radii are explicit inputs; clad_conductivity_model_for_material reads the model ID from the catalog.

Saturation: T_sat(P) is evaluated at the local pressure. If the bulk temperature at the cell inlet, midpoint or outlet, or the clad outer surface temperature, is at or above T_sat(P), the cell is flagged, single_phase_liquid is False and usable_for_final_margins is False, marking where M4-T08 two-phase treatment begins.

Local pressure: the channel pressure drop is computed from the axial profile and the local pressure at each cell midpoint is updated from the cumulative friction and elevation drops over repeated passes (default 3). If form_losses is not supplied, the pressure drop is not computed and the inlet pressure is used.

usable_for_final_margins is False when the power mapping is not usable, when any coolant property, T_from_h, saturation or clad conductivity evaluation is not usable, when any correlation is outside its validity range, or when saturation is reached. Out-of-range states carry ValidityFlag entries with correlation, variable, value and valid_range; nothing is clamped or extrapolated silently.

## 5. Handbook comparison

| Case | Computed | Reference | Difference |
| --- | --- | --- | --- |
| Churchill, Re = 100, smooth | 0.640000 | 64/Re = 0.640000 | < 1e-12 % |
| Churchill, Re = 1000, smooth | 0.064000 | 64/Re = 0.064000 | < 1e-11 % |
| Churchill, Re = 2000, smooth | 0.032043 | 64/Re = 0.032000 | +0.135 % |
| Churchill, Re = 1e4, smooth | 0.031002 | Colebrook 0.030883 | +0.386 % |
| Churchill, Re = 1e5, smooth | 0.017875 | Colebrook 0.017990 | -0.639 % |
| Churchill, Re = 1e6, smooth | 0.011612 | Colebrook 0.011645 | -0.280 % |
| Churchill, Re = 1e7, smooth | 0.008146 | Colebrook 0.008103 | +0.529 % |
| Churchill, Re = 1e5, eps/D = 0.001 | 0.022343 | Colebrook 0.022175 | +0.761 % |
| Churchill, Re = 1e7, eps/D = 0.01 | 0.037897 | Colebrook 0.037910 | -0.035 % |
| Churchill, Re = 1e5, eps/D = 0.05 | 0.071950 | Colebrook 0.071781 | +0.235 % |
| Cheng-Todreas C_fL triangular P/D 1.05 | 62.075 | DOE/ET/37240-109 Table 4.1: 61.912 | +0.263 % |
| Cheng-Todreas C_fL triangular P/D 1.2 | 98.742 | Table 4.1: 99.800 | -1.060 % |
| Cheng-Todreas C_fT triangular P/D 1.2 | 0.15173 | Table 4.6: 0.1518 | -0.046 % |
| Cheng-Todreas C_fL square P/D 1.22 | 84.324 | Table 4.7: 84.760 | -0.514 % |
| Cheng-Todreas C_fT square P/D 1.3 | 0.15214 | Table 4.8: 0.1516 | +0.359 % |
| Cheng-Todreas C_fT square P/D 1.0 | 0.09423 | Table 4.8: 0.0941 | +0.138 % |
| Subbotin K, all Table 33 nodes | exact | IAEA (2024) Table 33 | 0 |
| Gnielinski vs Dittus-Boelter, Re 1e4, Pr 0.7 | 29.817 | 31.606 | -5.66 % |
| Gnielinski vs Dittus-Boelter, Re 1e4, Pr 7 | 79.493 | 79.390 | +0.13 % |
| Gnielinski vs Dittus-Boelter, Re 1e5, Pr 1 | 222.651 | 230.000 | -3.20 % |
| Gnielinski vs Dittus-Boelter, Re 5e5, Pr 1.2 | 921.583 | 896.554 | +2.79 % |
| Gnielinski vs Dittus-Boelter, Re 1e6, Pr 5 | 3758.29 | 2762.59 | +36.04 % |
| Weisman multiplier square P/D 1.1, 1.2, 1.3 | 0.9652, 1.1478, 1.3304 | C / 0.023 from the approved formula | 0 |
| Weisman multiplier triangular P/D 1.1, 1.33, 1.5 | 0.9826, 1.2426, 1.4348 | C / 0.023 from the approved formula | 0 |

Clad conduction check: Zircaloy-4 clad (r_ci 4.1783 mm, r_co 4.7498 mm), T_co = 600 K, q'' = 800 kW/m^2 gives T_ci = 630.764 K with a conduction residual of -5.6e-12 W/m.

## 6. Notes for review

- AP1000-type square lattice pitch gives P/D about 1.326, above the approved Weisman square-array upper bound of 1.3. Such channels are evaluated with the Weisman formula and flagged out_of_validity_range (P_over_D), so usable_for_final_margins is False. No extension was assumed; a Nuclear engineer decision is needed if square lattices above P/D 1.3 must be usable for final margins.
- Cheng-Todreas bare-rod constants were transcribed from DOE/ET/37240-109 (Cheng and Todreas, 1984), the bare-rod basis of the 1986 paper, because Todreas and Kazimi, Nuclear Systems Vol. I, Chapter 9 was not available.
- The parallel-channel solver assumes each channel pressure drop increases with channel flow, which holds for the single-phase forced-flow channels treated here.
