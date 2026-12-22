# M4-T02 Thermophysical Correlation Registry

Ticket M4-T02 wires every thermal_conductivity_model, specific_heat_model and viscosity_model ID referenced by data/materials/**/*.json into physics/materials/thermophysical_registry.py, re-exported from physics/materials/thermophysical.py.

## Registry behavior

- 89 unique catalog model IDs are registered: 73 evaluate a cited formula or table, and 16 are registered as source_coefficients_unavailable. The original M4-T02 commit registered 62 and 27; the closeout below applies the Nuclear engineer consultation of Dec 21, 2026.
- Some models are shared by catalog materials with different grades or compositions and need an explicit material parameter: triso_buffer_k needs rho_g_cm3, graphite_iaea_1154_k needs grade (ig110 or gr280) and, for gr280, orientation (parallel or perpendicular), zrh_simnad_1981_cp needs h_zr_ratio, and zrh_simnad_1981_k needs h_zr_ratio and reference_density_g_cm3. No default is assumed; if the parameter is missing, value is None, usable_for_final_margins is False and a note names the missing parameter.
- An unknown model ID raises KeyError naming the ID.
- A registered but unavailable model raises SourceCoefficientsUnavailableError. No constants are invented for these IDs.
- Out-of-range rule (approved M4 proposal Section 1): the cited expression is evaluated at the requested point and returned together with an explicit out_of_validity_range flag carrying correlation, variable, value and valid_range. usable_for_final_margins is False. Values are not clamped and tables are not extrapolated past their endpoints; if the cited expression cannot be evaluated, value is None and the flag remains.
- The validity temperature range of each model is the intersection of every catalog record range that references it and the source validity range where the source states one. evaluate_thermophysical_model accepts material_temp_range_K so a caller can apply a narrower catalog record range, for example the TRISO UO2 kernel record [298, 2000] K.
- Legacy M2 functions keep their existing raising behavior so existing tests are unchanged.

## Implemented models (73)

| Model ID | Property | Unit | Validity T (K) | Formula or basis |
|---|---|---|---|---|
| ag_in_cd_matpro_cp | specific_heat | J/(kg*K) | [293.0, 1073.0] | MATPRO Ag-In-Cd specific heat |
| ag_in_cd_matpro_k | thermal_conductivity | W/(m*K) | [300.0, 1073.0] | MATPRO Ag-In-Cd conductivity |
| b4c_iaea_1496_cp | specific_heat | J/(kg*K) | [293.0, 2000.0] | MATPRO B4C specific heat |
| b4c_iaea_1496_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | MATPRO B4C conductivity |
| be_tprc_cp | specific_heat | J/(kg*K) | [293.0, 1560.0] | cp = 1000 * (2.1097 + 0.985e-3*T) |
| be_tprc_k | thermal_conductivity | W/(m*K) | [293.0, 1560.0] | lambda = 202.5 - 0.1723*T + 5.467e-5*T**2 (IAEA tutorial Eq. 4.9) |
| beo_tprc_cp | specific_heat | J/(kg*K) | [298.0, 2300.0] | BeO cp two-branch equation (IAEA tutorial) |
| beo_tprc_k | thermal_conductivity | W/(m*K) | [373.0, 1673.0] | linear interpolation of IAEA 2008 tutorial Table 4.19, rho = 3010 kg/m3 column |
| cadmium_crc_k | thermal_conductivity | W/(m*K) | [293.0, 594.0] | linear interpolation of MATPRO cadmium conductivity table, solid |
| coolprop_co2_cp | specific_heat | J/(kg*K) | [220.0, 1500.0] | CoolProp 8.1.0 PropsSI(C) for CarbonDioxide |
| coolprop_co2_k | thermal_conductivity | W/(m*K) | [220.0, 1500.0] | CoolProp 8.1.0 PropsSI(L) for CarbonDioxide |
| coolprop_co2_mu | viscosity | Pa*s | [220.0, 1500.0] | CoolProp 8.1.0 PropsSI(V) for CarbonDioxide |
| coolprop_d2o_cp | specific_heat | J/(kg*K) | [276.97, 800.0] | CoolProp 8.1.0 PropsSI(C) for HeavyWater |
| coolprop_d2o_k | thermal_conductivity | W/(m*K) | [276.97, 800.0] | CoolProp 8.1.0 PropsSI(L) for HeavyWater |
| coolprop_d2o_mu | viscosity | Pa*s | [276.97, 800.0] | CoolProp 8.1.0 PropsSI(V) for HeavyWater |
| coolprop_h2o_cp | specific_heat | J/(kg*K) | [273.16, 1073.15] | CoolProp 8.1.0 PropsSI(C) for Water |
| coolprop_h2o_k | thermal_conductivity | W/(m*K) | [273.16, 1073.15] | CoolProp 8.1.0 PropsSI(L) for Water |
| coolprop_h2o_mu | viscosity | Pa*s | [273.16, 1073.15] | CoolProp 8.1.0 PropsSI(V) for Water |
| coolprop_he_cp | specific_heat | J/(kg*K) | [100.0, 2000.0] | CoolProp 8.1.0 PropsSI(C) for Helium |
| coolprop_he_k | thermal_conductivity | W/(m*K) | [100.0, 2000.0] | CoolProp 8.1.0 PropsSI(L) for Helium |
| coolprop_he_mu | viscosity | Pa*s | [100.0, 2000.0] | CoolProp 8.1.0 PropsSI(V) for Helium |
| flibe_ornl_2006_cp | specific_heat | J/(kg*K) | [732.0, 1273.0] | 0.577 cal/(g*degC) (ORNL/TM-2006/12 Table 7) [cited_temperature_independent] |
| flibe_ornl_2006_k | thermal_conductivity | W/(m*K) | [732.0, 1273.0] | 1.0 W/(m*K) (ORNL-TM-2316 L2B, temperature dependence neglected as first approximation) [cited_temperature_independent] |
| flibe_ornl_2006_mu | viscosity | Pa*s | [732.0, 1273.0] | 0.116*exp(3755/T) cP |
| flinak_ornl_2006_cp | specific_heat | J/(kg*K) | [727.0, 1273.0] | (0.2333 + 2.54e-4*T) cal/(g*degC) |
| flinak_ornl_2006_k | thermal_conductivity | W/(m*K) | [727.0, 1273.0] | Ignatiev-Khoklov Eq. (6) with M = 41.3 g/mol |
| flinak_ornl_2006_mu | viscosity | Pa*s | [727.0, 1273.0] | 0.04*exp(4170/T) cP |
| graphite_iaea_1154_cp | specific_heat | J/(kg*K) | [298.0, 3000.0] | graphite cp MATPROP equations (IAEA tutorial Eqs. 4.2 and 4.3) |
| graphite_iaea_1154_k | thermal_conductivity | W/(m*K) | [293.0, 3000.0] | grade ig110: k = 126.77 - 0.123*T_C + 5e-5*T_C**2 (NRC TLR/RES/DE/REB-2021-08 Appendix A Section 2.20 Fig. 2-10, Windes et al. 2013b); grade gr280: linear interpolation of IAEA 2008 tutorial Table 4.7 Ref. [17], parallel or perpendicular to the pressing axis |
| hafnium_iaea_1496_cp | specific_heat | J/(kg*K) | [293.0, 2000.0] | IAEA-TECDOC-1496 6.3.1.2 Eq. (7) divided by 178.4 g/mol |
| ht9_leibowitz_1988_cp | specific_heat | J/(kg*K) | [298.0, 873.0] | cp = 416.642 + 0.167*T (T < 800.15 K), 69.910 + 0.600*T (T >= 800.15 K) J/(kg*K) (PNNL-39258 MatLib-1.2.2 Eq. 3-40, Table 3-11, Yamanouchi et al. 1992) |
| ht9_leibowitz_1988_k | thermal_conductivity | W/(m*K) | [293.0, 1100.0] | Eq. (6) to 1027 K, Eq. (7) above 1050 K (Leibowitz and Blomquist 1988) |
| inconel_718_asme_cp | specific_heat | J/(kg*K) | [298.0, 1273.0] | dh/dT of MATPRO NUREG/CR-6150 Vol. 4 Rev. 2 Table 10-1 Inconel solid enthalpy (piecewise-linear slope) |
| inconel_718_asme_k | thermal_conductivity | W/(m*K) | [298.0, 1073.0] | linear interpolation of MATPRO NUREG/CR-6150 Vol. 4 Rev. 2 Table 10-2 Inconel conductivity |
| lbe_oecd_nea_2015_cp | specific_heat | J/(kg*K) | [400.0, 1100.0] | OECD-NEA Eq. (2.51) |
| lbe_oecd_nea_2015_k | thermal_conductivity | W/(m*K) | [400.0, 1100.0] | lambda = 3.284 + 1.617e-2*T - 2.305e-6*T**2 |
| lbe_oecd_nea_2015_mu | viscosity | Pa*s | [400.0, 1100.0] | mu = 4.94e-4*exp(754.1/T) |
| lead_oecd_nea_2015_cp | specific_heat | J/(kg*K) | [600.6, 1300.0] | cp = 176.2 - 4.923e-2*T + 1.544e-5*T**2 - 1.524e6/T**2 |
| lead_oecd_nea_2015_k | thermal_conductivity | W/(m*K) | [600.6, 1300.0] | lambda = 9.2 + 0.011*T |
| lead_oecd_nea_2015_mu | viscosity | Pa*s | [601.0, 1473.0] | eta = 4.55e-4*exp(1069/T) |
| mox_carbajo_2001_cp | specific_heat | J/(kg*K) | [298.15, 2701.0] | ORNL/TM-2000/351 Eq. (4.6) Kopp-Neumann mole-fraction weighting of Eq. (4.2) UO2 and PuO2 heat capacities, y = 0.0465 (catalog MOX) |
| mox_carbajo_2001_k | thermal_conductivity | W/(m*K) | [700.0, 3000.0] | ORNL/TM-2000/351 Eqs. (6.1), (6.3)-(6.7): lambda_0 = 1.1579/(A + C*T) + 2.3434e11*T**(-2.5)*exp(-16350/T), A = 2.85*x + 0.035, C = (-7.15*x + 2.86)*1e-4, with Lucuta FD, FP, FR and FM = (1 - p)/(1 + 2*p) |
| nak78_foust_1972_cp | specific_heat | J/(kg*K) | [336.35, 1058.0] | Foust Eq. (1.59) converted to SI |
| nak78_foust_1972_k | thermal_conductivity | W/(m*K) | [423.15, 953.15] | Foust Eq. (1.53) converted to SI |
| nak78_foust_1972_mu | viscosity | Pa*s | [260.5, 1058.0] | Foust Eqs. (1.18) and (1.19) with catalog NaK-78 density |
| rpv_steel_asme_k | thermal_conductivity | W/(m*K) | [300.0, 973.0] | linear interpolation of MATPRO NUREG/CR-6150 Vol. 4 Rev. 2 Table 14-7 carbon/vessel steel conductivity |
| sic_snead_2007_cp | specific_heat | J/(kg*K) | [293.0, 2000.0] | cp = 925.65 + 0.3772*T - 7.9259e-5*T**2 - 3.1946e7/T**2 |
| sic_snead_2007_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | k = 1 / (-0.0003 + 1.05e-5*T) |
| sodium_anl_re_95_2_cp | specific_heat | J/(kg*K) | [371.0, 1500.0] | dH/dT of ANL-RE-95/2 liquid sodium enthalpy |
| sodium_anl_re_95_2_k | thermal_conductivity | W/(m*K) | [371.0, 1500.0] | ANL-RE-95/2 sodium conductivity |
| sodium_anl_re_95_2_mu | viscosity | Pa*s | [371.0, 1500.0] | ln eta = -6.4406 - 0.3958*ln T + 556.835/T |
| ss304_asme_cp | specific_heat | J/(kg*K) | [300.0, 1673.0] | cp = 326 + 0.298*T - 9.56e-5*T**2 (MATPRO) |
| ss304_asme_k | thermal_conductivity | W/(m*K) | [300.0, 1671.0] | lambda = 7.58 + 0.0189*T (MATPRO) |
| ss316_asme_cp | specific_heat | J/(kg*K) | [293.0, 1648.0] | cp = 462 + 0.134*T |
| ss316_asme_k | thermal_conductivity | W/(m*K) | [293.0, 1648.0] | lambda = 9.248 + 0.01571*T |
| triso_buffer_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | k = k0*k_th*rho_th*(rho_th - rho_0) / (k_th*rho_th*(rho_th - rho) + k0*rho*(rho - rho_0)), k0 = 0.5, k_th = 4.0 W/(m*K), rho_th = 2.25, rho_0 = 1.0 g/cm3 (PARFUME INL/EXT-18-44631 Rev. 0 Section 6.6 p. 17) |
| triso_pyc_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | PARFUME PyC conductivity 4.0 W/(m*K) [cited_temperature_independent] |
| triso_uco_k | thermal_conductivity | W/(m*K) | [298.0, 2000.0] | PARFUME kernel conductivity |
| u10zr_kim_2014_k | thermal_conductivity | W/(m*K) | [298.0, 1173.0] | k = 16.309 + 0.02713*T - 46.27*C_Zr + 22.985*C_Zr**2 (INL/EXT-15-36520 Rev. 1 Eq. 78, Ogata) |
| u10zr_metallic_cp | specific_heat | J/(kg*K) | [298.0, 852.0] | cp = 37.99 + 0.2*T + 2.73e6/T**2 J/(kg*K) (INL/EXT-15-36520 Rev. 1 Eq. 27) |
| uc_storms_cp | specific_heat | J/(kg*K) | [298.0, 2300.0] | 1000 * (0.2397 - 5.068e-6*T + 1.7604e-8*T**2 - 3488.1/T**2) |
| uc_storms_k | thermal_conductivity | W/(m*K) | [323.15, 2300.0] | UC conductivity in deg C with porosity factor (1-P)/(1+P) |
| un_hayes_1990_cp | specific_heat | J/(kg*K) | [298.0, 2600.0] | Hayes UN cp Einstein form |
| un_hayes_1990_k | thermal_conductivity | W/(m*K) | [298.0, 1923.0] | k = 1.864*exp(-2.14*P)*T**0.361 |
| uo2_iaea_1496_cp | specific_heat | J/(kg*K) | [298.15, 3120.0] | IAEA-TECDOC-1496 6.1.1.1 Eq. (2) divided by 270.0277 g/mol |
| uo2_iaea_1496_k_T_Bu_p | thermal_conductivity | W/(m*K) | [298.0, 2000.0] | IAEA-TECDOC-1496 6.1.1.7 Fink (2000) with Maxwell-Eucken porosity and 6.1.2 Lucuta burnup factors |
| yh2_shivprasad_2020_cp | specific_heat | J/(kg*K) | [298.0, 773.0] | cp = 34.44 + 4.26e-2*T - 1.32e6/T**2 J/(mol*K) |
| yh2_shivprasad_2020_k | thermal_conductivity | W/(m*K) | [298.0, 773.0] | k = 1 / (6.50e-3 + 2.61e-5*T) |
| zircaloy_iaea_1496_cp | specific_heat | J/(kg*K) | [293.0, 2000.0] | IAEA-TECDOC-1496 6.2.1.1 alpha, transition and beta equations |
| zircaloy_iaea_1496_k | thermal_conductivity | W/(m*K) | [300.0, 1800.0] | lambda = 12.767 - 5.4348e-4*T + 8.9818e-6*T**2 |
| zirconium_tprc_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | lambda = 8.8527 + 7.0820e-3*T + 2.5329e-6*T**2 + 2.9918e3/T |
| zrh_simnad_1981_cp | specific_heat | J/(kg*K) | [300.0, 1000.0] | cp = 25.02 + 4.746*x + (3.103e-3 + 2.008e-2*x)*T - (1.943e5 + 6.358e5*x)/T**2 J/(mol*K), divided by (91.224 + x*1.00794) g/mol (INL/RPT-22-68555 Rev. 2 Eq. 14, Yamanaka et al. 2001) |
| zrh_simnad_1981_k | thermal_conductivity | W/(m*K) | [300.0, 1000.0] | derived k = alpha*rho*cp from MARVEL Eq. 9 diffusivity, catalog density with MARVEL Eqs. 11-12 expansion, and MARVEL Eq. 14 cp |

## Registered but blocked: source_coefficients_unavailable (16)

| Model ID | Property | Unit | Validity T (K) | Reason |
|---|---|---|---|---|
| er2o3_crc_k | thermal_conductivity | W/(m*K) | [293.0, 1800.0] | no verified open source |
| eu2o3_crc_k | thermal_conductivity | W/(m*K) | [293.0, 1800.0] | no verified open source |
| flibe_uf4_ornl_cp | specific_heat | J/(kg*K) | [732.0, 1200.0] | no verified correlation for LiF-BeF2-UF4 (66-33-1 mol%); ORNL-TM-2316 covers ThF4-bearing salts; pure FLiBe values are not substituted |
| flibe_uf4_ornl_k | thermal_conductivity | W/(m*K) | [732.0, 1200.0] | no verified correlation for LiF-BeF2-UF4 (66-33-1 mol%); ORNL-TM-2316 covers ThF4-bearing salts; pure FLiBe values are not substituted |
| flibe_uf4_ornl_mu | viscosity | Pa*s | [732.0, 1200.0] | no verified correlation for LiF-BeF2-UF4 (66-33-1 mol%); ORNL-TM-2316 covers ThF4-bearing salts; pure FLiBe values are not substituted |
| gd2o3_iaea_1496_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | IAEA-TECDOC-1496 covers (U,Gd)O2 only |
| hafnium_iaea_1496_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | IAEA-TECDOC-1496 Section 6.3.1 omits conductivity |
| hastelloy_n_ornl_cp | specific_heat | J/(kg*K) | [293.0, 1200.0] | Nuclear engineer recommended ORNL-TM-871 Section VII-C (INOR-8) specific heat table 140-1292 degF; that report could not be retrieved and its table values could not be verified, so the model stays blocked |
| hastelloy_n_ornl_k | thermal_conductivity | W/(m*K) | [293.0, 1200.0] | Nuclear engineer recommended ORNL-TM-871 Section VII-C (INOR-8) conductivity table 212-1400 degF; that report could not be retrieved and its table values could not be verified, so the model stays blocked |
| inconel_600_asme_cp | specific_heat | J/(kg*K) | [293.0, 1273.0] | no verified open source |
| inconel_600_asme_k | thermal_conductivity | W/(m*K) | [293.0, 1273.0] | no verified open source |
| lead_solid_tprc_k | thermal_conductivity | W/(m*K) | [293.0, 600.0] | no verified open source |
| pyrex_corning_k | thermal_conductivity | W/(m*K) | [293.0, 800.0] | no verified open source |
| rpv_steel_asme_cp | specific_heat | J/(kg*K) | [293.0, 973.0] | MATPRO Table 14-6 printed enthalpy is inconsistent (13,500 at 300 K, 18,500 at 400 K, 240,000 at 600 K) |
| tungsten_tprc_k | thermal_conductivity | W/(m*K) | [293.0, 3000.0] | MATPRO Table 15-2 has printed table errors; no verified open source |
| zrb2_crc_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | no verified open source |

## M4-T02 closeout: Nuclear engineer consultation (Dec 21, 2026)

Nuclear engineer reviewed ticket/M4-T02 at a3a8a1a read-only and gave verdicts on the 27 blocked IDs, the MOX correlations, the cited constant values and the recorded source swaps. The closeout is committed on ticket/M4-T02-closeout, branched from ticket/M4-T03 at 9e81d6b.

### Unblocked models

| Model ID | Source used | Verification |
|---|---|---|
| triso_buffer_k | PARFUME INL/EXT-18-44631 Rev. 0 Section 6.6 p. 17; numerator k0*k_th*rho_th*(rho_th - rho_0), denominator k_th*rho_th*(rho_th - rho) + k0*rho*(rho - rho_0) | 0.5 W/(m*K) at rho 1.0, 4.0 at rho 2.25, 0.51957 at catalog rho 1.05 g/cm3; rho_g_cm3 must be passed explicitly; rho outside [1.0, 2.25] g/cm3 is flagged |
| u10zr_kim_2014_k | INL/EXT-15-36520 Rev. 1 Eq. 78 (Ogata); source swap from Kim et al. (2014) | C_Zr = 0.2248 for 10 wt% Zr; 23.347 W/(m*K) at 600 K; C_Zr < 0.72, T < 1173 K |
| u10zr_metallic_cp | INL/EXT-15-36520 Rev. 1 Eq. 27 (U-9 wt% Zr) | 128.33 J/(kg*K) at 298 K; printed J/gram*K is a typo; valid 289-852 K, above 852 K flagged |
| ht9_leibowitz_1988_cp | PNNL-39258 (MatLib-1.2.2, May 2026) Eq. 3-40 and Table 3-11 (Yamanouchi et al. 1992); source swap from Leibowitz and Blomquist (1988) | 466.408 J/(kg*K) at 298 K, 550.0 at 800.15 K, 593.71 at 873 K; valid 298-873 K, 873-1100 K flagged |
| rpv_steel_asme_k | MATPRO NUREG/CR-6150 Vol. 4 Rev. 2 Table 14-7 | 51.6 W/(m*K) at 300 K, 48.75 at 500 K; table 300-2000 K, no extrapolation |
| inconel_718_asme_k | MATPRO Table 10-2 | 11.45 W/(m*K) at 298 K; table 298-1073 K, no extrapolation |
| inconel_718_asme_cp | slope dh/dT of MATPRO Table 10-1 solid enthalpy | 435.73 J/(kg*K) for 298-373 K, 454.5 for 373-473 K; solid range only, the 1663-1664 K melting discontinuity is not crossed |
| graphite_iaea_1154_k | grade ig110: NRC TLR/RES/DE/REB-2021-08 Appendix A Section 2.20 Fig. 2-10 (Windes et al. 2013b), k(T_C) = 126.77 - 0.123*T_C + 5e-5*T_C**2; grade gr280: IAEA 2008 tutorial Table 4.7 Ref. [17] (matches Table 4.3 GR-280 at 20 deg C, 103/89), parallel or perpendicular | IG-110 124.33 W/(m*K) at 20 deg C; IAEA-TECDOC-1154 Table 2.2 lists 78 for IG-110, and the temperature-dependent TLR fit was chosen per the review; GR-280 parallel 103 and perpendicular 89 at 20 deg C; IG-110 range taken as the Fig. 2-10 axis 20-1200 deg C, GR-280 range 20-1000 deg C (Ref. [18] values to 3000 deg C are not orientation resolved and are not used) |
| zrh_simnad_1981_cp | INL/RPT-22-68555 Rev. 2 Eq. 14 (Yamanaka et al., JNM 294, 2001), molar cp divided by (91.224 + x*1.00794) g/mol; source swap from Simnad (1981) | ZrH1.6 320.14 J/(kg*K) at 300 K, consistent with MARVEL Eq. 15; valid 300-1000 K |
| zrh_simnad_1981_k | derived k = alpha*rho*cp: MARVEL Eq. 9 diffusivity (Tsuchiya et al., JNM 289, 2001), catalog density with MARVEL Eqs. 11-12, MARVEL Eq. 14 cp | ZrH1.6 (catalog 5.61 g/cm3) 12.60 W/(m*K) at 300 K, 14.66 at 500 K, 12.50 at 1000 K, within the reviewed 12.6-14.8 range; valid 300-1000 K, x >= 1.6 |
| beo_tprc_k | IAEA 2008 tutorial Table 4.19, rho = 3010 kg/m3 column | 220 W/(m*K) at 373 K, 93 at 673 K; 373-1673 K, no extrapolation |

Not unblocked: hastelloy_n_ornl_k and hastelloy_n_ornl_cp. The review recommended the ORNL-TM-871 Section VII-C (INOR-8) tables. That report could not be retrieved from the open sources checked (OSTI, the openmsr msr-archive, Internet Archive, energyfromthorium), so its table values could not be verified. Both IDs stay source_coefficients_unavailable rather than using the Haynes datasheet values as a substitute. Once ORNL-TM-871 is available, these two can be wired.

### MOX

mox_carbajo_2001_k now uses ORNL/TM-2000/351 Eqs. (6.1) and (6.3)-(6.7), valid 700-3100 K and 3-15% Pu/(Pu+U). Fresh fuel uses lambda_0 times FM = (1 - p)/(1 + 2*p) at the default p = 0.05 (95 percent TD, as in Table 6.3). When burnup_at_pct > 0 or irradiated is True, the Lucuta factors FD, FP and FR are applied; burnup is in at% (1 at% = 9.375 MWd/kgU). Checked against Table 6.3: 4.396 vs 4.40 at 673 K, 3.905 vs 3.91 at 773 K, 2.515 vs 2.52 at 1273 K, 2.847 vs 2.85 at 2973 K, and 2.817 vs 2.82 at 773 K and 2 at%. Points below 700 K are returned with out_of_validity_range.

mox_carbajo_2001_cp now uses ORNL/TM-2000/351 Eq. (4.6), the Kopp-Neumann rule weighted by PuO2 mole fraction, with the Eq. (4.2) UO2 and PuO2 heat capacities (Table 4.2 constants) and the catalog y = 0.0465. Checked against Table 4.3 (5 percent PuO2): 235.97 vs 236.98 at 300 K, 283.09 vs 282.53 at 500 K, 300.30 vs 301.81 at 700 K.

### Cited temperature-independent values

flibe_ornl_2006_k (1.0 W/(m*K)), flibe_ornl_2006_cp (0.577 cal/(g*degC)) and triso_pyc_k (4.0 W/(m*K)) are tagged cited_temperature_independent in the model and evaluation metadata. Nuclear engineer found the FLiBe values compliant with NN-46 because FLiBe is a coolant and ORNL/TM-2006/12 and ORNL-TM-2316 publish them as measured or neglected-temperature-dependence values; Sohal INL/EXT-10-18297 Eq. 2.21 is not used. For triso_pyc_k, PARFUME (INL/EXT-18-44631 Section 7.7) states that PyC conductivity is assumed constant and no verified temperature-dependent correlation exists; the value is kept as a cited temperature-independent source value and recorded as a documented compromise with NN-46 for Nova.

### Recorded source swaps

Nuclear engineer approved the recorded source swaps: B4C k and cp (MATPRO Eqs. 8-8/8-9 and 8-3/8-4), cadmium (MATPRO Table 9-2), graphite cp (IAEA 2008 Eqs. 4.2-4.3), Be cp (Table 4.11 linear fit) and UC cp (x1000 unit correction).

Original M4-T02 notes on the 27 blocked IDs are superseded by the closeout section above and the blocked-model table.

## Source notes for implemented models

- Several catalog citations point to sources that were not the ones used for coefficients (B4C cites IAEA-TECDOC-1496 Section 6.3, which covers hafnium; cadmium cites CRC; graphite cp cites IAEA-TECDOC-1154; Be cp cites TPRC; UC cp cites Storms; MOX cites Carbajo et al. 2001). The coefficient source actually used is recorded in each model's citation note.
- be_tprc_cp uses 2.1097 + 0.985e-3*T kJ/(kg*K). The printed Eq. (4.8) inverse term does not reproduce Table 4.11; the table matches the linear expression.
- uc_storms_cp multiplies Eq. (2.81) by 1000 because Table 2.36 shows about 200 J/(kg*K) at 298 K while the equation is printed in J/(kg*K).
- MOX correlations were the IAEA 2008 tutorial correlations for (U0.8Pu0.2)O2 in the original commit; they are replaced by ORNL/TM-2000/351 as described in the closeout section.
- FLiBe conductivity and specific heat and triso_pyc_k are cited temperature-independent values; see the closeout section for the Nuclear engineer NN-46 findings.

## LBE enthalpy correction

lbe_oecd_nea_2015_state h(T) now includes +(1.25e-5/3)*(T**3 - 398.0**3) + 4.56e5*(1/T - 1/398.0), the integrals of the T**2 and -1/T**2 terms of cp(T) (OECD-NEA 2015 Eq. 2.51), referenced to T_M,0 = 398.0 K (Eq. 2.55). The exact coefficient 1.25e-5/3 is used rather than the handbook's rounded 4.167e-6, so dh/dT equals cp(T).

| T (K) | Integral of cp from 398 K (J/kg) | h before (J/kg) | h after (J/kg) | Relative error before | Relative error after |
|---|---|---|---|---|---|
| 500 | 15029.576857 | 15005.158800 | 15029.576857 | 1.62e-3 | 2.8e-15 |
| 800 | 58057.076857 | 56762.158800 | 58057.076857 | 2.23e-2 | 1.1e-14 |
| 1100 | 99525.122311 | 94973.158800 | 99525.122311 | 4.57e-2 | 1.3e-15 |

## Housekeeping

data/calibration/preset_budgets.json accuracy_criterion.shannon_entropy_criterion_review_status changed from proposed_for_m3_t22_review to approved_by_nuclear_engineer_and_nova_2026_12_21, as approved by Nova. No test referenced the old string.
